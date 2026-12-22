defmodule Pulse.FrontierTest do
  use ExUnit.Case, async: true

  alias Pulse.{Frontier, Island}

  defp homes(range, at_us), do: Enum.map(range, &Island.reading(&1, at_us, 50_000_000))

  test "is as far as the slowest partition, and unknown until every partition has spoken" do
    frontier = Frontier.new([0, 1], 0) |> Frontier.hear(0, homes(1..5, 9_000_000), 0)
    assert Frontier.reached(frontier, 0) == nil
    frontier = Frontier.hear(frontier, 1, homes(6..9, 2_000_000), 10)
    assert Frontier.reached(frontier, 10) == 2_000_000
    assert Frontier.furthest(frontier) == 9_000_000
  end

  test "does not follow a home whose clock runs ahead" do
    frontier = Frontier.new([0], 0) |> Frontier.hear(0, homes(1..5, 1_000_000) ++ homes(6..7, 31_000_000), 0)
    assert Frontier.reached(frontier, 0) == 1_000_000
  end

  test "waits five seconds of wall time for a silent partition" do
    frontier = Frontier.new([0, 1], 0) |> Frontier.hear(0, homes(1..5, 9_000_000), 1_000)
    assert Frontier.reached(frontier, 5_000) == nil
    assert Frontier.reached(frontier, 5_001) == 9_000_000
    assert Frontier.reached(frontier, 60_000) == 9_000_000
  end

  test "forgets homes that went away, so that the others can go on" do
    frontier = Frontier.new([0], 0) |> Frontier.hear(0, homes(1..9, 1_000_000), 0)
    assert frontier |> Frontier.hear(0, homes(1..3, 8_000_000), 4_000) |> Frontier.reached(4_000) == 1_000_000
    assert frontier |> Frontier.hear(0, homes(1..3, 8_000_000), 6_000) |> Frontier.reached(6_000) == 8_000_000
  end
end
