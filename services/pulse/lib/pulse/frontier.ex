defmodule Pulse.Frontier do
  @moduledoc """
  Up to which scenario time has everything arrived that is going to arrive?

  The newest time seen would be the wrong answer: one home with a fast clock would close moments that nobody else has reached.
  So each partition of the topic is as far as the *median* of its homes, and the grid is as far as its slowest partition,
  because Kafka keeps no order between partitions. Wall time decides only whom not to wait for any longer. It never decides
  what a reading means, so scenario time may run at any speed.
  """

  alias Pulse.Reading

  @patience_ms 5_000

  @enforce_keys [:partitions]
  defstruct @enforce_keys

  @typep partition :: %{homes: %{String.t() => {integer, integer, integer}}, at_us: integer | nil, heard_ms: integer}
  @type t :: %__MODULE__{partitions: %{non_neg_integer => partition}}

  @spec new([non_neg_integer], integer) :: t
  def new(partitions, now_ms) do
    %__MODULE__{partitions: Map.new(partitions, &{&1, %{homes: %{}, at_us: nil, heard_ms: now_ms}})}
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
    put_in(frontier.partitions[partition], %{homes: homes, at_us: at_us, heard_ms: now_ms})
  end

  @doc """
  The scenario time every partition has reached, or `nil` while that is unknown. A partition that has been silent for five
  seconds of wall time is not waited for, unless all of them are silent.
  """
  @spec reached(t, integer) :: integer | nil
  def reached(%__MODULE__{} = frontier, now_ms) do
    partitions = Map.values(frontier.partitions)
    speaking = Enum.filter(partitions, &(now_ms - &1.heard_ms <= @patience_ms))
    awaited = if speaking == [], do: Enum.filter(partitions, & &1.at_us), else: speaking

    if awaited != [] and Enum.all?(awaited, & &1.at_us) do
      awaited |> Enum.map(& &1.at_us) |> Enum.min()
    end
  end

  @doc "The time of the partition that is furthest ahead, or `nil` before the first reading."
  @spec furthest(t) :: integer | nil
  def furthest(%__MODULE__{} = frontier) do
    frontier.partitions |> Map.values() |> Enum.map(& &1.at_us) |> Enum.reject(&is_nil/1) |> Enum.max(fn -> nil end)
  end
end
