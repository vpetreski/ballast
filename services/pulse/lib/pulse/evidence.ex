defmodule Pulse.Evidence do
  @moduledoc """
  What the homes wrote down themselves, and which falls of the frequency follow from it. Pure: the same evidence gives the
  same falls, whatever order it came in.
  """

  alias Ballast.Common.V1.Signed
  alias Ballast.Device.V1
  alias Pulse.{Detector, District, Keys, Reading, Scenario}

  # A real fall is on the disk of every home that held an order. So a tenth of the homes must have noticed it, and never
  # fewer than a look needs. An award that fewer homes could carry would not hold a grid. [chosen]
  @share 10

  @typedoc "One piece of evidence, as it is kept: the payload stays as the home wrote it."
  @type piece :: %{device: String.t(), from_us: non_neg_integer, to_us: integer, payload: binary}

  @typedoc "An event as it opened, and the same event as it closed."
  @type fall :: {Detector.event(), Detector.event()}

  @typedoc """
  What pulse knows about the time of a fall: how far it has listened, whether it has an event there, and whether it heard
  the homes when this one is said to have begun.
  """
  @type facts :: %{closed_until_us: integer, event?: boolean, heard?: boolean}

  @doc "Reads a message of `device.evidence.v1`, or says why it can never be used."
  @spec parse(binary) :: {:ok, piece} | {:error, String.t()}
  def parse(bytes) do
    with {:ok, %Signed{} = envelope} <- decode(Signed, bytes),
         :ok <- check(Keys.signed?(envelope), "bad signature"),
         {:ok, %V1.Evidence{} = e} <- decode(V1.Evidence, envelope.payload),
         :ok <- check(e.device_id == envelope.device_id, "signed for another device"),
         :ok <- check(0 <= e.from_us and e.from_us < e.to_us, "malformed evidence"),
         :ok <-
           check(Enum.all?(e.samples, &(&1.at_us in e.from_us..e.to_us and &1.frequency_uhz > 0)), "malformed evidence") do
      # Without the copy the payload would hold on to the whole batch it arrived in.
      {:ok, %{device: e.device_id, from_us: e.from_us, to_us: e.to_us, payload: :binary.copy(envelope.payload)}}
    end
  end

  # The decoder raises whatever the broken bytes happen to break.
  defp decode(message, bytes) do
    {:ok, message.decode(bytes)}
  rescue
    _error -> {:error, "not evidence"}
  end

  defp check(true, _reason), do: :ok
  defp check(false, reason), do: {:error, reason}

  @doc """
  The seconds in which enough homes began to write. All homes measure the same grid, so real evidence of one fall begins
  everywhere at once. What begins alone comes from a wrong clock or a lie, and must not even move the beginning of an event.
  `starts` are the homes and the moments at which their pieces begin, `fleet` is how many homes there are.
  """
  @spec agreed([{String.t(), integer}], non_neg_integer) :: [integer]
  def agreed(starts, fleet) do
    homes = Enum.group_by(starts, fn {_device, from_us} -> District.second(from_us) end, &elem(&1, 0))
    needed = max(Detector.quorum(), div(fleet, @share))

    for {second_us, _devices} <- homes,
        near = Enum.flat_map([-1_000_000, 0, 1_000_000], &Map.get(homes, second_us + &1, [])),
        near |> Enum.uniq() |> length() >= needed,
        do: second_us
  end

  @doc "The falls that these payloads show to the same detector that listens to the live readings, oldest first."
  @spec falls([binary], Scenario.t()) :: [fall]
  def falls(payloads, scenario) do
    payloads
    |> Enum.flat_map(&readings/1)
    |> Enum.group_by(&Detector.slot(&1.at_us))
    |> Enum.sort_by(&elem(&1, 0))
    |> Enum.reduce({%Detector{}, []}, fn {slot_us, readings}, {detector, changes} ->
      votes = Enum.reduce(readings, %{}, fn r, votes -> Map.update(votes, r.device, r, &Reading.newest(&1, r)) end)

      case Detector.step(detector, slot_us, votes, scenario) do
        {detector, nil} -> {detector, changes}
        {detector, event} -> {detector, [event | changes]}
      end
    end)
    |> elem(1)
    |> Enum.reverse()
    # The homes go on writing until it is calm. A fall without its end is evidence that is not complete.
    |> Enum.chunk_every(2, 2, :discard)
    |> Enum.map(&List.to_tuple/1)
  end

  defp readings(payload) do
    e = V1.Evidence.decode(payload)

    for s <- e.samples do
      %Reading{
        device: e.device_id,
        district: e.district_id,
        sequence: s.at_us,
        at_us: s.at_us,
        frequency_uhz: s.frequency_uhz,
        power_w: s.power_w
      }
    end
  end

  @doc """
  What to do about a fall. What pulse heard itself always wins: `:known` if it has an event at that time, `:heard` if it
  listened when this one is said to have begun and noticed nothing. It must `:wait` until the live readings have passed.
  """
  @spec decide(fall, facts) :: :name | :known | :heard | :wait
  def decide({_opened, closed}, facts) do
    cond do
      facts.closed_until_us < closed.closed_at_us -> :wait
      facts.event? -> :known
      facts.heard? -> :heard
      true -> :name
    end
  end
end
