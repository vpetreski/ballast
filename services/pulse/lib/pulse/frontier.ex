defmodule Pulse.Frontier do
  @moduledoc """
  Up to which scenario time has everything arrived that is going to arrive?

  The newest time seen would be the wrong answer: one home with a fast clock would close moments that nobody else has reached.
  So each partition of the topic is as far as the *median* of its homes, and the grid is as far as its slowest partition,
  because Kafka keeps no order between partitions. Wall time decides only whom not to wait for any longer. It never decides
  what a reading means, so scenario time may run at any speed.

  Silence counts only while somebody speaks. After a start, or when Kafka was away, all partitions are silent for as long
  as it takes to join the group again, and then one of them is first. It must not close what the others have yet to say.
  """

  alias Pulse.Reading

  @patience_ms 5_000

  # `woke_ms` is when a partition spoke after all had been silent.
  @enforce_keys [:partitions, :woke_ms]
  defstruct @enforce_keys

  @typep partition :: %{
           homes: %{String.t() => {integer, integer, integer}},
           at_us: integer | nil,
           heard_ms: integer | nil
         }
  @type t :: %__MODULE__{partitions: %{non_neg_integer => partition}, woke_ms: integer | nil}

  @spec new([non_neg_integer]) :: t
  def new(partitions) do
    %__MODULE__{partitions: Map.new(partitions, &{&1, %{homes: %{}, at_us: nil, heard_ms: nil}}), woke_ms: nil}
  end

  @doc "Takes note of readings from one partition."
  @spec hear(t, non_neg_integer, [Reading.t(), ...], integer) :: t
  def hear(%__MODULE__{} = frontier, partition, readings, now_ms) do
    known = get_in(frontier.partitions, [partition, :homes]) || %{}

    homes =
      readings
      |> Enum.reduce(known, fn r, homes ->
        case homes[r.device] do
          {sequence, _at, _heard} when sequence > r.sequence -> homes
          _older -> Map.put(homes, r.device, {r.sequence, r.at_us, now_ms})
        end
      end)
      |> Map.filter(fn {_device, {_sequence, _at, heard}} -> now_ms - heard <= @patience_ms end)

    at_us = homes |> Enum.map(fn {_device, {_sequence, at, _heard}} -> at end) |> Reading.median()
    woke_ms = if heard_since(frontier, now_ms - @patience_ms) == [], do: now_ms, else: frontier.woke_ms
    partitions = Map.put(frontier.partitions, partition, %{homes: homes, at_us: at_us, heard_ms: now_ms})
    %__MODULE__{partitions: partitions, woke_ms: woke_ms}
  end

  @doc """
  The scenario time every partition has reached, or `nil` while that is unknown. A partition that has been silent for five
  seconds of wall time, while others spoke, is not waited for.
  """
  @spec reached(t, integer) :: integer | nil
  def reached(%__MODULE__{woke_ms: nil}, _now_ms), do: nil

  def reached(%__MODULE__{} = frontier, now_ms) do
    since_ms = now_ms - @patience_ms

    awaited =
      cond do
        frontier.woke_ms >= since_ms -> Map.values(frontier.partitions)
        (speaking = heard_since(frontier, since_ms)) != [] -> speaking
        true -> heard_since(frontier, frontier.woke_ms)
      end

    if Enum.all?(awaited, & &1.at_us), do: awaited |> Enum.map(& &1.at_us) |> Enum.min()
  end

  defp heard_since(frontier, since_ms) do
    for {_partition, %{heard_ms: heard_ms} = p} when heard_ms != nil <- frontier.partitions, heard_ms >= since_ms, do: p
  end

  @doc "The time of the partition that is furthest ahead, or `nil` before the first reading."
  @spec furthest(t) :: integer | nil
  def furthest(%__MODULE__{} = frontier) do
    frontier.partitions |> Map.values() |> Enum.map(& &1.at_us) |> Enum.reject(&is_nil/1) |> Enum.max(fn -> nil end)
  end
end
