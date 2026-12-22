defmodule Pulse.GridTest do
  @moduledoc """
  The rule that matters most: the event depends on what the grid did, not on how the news of it travelled. Checked with the
  real district and grid processes; only the database is replaced by memory.
  """

  use ExUnit.Case
  use ExUnitProperties

  alias Pulse.{Detector, Island}

  @homes 100
  @scenario Island.scenario()

  # Some fall and recovery. Always deep enough to open an event and calm long enough to close it.
  defp courses do
    gen all rest <- integer(5..40),
            fall <- integer(20_000..120_000),
            depth <- integer(48_500_000..49_700_000),
            low <- integer(1..30) do
      Island.course(rest, fall, depth, low, 150)
    end
  end

  # Everything is on time to within one second of scenario time: a reading may be overtaken by those at most that much
  # younger.
  defp delay(readings), do: Enum.sort_by(readings, &(&1.at_us + :rand.uniform(1_000_001) - 1))

  defp repeat(readings, share), do: Enum.flat_map(readings, &if(:rand.uniform() < share, do: [&1, &1], else: [&1]))

  # Ten homes report in each slot. Up to four of them are lost, others each time. With the one that breaks below, at
  # least five are left, which is what a look needs. With fewer the detector waits for the next slot, and may close an
  # event 0.1 s later.
  defp lose(readings) do
    readings
    |> Enum.group_by(&Detector.slot(&1.at_us))
    |> Enum.flat_map(fn {_slot, homes} -> homes |> Enum.shuffle() |> Enum.drop(:rand.uniform(5) - 1) end)
  end

  # Homes 0 and 10 share a slot. One reports nonsense, the other is half a minute ahead of its time.
  defp break(readings) do
    Enum.map(readings, fn
      %{device: "home-0"} = r -> %{r | frequency_uhz: Enum.random([1, 48_000_000, 50_000_000, 60_000_000])}
      %{device: "home-10"} = r -> %{r | at_us: r.at_us + 30_000_000}
      r -> r
    end)
  end

  property "any order within a second, duplicates, lost readings and two broken homes give the same event, while each slot has a quorum" do
    check all course <- courses(), batch <- integer(1..400), seed <- integer(), max_runs: 100 do
      :rand.seed(:exsss, seed)
      readings = Island.readings(course, @homes)

      {first_low_us, _} = Enum.find(course, fn {_slot, f} -> f < @scenario.open_below_uhz end)
      assert %{events: [opened, closed]} = readings |> Island.logs() |> Island.tell(1_000)
      assert opened.opened_at_us == first_low_us
      assert closed.closed_at_us

      assert %{events: [^opened, ^closed]} =
               readings |> lose() |> break() |> repeat(0.2) |> delay() |> Island.logs() |> Island.tell(batch)
    end
  end

  property "killed at any moments and started again, it stores the same history and the same events, once" do
    check all course <- courses(),
              batch <- integer(20..400),
              crashes <- list_of(integer(0..60), min_length: 1, max_length: 5),
              seed <- integer(),
              max_runs: 100 do
      :rand.seed(:exsss, seed)
      readings = Island.readings(course, @homes)
      undisturbed = readings |> Island.logs() |> Island.tell(1_000)
      assert map_size(undisturbed.rows) > 0

      assert readings |> repeat(0.1) |> delay() |> Island.logs() |> Island.tell(batch, crashes) == undisturbed
    end
  end
end
