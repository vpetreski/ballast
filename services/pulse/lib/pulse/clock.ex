defmodule Pulse.Clock do
  @moduledoc """
  The only place that reads a clock. Everything about the grid follows scenario time, which arrives inside the readings.
  """

  @doc "For timeouts. It has no meaning outside this process."
  @spec monotonic_ms() :: integer
  def monotonic_ms, do: System.monotonic_time(:millisecond)

  @doc "For the `produced_at` of a message."
  @spec wall() :: Google.Protobuf.Timestamp.t()
  def wall do
    now = System.os_time(:nanosecond)
    %Google.Protobuf.Timestamp{seconds: div(now, 1_000_000_000), nanos: rem(now, 1_000_000_000)}
  end
end
