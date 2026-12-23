defmodule Pulse.EvidenceTest do
  @moduledoc "An event nobody heard live must get the name it would have had, and nobody may invent one."

  use ExUnit.Case, async: true
  use ExUnitProperties

  alias Ballast.Common.V1.Signed
  alias Ballast.Device.V1
  alias Pulse.{Detector, District, Evidence, Island, Witness}

  @homes 40
  @scenario Island.scenario()

  setup_all do
    Pulse.Keys.load(Application.fetch_env!(:pulse, :keys_file))
  end

  # A fall and its recovery, and a minute of calm: after that the homes have closed their evidence.
  defp courses do
    gen all rest <- integer(5..40),
            fall <- integer(20_000..120_000),
            depth <- integer(48_500_000..49_700_000),
            low <- integer(1..60) do
      Island.course(rest, fall, depth, low, 600)
    end
  end

  defp after_it({slots, course}, next), do: course ++ Enum.map(next, fn {at_us, f} -> {at_us + slots * 100_000, f} end)

  # What the detector makes of live readings that are all there.
  defp live(course) do
    course
    |> Island.readings(@homes)
    |> Enum.group_by(&Detector.slot(&1.at_us))
    |> Enum.sort()
    |> Enum.reduce({%Detector{}, []}, fn {slot, homes}, {detector, events} ->
      {detector, event} = Detector.step(detector, slot, Map.new(homes, &{&1.device, &1}), @scenario)
      {detector, if(event, do: [event | events], else: events)}
    end)
    |> elem(1)
    |> Enum.reverse()
  end

  # As pulse does it, on an island with so many homes.
  defp falls(evidence, fleet \\ 0) do
    agreed = evidence |> Enum.map(&{&1.device_id, &1.from_us}) |> Evidence.agreed(fleet)

    evidence
    |> Enum.filter(&(District.second(&1.from_us) in agreed))
    |> Enum.map(&V1.Evidence.encode/1)
    |> Evidence.falls(@scenario)
  end

  property "evidence names every fall as the live readings would, in any order, with a third of the homes missing and too few liars to count" do
    check all courses <- list_of(courses(), min_length: 1, max_length: 3),
              lost <- integer(0..div(@homes, 3)),
              wrong <- integer(0..div(@homes - lost - 1, 3)),
              seed <- integer(),
              max_runs: 60 do
      :rand.seed(:exsss, seed)
      course = Enum.reduce(courses, [], &after_it({length(&2), &2}, &1))
      heard = live(course)
      assert length(heard) == 2 * length(courses)

      {liars, honest} = 0..(@homes - 1) |> Enum.shuffle() |> Enum.drop(lost) |> Enum.split(wrong)

      lies =
        for home <- liars, evidence <- Witness.write(course, home) do
          shift = Enum.random([-30_000_000, 0, 30_000_000])
          samples = for s <- evidence.samples, do: {s.at_us + shift, Enum.random([1, 48_000_000, 50_000_000])}
          Witness.evidence(home, samples)
        end

      evidence = Enum.shuffle(lies ++ Enum.flat_map(honest, &Witness.write(course, &1)))
      falls = falls(evidence, 10 * (wrong + 1))

      assert Enum.map(falls, fn {opened, _closed} -> opened.event_id end) ==
               heard |> Enum.map(& &1.event_id) |> Enum.dedup()

      for {opened, closed} <- falls, do: assert(closed.closed_at_us > opened.opened_at_us)
    end
  end

  test "four homes cannot show a fall, however much they write" do
    course = Island.course(10, 50_000, 49_000_000, 50, 600)
    write = fn homes -> Enum.flat_map(1..homes, &Witness.write(course, &1)) end
    assert falls(write.(4)) == []
    assert falls(write.(4) ++ write.(4)) == []
    assert [{_opened, _closed}] = falls(write.(5))
  end

  test "a tenth of the homes must have noticed it at the same moment" do
    course = Island.course(10, 50_000, 49_000_000, 50, 600)
    evidence = Enum.flat_map(0..19, &Witness.write(course, &1))
    assert [_fall] = falls(evidence, 200)
    assert falls(evidence, 210) == []
    # One home cannot stand for many.
    assert falls(Enum.map(evidence, &%{&1 | device_id: "home-1"}), 0) == []
  end

  test "a fall whose end is not in the evidence is not told" do
    course = 10 |> Island.course(50_000, 49_000_000, 50, 0) |> Enum.reject(fn {_at, f} -> f > 49_850_000 end)
    assert falls(Enum.flat_map(1..10, &Witness.write(course, &1))) == []
  end

  test "what pulse heard itself always wins" do
    fall = {%{opened_at_us: 100_000_000}, %{closed_at_us: 150_000_000}}
    missed = %{closed_until_us: 200_000_000, event?: false, heard?: false}
    assert Evidence.decide(fall, missed) == :name
    assert Evidence.decide(fall, %{missed | event?: true}) == :known
    assert Evidence.decide(fall, %{missed | heard?: true}) == :heard
    # Live readings that are still on their way may tell of it.
    assert Evidence.decide(fall, %{missed | closed_until_us: 149_000_000, event?: true}) == :wait
  end

  test "only what the home itself signed is evidence, and only if it can be true" do
    evidence = Witness.evidence(1, [{0, 49_900_000}, {1_000_000, 49_700_000}])
    assert {:ok, %{device: "home-1", from_us: 0, to_us: 1_000_000} = piece} = Evidence.parse(Witness.sign(evidence))
    assert V1.Evidence.decode(piece.payload) == evidence

    assert Evidence.parse("this is not protobuf") == {:error, "not evidence"}

    for key <- ["device:home-2", "meter:home-1", "device:home-9999"] do
      assert Evidence.parse(Witness.sign(evidence, key)) == {:error, "bad signature"}
    end

    signed = Signed.decode(Witness.sign(evidence))

    for forged <- [
          %{signed | signature: "short"},
          %{signed | signature: ""},
          %{signed | payload: signed.payload <> " "}
        ] do
      assert Evidence.parse(Signed.encode(forged)) == {:error, "bad signature"}
    end

    for wrong <- [%{evidence | to_us: 0}, %{evidence | from_us: -1}, %{evidence | from_us: 500_000}] do
      assert Evidence.parse(Witness.sign(wrong)) == {:error, "malformed evidence"}
    end
  end
end
