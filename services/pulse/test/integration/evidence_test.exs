defmodule Pulse.EvidenceIntegrationTest do
  @moduledoc "What nobody heard live, against real Kafka and PostgreSQL: the evidence comes later, and with it the event."

  use ExUnit.Case

  alias Pulse.{Broker, Detector, Instance, Island, Repo, Witness}

  @moduletag :integration
  @moduletag timeout: 300_000

  @homes 50

  setup do
    {:ok, _} = Application.ensure_all_started([:brod, :ecto_sql, :postgrex])
    start_supervised!(Repo)
    Repo.query!("drop schema public cascade")
    Repo.query!("create schema public")

    %{readings: Broker.topic("readings", 6), events: Broker.topic("events", 1), evidence: Broker.topic("evidence", 6)}
  end

  defp start(topics), do: Instance.start(topics.readings, topics.events, 17_441, topics.evidence)

  # Two failures, 200 s apart, and quiet minutes after them. The first opens after 5.2 s.
  defp course do
    trip = Island.trip()
    rest = for n <- 1501..1999, do: {n * 100_000, 50_000_000}
    quiet = for n <- 1501..2500, do: {200_000_000 + n * 100_000, 50_000_000}
    trip ++ rest ++ Enum.map(trip, fn {at_us, f} -> {at_us + 200_000_000, f} end) ++ quiet
  end

  # What gets through to pulse live.
  defp tell(topics, heard?) do
    course = Enum.filter(course(), fn {at_us, _f} -> heard?.(at_us / 1_000_000) end)
    :ok = Broker.send_readings(topics.readings, Island.readings(course, @homes))
  end

  defp hand_in(topics, homes) do
    messages = for home <- homes, piece <- Witness.write(course(), home), do: {piece.device_id, Witness.sign(piece)}
    :ok = Broker.send_all(topics.evidence, messages)
  end

  defp told(topics), do: for(m <- Broker.told(topics.events), do: {m.meta.message_id, m.opened_at_us, m.closed_at_us})

  defp ids(at_s), do: Detector.event_id("island", at_s * 1_000_000)

  # The instance makes the table when it starts to work.
  defp evidence_kept do
    case Repo.query("select count(*) from evidence") do
      {:ok, %{rows: [[pieces]]}} -> pieces
      {:error, _no_table_yet} -> nil
    end
  end

  # Longer than pulse waits for more evidence.
  defp wait_in_vain, do: Process.sleep(20_000)

  test "two failures in one silence get the names they would have had, whatever happens to pulse, and no other",
       topics do
    [first, second] = [ids(5), ids(205)]
    names = for id <- [first, second], phase <- ["opened", "closed"], do: "event-#{id}-#{phase}"

    # Killed when the evidence is stored and nothing is named yet.
    instance = start(topics)
    tell(topics, &(&1 < 4 or &1 > 390))
    hand_in(topics, 0..29)
    Broker.patiently(fn -> evidence_kept() == 60 end)
    Instance.kill(instance)
    assert told(topics) == []

    instance = start(topics)
    Broker.patiently(fn -> length(told(topics)) == 4 end)
    events = told(topics)
    assert Enum.map(events, &elem(&1, 0)) == names
    for {_id, opened_us, closed_us} <- events, closed_us != 0, do: assert(closed_us - opened_us > 10_000_000)

    # The other homes come back later. They were in the same two failures.
    hand_in(topics, 0..49)
    Broker.patiently(fn -> evidence_kept() == 100 end)
    wait_in_vain()
    Instance.kill(instance)
    start(topics)
    wait_in_vain()
    assert told(topics) == events
  end

  test "a silence that begins in one failure and hides another: one event for each", topics do
    start(topics)
    tell(topics, &(&1 < 8 or &1 > 390))
    hand_in(topics, 0..49)
    Broker.patiently(fn -> length(told(topics)) == 4 end)
    [{_, 5_200_000, 0}, {live, 5_200_000, 8_000_000}, {_, _, 0}, {late, _, _}] = told(topics)
    assert [live, late] == ["event-#{ids(5)}-closed", "event-#{ids(205)}-closed"]
  end

  test "what was heard live is not named again, and its evidence is not even kept", topics do
    start(topics)
    tell(topics, fn _ -> true end)
    Broker.patiently(fn -> length(told(topics)) == 4 end)
    events = told(topics)
    hand_in(topics, 0..49)
    Broker.patiently(fn -> Broker.committed(topics.readings <> "-evidence") == 100 end)
    assert evidence_kept() == 0
    assert told(topics) == events
  end

  # The first is heard as it is still going on, the second from its beginning.
  @heard_from_the_middle [20_100_000, 20_100_000, 205_200_000, 205_200_000]

  test "heard only from the middle of the fall: that is the event", topics do
    start(topics)
    tell(topics, &(&1 < 4 or &1 > 20))
    # Without this the evidence may overtake the readings, which is the next test.
    Broker.patiently(fn -> length(told(topics)) == 4 end)
    hand_in(topics, 0..49)
    Broker.patiently(fn -> evidence_kept() == 50 end)
    wait_in_vain()
    assert @heard_from_the_middle = for({_id, opened_us, _} <- told(topics), do: opened_us)
  end

  test "evidence that overtakes the live readings waits for them, and names nothing twice", topics do
    start(topics)
    hand_in(topics, 0..49)
    Broker.patiently(fn -> evidence_kept() == 100 end)
    tell(topics, &(&1 < 4 or &1 > 20))
    Broker.patiently(fn -> length(told(topics)) == 4 end)
    wait_in_vain()
    assert @heard_from_the_middle = for({_id, opened_us, _} <- told(topics), do: opened_us)
  end

  test "four homes are not believed, and forged evidence is set aside; with a fifth it is an event", topics do
    start(topics)
    tell(topics, &(&1 < 4 or &1 > 390))
    hand_in(topics, 0..3)
    forged = course() |> Witness.write(4) |> hd()
    :ok = Broker.send_all(topics.evidence, [{"home-4", Witness.sign(forged, "device:home-0")}])
    Broker.patiently(fn -> evidence_kept() == 8 end)
    wait_in_vain()
    assert told(topics) == []
    assert %{rows: [["bad signature"]]} = Repo.query!("select reason from rejected")

    hand_in(topics, 4..4)
    Broker.patiently(fn -> length(told(topics)) == 4 end)
  end
end
