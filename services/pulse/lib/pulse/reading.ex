defmodule Pulse.Reading do
  @moduledoc "One live reading of one home, checked and without its envelope."

  alias Ballast.Device.V1

  @enforce_keys [:device, :district, :sequence, :at_us, :frequency_uhz, :power_w]
  defstruct @enforce_keys

  @type t :: %__MODULE__{
          device: String.t(),
          district: String.t(),
          sequence: integer,
          at_us: non_neg_integer,
          frequency_uhz: pos_integer,
          power_w: integer
        }

  @doc "Reads a message of `telemetry.readings.v1`, or says why it can never be used."
  @spec parse(binary, [String.t()]) :: {:ok, t} | {:error, String.t()}
  def parse(bytes, districts) do
    with {:ok, %V1.Reading{} = r} <- decode(bytes),
         :ok <- check(r.meta != nil and r.meta.event_time_us >= 0, "no usable event time"),
         :ok <- check(r.device_id != "", "no device"),
         :ok <- check(r.district_id in districts, "unknown district"),
         :ok <- check(r.frequency_uhz > 0, "no frequency") do
      {:ok,
       %__MODULE__{
         device: r.device_id,
         district: r.district_id,
         sequence: r.sequence,
         at_us: r.meta.event_time_us,
         frequency_uhz: r.frequency_uhz,
         power_w: r.power_w
       }}
    end
  end

  # The decoder raises whatever the broken bytes happen to break.
  defp decode(bytes) do
    {:ok, V1.Reading.decode(bytes)}
  rescue
    _error -> {:error, "not a reading"}
  end

  defp check(true, _reason), do: :ok
  defp check(false, reason), do: {:error, reason}

  @doc "Of two readings of one home the newer wins: the higher sequence number, whichever arrived first."
  @spec newest(t, t) :: t
  def newest(a, b), do: if(a.sequence >= b.sequence, do: a, else: b)

  @doc "The lower median: always a value that some home really reported."
  @spec median([integer, ...]) :: integer
  def median(values) do
    sorted = Enum.sort(values)
    Enum.at(sorted, div(length(sorted) - 1, 2))
  end
end
