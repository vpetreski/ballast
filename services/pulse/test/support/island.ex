defmodule Pulse.Island do
  @moduledoc "A small island for tests: a course of the frequency, and homes that report it badly."

  alias Pulse.{District, Grid, MemoryStore, Reading, Scenario}

  @scenario "../../scenario/island.toml"
  @partitions 6
  @slot_us 100_000

  def scenario, do: Scenario.load(@scenario)

  @doc "Case B of the reference model, one value every tenth of a second."
  def trip do
    %{"B" => %{"trace" => trace}} = "../../conformance/vectors/trip.json" |> File.read!() |> JSON.decode!()
    for [at_s, hz | _] <- trace, do: {round(at_s * 1_000_000), round(hz * 1_000_000)}
  end

  @doc """
  A fall and a recovery: rest, a fall at `fall` microhertz per slot down to `depth`, a while down there, the same way back
  and `calm` seconds of rest. A list of `{slot_us, frequency_uhz}`.
  """
  def course(rest_slots, fall, depth, low_slots, calm_slots) do
    way = 50_000_000..depth//-fall |> Enum.to_list()

    (List.duplicate(50_000_000, rest_slots) ++
       way ++ List.duplicate(depth, low_slots) ++ Enum.reverse(way) ++ List.duplicate(50_000_000, calm_slots))
    |> Enum.with_index(fn frequency, n -> {n * @slot_us, frequency} end)
  end

  @doc "Every home reports once a second at its own moment, and all homes of one slot see the same frequency."
  def readings(course, homes) do
    for {slot_us, frequency} <- course, home <- 0..(homes - 1), rem(div(slot_us, @slot_us), 10) == rem(home, 10) do
      reading(home, slot_us + rem(home * 7_919, @slot_us), frequency)
    end
  end

  def reading(home, at_us, frequency) do
    %Reading{
      device: "home-#{home}",
      district: "district-" <> String.pad_leading("#{rem(home, 20)}", 2, "0"),
      sequence: div(at_us, 1_000),
      at_us: at_us,
      frequency_uhz: frequency,
      power_w: max(50_000_000 - frequency, 0) |> div(1_000)
    }
  end

  @doc "The readings as Kafka would keep them: one log per partition, a home always in the same one."
  def logs(readings) do
    logs = Enum.group_by(readings, &:erlang.phash2(&1.device, @partitions))
    Map.new(0..(@partitions - 1), &{&1, logs[&1] || []})
  end

  @doc """
  Reads the logs to the end in batches, from a random partition each time, and returns what was stored. With `crashes`, the
  grid and all districts are killed after that many batches each time, and start again from the last checkpoint.
  """
  def tell(logs, batch, crashes \\ []) do
    ExUnit.Callbacks.start_supervised!(MemoryStore)
    logs = Map.new(logs, fn {partition, readings} -> {partition, List.to_tuple(readings)} end)

    for batches <- crashes ++ [:infinity] do
      ExUnit.Callbacks.start_supervised!({Registry, keys: :unique, name: Pulse.Districts})
      for district <- scenario().districts, do: ExUnit.Callbacks.start_supervised!({District, district})

      ExUnit.Callbacks.start_supervised!(
        {Grid, scenario: scenario(), partitions: Map.keys(logs), store: MemoryStore},
        restart: :temporary
      )

      offsets = Map.new(logs, fn {partition, _} -> {partition, start(Grid.position(partition))} end)
      read(logs, offsets, batch, batches)

      ExUnit.Callbacks.stop_supervised!(Grid)
      for district <- scenario().districts, do: ExUnit.Callbacks.stop_supervised!(district)
      ExUnit.Callbacks.stop_supervised!(Pulse.Districts)
    end

    told = MemoryStore.told()
    ExUnit.Callbacks.stop_supervised!(MemoryStore)
    told
  end

  defp start(:undefined), do: 0
  defp start(offset), do: offset

  defp read(_logs, _offsets, _batch, 0), do: :ok

  defp read(logs, offsets, batch, batches) do
    case Enum.filter(offsets, fn {partition, offset} -> offset < tuple_size(logs[partition]) end) do
      [] ->
        :ok

      unread ->
        {partition, from} = Enum.random(unread)
        until = min(from + batch, tuple_size(logs[partition]))
        with_offsets = for offset <- from..(until - 1), do: {offset, elem(logs[partition], offset)}

        with_offsets
        |> Enum.map(&elem(&1, 1))
        |> Enum.group_by(& &1.district)
        |> Enum.each(fn {district, readings} -> District.hear(district, readings) end)

        Grid.heard(partition, with_offsets)
        read(logs, Map.put(offsets, partition, until), batch, if(batches == :infinity, do: batches, else: batches - 1))
    end
  end
end
