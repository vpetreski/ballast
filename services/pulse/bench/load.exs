# Ten thousand homes that talk once a second, in real time, with a trip in the middle. Then: how did pulse do?
#
#   mix run --no-start bench/load.exs [SECONDS] [HOMES]
#
# Needs KAFKA_BROKERS and a running pulse that has seen no other readings. Every reading carries the wall time at which it
# was produced in its Kafka record, and so does every event: the difference is the time to detect.
alias Ballast.Common.V1.Meta
alias Ballast.Device.V1.Reading
alias Ballast.Grid.V1.GridEvent

Logger.configure(level: :warning)

[seconds, homes] =
  System.argv() |> Enum.map(&String.to_integer/1) |> then(&(&1 ++ Enum.drop([120, 10_000], length(&1))))

Application.put_env(:pulse, :kafka_brokers, System.get_env("KAFKA_BROKERS", "kafka:9092"))
{:ok, _} = Application.ensure_all_started([:brod])
brokers = Pulse.Kafka.brokers()
topic = "telemetry.readings.v1"
:ok = :brod.start_client(brokers, :load, [])
:ok = :brod.start_producer(:load, topic, required_acks: -1, max_batch_size: 1_000_000)
{:ok, partitions} = :brod.get_partitions_count(:load, topic)

%{"B" => %{"trace" => trace}} = "../../conformance/vectors/trip.json" |> File.read!() |> JSON.decode!()
trip = trace |> Enum.map(fn [_, hz | _] -> round(hz * 1_000_000) end) |> List.to_tuple()
# The unit trips five seconds into the trace, and the trace starts in the middle of the run.
start_tick = div(seconds, 2) * 10

frequency = fn tick ->
  if tick < start_tick, do: 50_000_000, else: elem(trip, min(tick - start_tick, tuple_size(trip) - 1))
end

known =
  for home <- 0..(homes - 1) do
    id = "home-" <> String.pad_leading("#{home + 1}", 5, "0")
    {id, "district-" <> String.pad_leading("#{rem(home, 20)}", 2, "0"), :erlang.phash2(id, partitions)}
  end
  |> Enum.with_index()
  |> Enum.group_by(fn {_, n} -> rem(n, 10) end, &elem(&1, 0))

began = System.monotonic_time(:millisecond)

late =
  Enum.reduce(0..(seconds * 10 - 1), 0, fn tick, worst ->
    wait = began + tick * 100 - System.monotonic_time(:millisecond)
    if wait > 0, do: Process.sleep(wait)
    f = frequency.(tick)

    known[rem(tick, 10)]
    |> Enum.with_index(fn {id, district, partition}, n ->
      at_us = tick * 100_000 + rem(n * 97, 100_000)
      meta = %Meta{message_id: "reading-#{id}-#{tick}", event_time_us: at_us, producer: "load"}

      message = %Reading{
        meta: meta,
        device_id: id,
        district_id: district,
        sequence: tick + 1,
        frequency_uhz: f,
        power_w: 100
      }

      {partition, %{key: id, value: Reading.encode(message)}}
    end)
    |> Enum.group_by(&elem(&1, 0), &elem(&1, 1))
    |> Enum.each(fn {partition, batch} -> {:ok, _} = :brod.produce(:load, topic, partition, "", batch) end)

    max(worst, -wait)
  end)

took = System.monotonic_time(:millisecond) - began
IO.puts("sent #{seconds * homes} readings in #{took / 1_000} s; the sender itself was at most #{max(late, 0)} ms late")

lag = fn ->
  {:ok, [%{partitions: committed}]} = :brod.fetch_committed_offsets(brokers, [], "pulse")

  Enum.sum_by(committed, fn %{partition_index: p, committed_offset: offset} ->
    {:ok, newest} = :brod.resolve_offset(brokers, topic, p, :latest)
    newest - offset
  end)
end

IO.puts("lag right after the last reading: #{lag.()} readings (committed once a second)")
Process.sleep(3_000)
IO.puts("lag three seconds later: #{lag.()} readings")

first_low = Enum.find(0..(seconds * 10), &(frequency.(&1) < 49_800_000))

low_ts =
  for partition <- 0..(partitions - 1), reduce: :infinity do
    earliest ->
      # Readings of one tick are together, so look from a guess onwards.
      {:ok, newest} = :brod.resolve_offset(brokers, topic, partition, :latest)
      from = max(trunc(newest * (first_low / (seconds * 10))) - 2_000, 0)
      {:ok, {_, messages}} = :brod.fetch(:load, topic, partition, from, %{max_bytes: 1_000_000})

      messages
      |> Enum.filter(&(Reading.decode(elem(&1, 3)).frequency_uhz < 49_800_000))
      |> Enum.map(&elem(&1, 5))
      |> Enum.min(fn -> :infinity end)
      |> min(earliest)
  end

{:ok, {_, events}} = :brod.fetch(:load, "grid.events.v1", 0, 0)

for message <- events, event = GridEvent.decode(elem(message, 3)) do
  IO.puts("#{event.phase} #{event.event_id} opened_at_us=#{event.opened_at_us} nadir_uhz=#{event.nadir_uhz}")

  if event.phase == :GRID_EVENT_PHASE_OPENED do
    IO.puts("from the first low reading in Kafka to OPENED in Kafka: #{elem(message, 5) - low_ts} ms")
  end
end
