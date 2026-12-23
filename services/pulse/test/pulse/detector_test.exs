defmodule Pulse.DetectorTest do
  use ExUnit.Case, async: true

  alias Pulse.{Detector, Island}

  @scenario Island.scenario()

  # One look per entry: the frequency that seven homes report, unless the entry lists them one by one.
  defp events(looks) do
    looks
    |> Enum.reduce({%Detector{}, []}, fn {at_us, seen}, {detector, events} ->
      frequencies = if is_list(seen), do: seen, else: List.duplicate(seen, 7)
      homes = frequencies |> Enum.with_index(&Island.reading(&2, at_us, &1)) |> Map.new(&{&1.device, &1})
      {detector, event} = Detector.step(detector, at_us, homes, @scenario)
      {detector, if(event, do: [event | events], else: events)}
    end)
    |> elem(1)
    |> Enum.reverse()
  end

  test "names events as every other service does" do
    %{"cases" => cases} = "../../conformance/vectors/event_id.json" |> File.read!() |> JSON.decode!()
    assert cases != []
    for c <- cases, do: assert(Detector.event_id(c["grid"], c["opened_at_us"]) == c["event_id"])
  end

  test "finds the one event of the reference trip" do
    trip = Island.trip()
    assert [opened, closed] = events(trip)

    {first_low_us, _} = Enum.find(trip, fn {_at, f} -> f < @scenario.open_below_uhz end)
    {lowest_us, lowest} = Enum.min_by(trip, &elem(&1, 1))
    assert %{opened_at_us: ^first_low_us, closed_at_us: nil} = opened
    assert %{nadir_uhz: ^lowest, nadir_at_us: ^lowest_us} = closed
    assert closed.event_id == opened.event_id
    assert closed.closed_at_us - closed.opened_at_us > @scenario.close_after_us

    # The unit takes 60 of 400 MW, and the island has 3 s of inertia: 50 * 0.15 / 6 = 1.25 Hz per second, before anybody
    # helps.
    assert closed.rocof_uhz_per_s in -1_250_000..-1_000_000
  end

  test "two broken sensors among five change nothing" do
    broken = [1, 1, 50_000_000, 50_000_000, 50_000_000]
    assert events(for n <- 0..50, do: {n * 100_000, broken}) == []
    stuck = [50_000_000, 50_000_000, 49_000_000, 49_000_000, 49_000_000]
    assert [%{nadir_uhz: 49_000_000}] = events(for n <- 0..50, do: {n * 100_000, stuck})
  end

  test "when nearly all homes fall silent in the middle of a fall, the last two do not say how deep it was" do
    second = fn n, homes, f -> for slot <- 0..9, do: {n * 1_000_000 + slot * 100_000, List.duplicate(f, homes)} end
    deeper = [{1_000_000, [49_100_000]}, {1_100_000, [49_100_000]}]
    # Fifty homes in one second, two in the next, nobody for seven, and then all of them again.
    [_opened, closed] = events(second.(0, 5, 49_275_000) ++ deeper ++ Enum.flat_map(9..25, &second.(&1, 5, 49_950_000)))
    assert closed.nadir_uhz == 49_275_000
  end

  test "waits for a fifth home before it believes anything" do
    assert events([{0, [49_000_000]}, {100_000, [49_000_000, 49_000_000]}]) == []
  end

  test "ten calm seconds must be seen, not assumed" do
    low = {0, 49_000_000}
    assert [_opened] = events([low, {1_000_000, 50_000_000}, {30_000_000, 50_000_000}])
    assert [_opened, %{closed_at_us: 11_000_000}] = events([low | for(n <- 1..12, do: {n * 1_000_000, 50_000_000})])
  end

  test "an event that ended in a long silence does not last until somebody is heard again" do
    low = [{0, 49_000_000}, {1_000_000, 49_500_000}]
    assert [opened, closed] = events(low ++ [{600_000_000, 50_000_000}, {601_000_000, 50_000_000}])
    assert closed == %{opened | closed_at_us: 1_100_000, rocof_uhz_per_s: closed.rocof_uhz_per_s}
    # If the frequency is still low, it may be the same failure, so it stays the same event.
    assert [_opened] = events(low ++ [{600_000_000, 49_700_000}, {601_000_000, 50_000_000}])
  end

  test "a dip starts the calm again, and a later fall is another event" do
    course = fn from, seconds, f -> for n <- 0..(seconds - 1), do: {(from + n) * 1_000_000, f} end

    looks =
      course.(0, 1, 49_000_000) ++
        course.(1, 9, 50_000_000) ++
        course.(10, 1, 49_850_000) ++ course.(11, 11, 50_000_000) ++ course.(22, 1, 49_700_000)

    assert [first, %{closed_at_us: 21_000_000}, second] = events(looks)
    assert second.opened_at_us == 22_000_000
    assert second.event_id != first.event_id
  end
end
