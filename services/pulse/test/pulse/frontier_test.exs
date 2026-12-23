defmodule Pulse.FrontierTest do
  use ExUnit.Case, async: true

  alias Pulse.{Frontier, Island}

  defp homes(range, at_us), do: Enum.map(range, &Island.reading(&1, at_us, 50_000_000))

  test "is as far as the slowest partition, and unknown until every partition has spoken" do
    frontier = Frontier.new([0, 1]) |> Frontier.hear(0, homes(1..5, 9_000_000), 0)
    assert Frontier.reached(frontier, 0) == nil
    frontier = Frontier.hear(frontier, 1, homes(6..9, 2_000_000), 10)
    assert Frontier.reached(frontier, 10) == 2_000_000
    assert Frontier.furthest(frontier) == 9_000_000
  end

  test "does not follow a home whose clock runs ahead" do
    frontier = Frontier.new([0]) |> Frontier.hear(0, homes(1..5, 1_000_000) ++ homes(6..7, 31_000_000), 0)
    assert Frontier.reached(frontier, 0) == 1_000_000
  end

  test "waits five seconds of wall time for a partition that never speaks, from when another one does" do
    frontier = Frontier.new([0, 1]) |> Frontier.hear(0, homes(1..5, 9_000_000), 1_000)
    assert Frontier.reached(frontier, 6_000) == nil
    assert Frontier.reached(frontier, 6_001) == 9_000_000
    assert Frontier.reached(frontier, 60_000) == 9_000_000
  end

  test "after a silence of all, the first to speak does not decide alone" do
    # Nine seconds until Kafka lets the pipeline in, and then six partitions with the same backlog, one after the other.
    first = Frontier.new(0..5) |> Frontier.hear(0, homes(1..5, 9_000_000), 9_000)
    assert Frontier.reached(first, 9_000) == nil
    all = Enum.reduce(1..5, first, &Frontier.hear(&2, &1, homes(1..5, 8_000_000 + &1), 9_000 + &1))
    assert Frontier.reached(all, 9_005) == 8_000_001

    # Kafka goes away and comes back. Partition 1 was the slowest, and is so until it speaks or five seconds are over.
    assert Frontier.reached(all, 30_000) == 8_000_001
    again = Frontier.hear(all, 0, homes(1..5, 30_000_000), 30_000)
    assert Frontier.reached(again, 35_000) == 8_000_001
    assert Frontier.reached(again, 35_001) == 30_000_000
  end

  test "a partition that never speaks holds nobody up, however rarely the others do" do
    Enum.reduce(1..5, Frontier.new([0, 1]), fn minute, frontier ->
      frontier = Frontier.hear(frontier, 0, homes(1..5, minute * 60_000_000), minute * 60_000)
      assert Frontier.reached(frontier, minute * 60_000 + 5_001) == minute * 60_000_000
      frontier
    end)
  end

  test "forgets homes that went away, so that the others can go on" do
    frontier = Frontier.new([0]) |> Frontier.hear(0, homes(1..9, 1_000_000), 0)
    assert frontier |> Frontier.hear(0, homes(1..3, 8_000_000), 4_000) |> Frontier.reached(4_000) == 1_000_000
    assert frontier |> Frontier.hear(0, homes(1..3, 8_000_000), 6_000) |> Frontier.reached(6_000) == 8_000_000
  end
end
