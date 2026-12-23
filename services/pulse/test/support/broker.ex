defmodule Pulse.Broker do
  @moduledoc "The other side of Kafka in the integration tests: topics of their own, homes that talk, and somebody who listens."

  alias Ballast.Common.V1.Meta
  alias Ballast.Device.V1
  alias Ballast.Grid.V1.GridEvent
  alias Pulse.{Kafka, Reading}

  @doc "Creates a topic like the platform does, stored with gzip."
  def topic(name, partitions) do
    topic = "test-#{System.os_time()}-#{name}"
    configs = [%{name: "compression.type", value: "gzip"}]
    wanted = %{name: topic, num_partitions: partitions, replication_factor: 1, assignments: [], configs: configs}
    :ok = :brod.create_topics(Kafka.brokers(), [wanted], %{timeout: 10_000})

    # Asked too early, a brod client remembers for two minutes that there is no such topic. So ask without one first.
    patiently(fn ->
      match?({:ok, %{topics: [%{error_code: :no_error}]}}, :brod.get_metadata(Kafka.brokers(), [topic]))
    end)

    :ok = :brod.start_client(Kafka.brokers(), __MODULE__)
    :ok = :brod.start_producer(__MODULE__, topic, [])
    topic
  end

  @doc "Sends readings in order. Returns when Kafka has them."
  def send_readings(topic, readings), do: send_all(topic, Enum.map(readings, &{&1.device, encode(&1)}))

  @doc "Sends `{home, bytes}` in order, a home always to the same partition. Returns when Kafka has them."
  def send_all(topic, messages) do
    {:ok, partitions} = :brod.get_partitions_count(__MODULE__, topic)

    messages
    |> Enum.group_by(fn {home, _bytes} -> :erlang.phash2(home, partitions) end)
    |> Enum.each(fn {partition, messages} ->
      batch = for {home, bytes} <- messages, do: %{key: home, value: bytes}
      :ok = :brod.produce_sync(__MODULE__, topic, partition, "", batch)
    end)
  end

  def send_bytes(topic, bytes), do: :ok = :brod.produce_sync(__MODULE__, topic, 0, "", bytes)

  defp encode(%Reading{} = r) do
    V1.Reading.encode(%V1.Reading{
      meta: %Meta{event_time_us: r.at_us},
      device_id: r.device,
      district_id: r.district,
      sequence: r.sequence,
      frequency_uhz: r.frequency_uhz,
      power_w: r.power_w
    })
  end

  @doc "Joins the group named like the topic, and tells `listener` how many messages arrive."
  def start_counting(topic, listener) do
    group = [offset_commit_interval_seconds: 1]
    consumer = [begin_offset: :earliest]

    :brod.start_link_group_subscriber(
      __MODULE__,
      topic,
      [topic],
      group,
      consumer,
      :message_set,
      Pulse.Counting,
      listener
    )
  end

  @doc "How many messages the group named like the topic has read, according to Kafka."
  def committed(topic) do
    case :brod.fetch_committed_offsets(Kafka.brokers(), [], topic) do
      {:ok, [%{partitions: partitions}]} -> Enum.sum_by(partitions, & &1.committed_offset)
      _none_yet -> 0
    end
  end

  @doc "How many members Kafka counts in the group named like the topic, dead ones included."
  # The type that brod declares for this answer is not the one it gives.
  @dialyzer {:nowarn_function, members: 1}
  def members(topic) do
    {:ok, [%{members: members}]} = :brod.describe_groups(hd(Kafka.brokers()), [], [topic])
    length(members)
  end

  @doc "Every event message in the topic, as bytes."
  def events(topic) do
    {:ok, {_, messages}} = :brod.fetch(Kafka.brokers(), topic, 0, 0, %{max_wait_time: 200})
    for message <- messages, do: elem(message, 3)
  end

  @doc "What the messages say, without the one field that follows the wall clock. A message sent twice counts once."
  def told(topic) do
    bytes = topic |> events() |> Enum.uniq()
    for b <- bytes, do: b |> GridEvent.decode() |> put_in([Access.key!(:meta), Access.key!(:produced_at)], nil)
  end

  def patiently(check, seconds \\ 60) do
    cond do
      check.() ->
        :ok

      seconds <= 0 ->
        raise "waited in vain"

      true ->
        Process.sleep(200)
        patiently(check, seconds - 0.2)
    end
  end
end
