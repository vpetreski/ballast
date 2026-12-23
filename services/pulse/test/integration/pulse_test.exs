defmodule Pulse.IntegrationTest do
  @moduledoc "The whole service, in processes that can be killed, against real Kafka and PostgreSQL."

  use ExUnit.Case

  alias Pulse.{Broker, Detector, District, Instance, Island, Question, Repo}

  @moduletag :integration
  @moduletag timeout: 600_000

  setup do
    {:ok, _} = Application.ensure_all_started([:brod, :ecto_sql, :postgrex])
    start_supervised!(Repo)
    # Every instance finds an empty database and makes its tables itself.
    Repo.query!("drop schema public cascade")
    Repo.query!("create schema public")
    %{readings: Broker.topic("readings", 6), events: Broker.topic("events", 1)}
  end

  defp start(topics, port \\ 17_441), do: Instance.start(topics.readings, topics.events, port)

  defp trip(homes \\ 50), do: Island.trip() |> Island.readings(homes)

  defp between(readings, from_s, to_s),
    do: Enum.filter(readings, &(&1.at_us in (from_s * 1_000_000)..(to_s * 1_000_000 - 1)))

  # What the detector alone makes of the same readings.
  defp expected(readings) do
    readings
    |> Enum.group_by(&Detector.slot(&1.at_us))
    |> Enum.sort()
    |> Enum.reduce({%Detector{}, []}, fn {slot, homes}, {detector, events} ->
      {detector, event} = Detector.step(detector, slot, Map.new(homes, &{&1.device, &1}), Island.scenario())
      {detector, if(event, do: events ++ [event], else: events)}
    end)
    |> elem(1)
  end

  defp assert_told(topics, readings) do
    [opened, closed] = expected(readings)
    Broker.patiently(fn -> length(Broker.told(topics.events)) >= 2 end)
    assert [first, second] = Broker.told(topics.events)

    for {message, event, phase, name, at_us} <- [
          {first, opened, :GRID_EVENT_PHASE_OPENED, "opened", opened.opened_at_us},
          {second, closed, :GRID_EVENT_PHASE_CLOSED, "closed", closed.closed_at_us}
        ] do
      assert message.meta.message_id == "event-#{event.event_id}-#{name}"
      assert message.meta.event_time_us == at_us
      assert message.phase == phase
      assert message.closed_at_us == (event.closed_at_us || 0)

      for field <- [:event_id, :opened_at_us, :nadir_uhz, :nadir_at_us, :rocof_uhz_per_s] do
        assert Map.fetch!(message, field) == Map.fetch!(event, field)
      end
    end
  end

  # One question about everything, for each scope that tells something different.
  defp history(instance, to_s) do
    Broker.patiently(fn -> Instance.on_duty?(instance) end)

    for scope <- ["grid", "district-03"], metric <- ["frequency_median_uhz", "homes_power_w", "reporting"] do
      question = %{"scope" => scope, "metric" => metric, "from_us" => "0", "to_us" => "#{to_s}000000", "step" => "1"}
      {:ok, question} = Question.parse(question, Island.scenario().districts)
      Broker.patiently(fn -> match?({:ok, _}, Instance.call(instance, Question, :answer, [question])) end)
      {:ok, answer} = Instance.call(instance, Question, :answer, [question])
      assert length(answer.rows) == to_s
      answer
    end
  end

  test "brod speaks with this Kafka: it writes, joins a group, reads gzip back and commits", topics do
    readings = trip() |> between(0, 10)
    sent = length(readings)
    :ok = Broker.send_readings(topics.readings, readings)
    {:ok, _} = Broker.start_counting(topics.readings, self())

    # Every reading arrives, and Kafka remembers how far the group has read.
    assert count(sent) == sent
    Broker.patiently(fn -> Broker.committed(topics.readings) == sent end)
  end

  defp count(0), do: 0

  defp count(missing) do
    receive do
      {:read, more} -> more + count(missing - more)
    after
      30_000 -> 0
    end
  end

  test "a trip sent as fast as Kafka takes it gives one event, and a history that answers", topics do
    instance = start(topics)
    :ok = Broker.send_readings(topics.readings, trip())
    assert_told(topics, trip())

    [grid | _] = history(instance, 140)
    assert Enum.at(grid.rows, 0) == [0, 50_000_000]
    assert grid.query_id =~ "scope=grid"
    before = history(instance, 140)
    assert history(instance, 140) == before

    # Its database is lost. Kafka still has the readings, so it finds and tells the same again.
    Instance.kill(instance)
    messages = length(Broker.events(topics.events))
    Repo.query!("drop schema public cascade")
    Repo.query!("create schema public")
    assert topics |> start() |> history(140) == before
    Broker.patiently(fn -> length(Broker.events(topics.events)) == 2 * messages end)
    assert topics.events |> Broker.told() |> Enum.uniq() |> length() == 2
  end

  test "killed as the grid falls, in the middle of the event and after it: the same history, the same two messages",
       topics do
    calm = start(topics)
    :ok = Broker.send_readings(topics.readings, trip())
    undisturbed = history(calm, 140)
    Instance.kill(calm)

    Repo.query!("drop schema public cascade")
    Repo.query!("create schema public")
    topics = %{readings: Broker.topic("readings", 6), events: Broker.topic("events", 1)}

    for {from_s, to_s} <- [{0, 6}, {6, 9}, {9, 40}, {40, 90}] do
      instance = start(topics)
      :ok = Broker.send_readings(topics.readings, trip() |> between(from_s, to_s))
      Broker.patiently(fn -> Instance.on_duty?(instance) end)
      # Any moment will do; these differ in what is on its way.
      Process.sleep(300 * from_s)
      Instance.kill(instance)
    end

    last = start(topics)
    :ok = Broker.send_readings(topics.readings, trip() |> between(90, 151))
    assert history(last, 140) == undisturbed
    assert_told(topics, trip())
  end

  test "killed while the homes go on talking, before the grid falls: nobody is missing in the history, and the event has its name",
       topics do
    # The next pulse is at work at once, like one that starts again within a second.
    [first, next] = [start(topics), start(topics, 17_442)]
    Broker.patiently(fn -> Instance.on_duty?(first) end)

    # The trip as it happens, four times as fast.
    homes =
      Task.async(fn ->
        for second <- 0..150 do
          :ok = Broker.send_readings(topics.readings, trip() |> between(second, second + 1))
          Process.sleep(250)
        end
      end)

    Broker.patiently(fn -> match?(%{status: 200}, get("/v1/grid")) end)
    Instance.kill(first)

    assert_nobody_missing(history(next, 140))
    assert_told(topics, trip())
    Task.await(homes, 120_000)
  end

  test "killed again before Kafka has noticed the first time: the third pulse shares the homes with neither", topics do
    first = start(topics)
    :ok = Broker.send_readings(topics.readings, trip() |> between(0, 3))
    Broker.patiently(fn -> match?(%{status: 200}, get("/v1/grid")) end)
    Instance.kill(first)

    second = start(topics)
    Broker.patiently(fn -> Instance.on_duty?(second) end)
    # Long enough to ask Kafka for a place.
    Process.sleep(1_000)
    Instance.kill(second)

    third = start(topics)
    Broker.patiently(fn -> Instance.on_duty?(third) end)
    Process.sleep(1_000)
    assert Broker.members(topics.readings) == 1
    :ok = Broker.send_readings(topics.readings, trip() |> between(3, 151))
    assert_nobody_missing(history(third, 140))
    assert_told(topics, trip())
  end

  defp assert_nobody_missing([_median, _power, reporting | _]) do
    said = trip() |> Enum.frequencies_by(&District.second(&1.at_us)) |> Enum.sort() |> Enum.take(140)
    assert reporting.rows == Enum.map(said, &Tuple.to_list/1)
  end

  test "a second pulse waits, and takes over in the middle of an event", topics do
    first = start(topics)
    Broker.patiently(fn -> Instance.on_duty?(first) end)
    second = start(topics, 17_442)
    :ok = Broker.send_readings(topics.readings, trip() |> between(0, 12))
    Broker.patiently(fn -> length(Broker.told(topics.events)) == 1 end)
    refute Instance.on_duty?(second)

    Instance.kill(first)
    Broker.patiently(fn -> Instance.on_duty?(second) end)
    :ok = Broker.send_readings(topics.readings, trip() |> between(12, 151))
    assert_told(topics, trip())
  end

  test "loses the database in the middle of an event, and goes on when it is back", topics do
    start(topics)
    :ok = Broker.send_readings(topics.readings, trip() |> between(0, 12))
    Broker.patiently(fn -> length(Broker.told(topics.events)) == 1 end)
    assert get("/v1/grid").status == 200
    {:ok, stream} = :gen_tcp.connect(~c"localhost", 17_441, [:binary, active: false])
    :ok = :gen_tcp.send(stream, "GET /v1/grid/stream HTTP/1.1\r\nhost: pulse\r\n\r\n")

    Repo.checkout(fn ->
      Repo.query!("""
      select pg_terminate_backend(pid) from pg_stat_activity
      where datname = current_database() and pid <> pg_backend_pid()
      """)

      # Somebody else is faster, so this pulse stays off duty for as long as this connection lasts.
      Repo.query!("select pg_advisory_lock(hashtext('pulse on duty'))")
      assert read_to_the_end(stream) =~ ~s(data: {)
      assert get("/v1/grid").status == 503
      assert get("/healthz").status == 503
      Repo.query!("select pg_advisory_unlock(hashtext('pulse on duty'))")
    end)

    Broker.patiently(fn -> get("/healthz").status == 200 end)
    :ok = Broker.send_readings(topics.readings, trip() |> between(12, 151))
    assert_told(topics, trip())
  end

  defp get(path) do
    {:ok, _} = Application.ensure_all_started(:inets)
    url = String.to_charlist("http://localhost:17441" <> path)

    with {:ok, {{_, status, _}, _headers, _body}} <- :httpc.request(:get, {url, []}, [timeout: 5_000], []),
         do: %{status: status}
  end

  # A chunked answer ends with an empty chunk.
  defp read_to_the_end(socket, text \\ "") do
    if String.ends_with?(text, "\r\n0\r\n\r\n") do
      text
    else
      {:ok, more} = :gen_tcp.recv(socket, 0, 10_000)
      read_to_the_end(socket, text <> more)
    end
  end

  test "a district that crashes comes back by itself, and the others never notice", topics do
    instance = start(topics)
    homes = 200
    :ok = Broker.send_readings(topics.readings, trip(homes) |> between(0, 10))
    Broker.patiently(fn -> match?([_ | _], Broker.told(topics.events)) end)
    before = districts(instance)
    assert map_size(before) == 20

    Instance.call(instance, Process, :exit, [before["district-07"], :kill])
    Broker.patiently(fn -> districts(instance)["district-07"] not in [nil, before["district-07"]] end)
    :ok = Broker.send_readings(topics.readings, trip(homes) |> between(10, 151))
    assert_told(topics, trip(homes))

    # Only that one is another process now, and it knows its homes again.
    assert Map.delete(districts(instance), "district-07") == Map.delete(before, "district-07")

    %{rows: [[reporting]]} =
      Repo.query!("select reporting from seconds where scope = 'district-07' and at_us = 12000000")

    assert reporting == div(homes, 20)
  end

  defp districts(instance) do
    pairs = [{{:"$1", :"$2", :_}, [], [{{:"$1", :"$2"}}]}]
    Instance.call(instance, Registry, :select, [Pulse.Districts, pairs]) |> Map.new()
  end

  test "a message that can never be used is kept with its reason and holds up nobody", topics do
    start(topics)
    Broker.send_bytes(topics.readings, "this is not protobuf")
    :ok = Broker.send_readings(topics.readings, trip())
    assert_told(topics, trip())
    assert %{rows: [[0, 0, "not a reading"]]} = Repo.query!(~s(select partition, "offset", reason from rejected))
  end
end
