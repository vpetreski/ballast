defmodule Pulse.Positions do
  @moduledoc """
  Where to continue in Kafka after a crash.

  Readings of a second that is still open exist only in memory, so the place to continue is not behind the last message read
  but at the first message that belongs to an open second. Reading some messages again is harmless; skipping one is not.
  """

  @enforce_keys [:next, :open]
  defstruct @enforce_keys

  @type offsets :: %{non_neg_integer => non_neg_integer}
  @type t :: %__MODULE__{next: offsets, open: %{{non_neg_integer, integer} => non_neg_integer}}

  @spec new(offsets) :: t
  def new(offsets), do: %__MODULE__{next: offsets, open: %{}}

  @doc "Takes note of one message: its partition, its offset and the second its reading belongs to."
  @spec note(t, non_neg_integer, non_neg_integer, integer) :: t
  def note(%__MODULE__{} = positions, partition, offset, second_us) do
    %__MODULE__{
      next: Map.update(positions.next, partition, offset + 1, &max(&1, offset + 1)),
      open: Map.update(positions.open, {partition, second_us}, offset, &min(&1, offset))
    }
  end

  @doc "The seconds before `until_us` are stored, and nobody wants those after `horizon_us`."
  @spec close(t, integer, integer) :: t
  def close(%__MODULE__{} = positions, until_us, horizon_us) do
    open = Map.filter(positions.open, fn {{_partition, second_us}, _offset} -> second_us in until_us..horizon_us//1 end)
    %{positions | open: open}
  end

  @doc "The offset to continue from, for each partition."
  @spec resume(t) :: offsets
  def resume(%__MODULE__{} = positions) do
    Enum.reduce(positions.open, positions.next, fn {{partition, _second_us}, offset}, resume ->
      Map.update!(resume, partition, &min(&1, offset))
    end)
  end
end
