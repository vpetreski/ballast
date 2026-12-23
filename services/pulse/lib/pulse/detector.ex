defmodule Pulse.Detector do
  @moduledoc """
  Decides when the grid is in trouble. Pure: the same readings give the same events, whoever asks and however often.

  Time is cut into slots of 100 ms. One *look* is the median frequency of the homes that reported in a slot. If fewer than
  five did, the following slots are added until there are enough, so two broken sensors can never outvote the rest. An event
  opens with the first look below one threshold and closes with the first look that ends ten calm seconds above another.

  If nobody was heard for long and the grid is calm afterwards, the event ended in between, nobody knows when. It closes with
  the last look before the silence, so that it does not claim the time of another fall in there.
  """

  alias Pulse.{Reading, Scenario}

  @slot_us 100_000
  @quorum 5
  # The slope is taken over at least half a second, or the step between two neighbouring looks would exaggerate it.
  @slope_us 500_000
  # Nobody can say that the grid was calm while nobody was heard.
  @silence_us 2_000_000
  # A home ends a piece of evidence after 30 s of calm. A shorter silence cannot hide a fall with evidence of its own.
  @deaf_us 30_000_000

  defstruct event: nil, calm_since_us: nil, looks: [], waiting: %{}

  @type event :: %{
          event_id: String.t(),
          opened_at_us: integer,
          closed_at_us: integer | nil,
          nadir_uhz: integer,
          nadir_at_us: integer,
          rocof_uhz_per_s: integer
        }
  @type t :: %__MODULE__{
          event: event | nil,
          calm_since_us: integer | nil,
          looks: [{integer, integer}],
          waiting: %{String.t() => Reading.t()}
        }

  @doc "The slot a moment belongs to, named by its first microsecond."
  @spec slot(integer) :: integer
  def slot(at_us), do: at_us - Integer.mod(at_us, @slot_us)

  @doc "How many homes a look needs."
  @spec quorum() :: pos_integer
  def quorum, do: @quorum

  @doc "The newest look, `{at_us, frequency_uhz}`."
  @spec latest(t) :: {integer, integer} | nil
  def latest(%__MODULE__{looks: looks}), do: List.first(looks)

  @doc """
  Adds the readings of the next slot, one per home. Slots must come in the order of time.
  Returns the event that opened or closed with it, if one did.
  """
  @spec step(t, integer, %{String.t() => Reading.t()}, Scenario.t()) :: {t, event | nil}
  def step(%__MODULE__{} = detector, slot_us, readings, scenario) do
    waiting = Map.merge(detector.waiting, readings, fn _device, a, b -> Reading.newest(a, b) end)

    if map_size(waiting) < @quorum do
      {%{detector | waiting: waiting}, nil}
    else
      frequency = waiting |> Enum.map(fn {_device, r} -> r.frequency_uhz end) |> Reading.median()
      look(%{detector | waiting: %{}}, slot_us, frequency, scenario)
    end
  end

  defp look(%{event: event} = detector, at_us, f, scenario) when event == nil or event.closed_at_us != nil do
    {detector, slope} = remember(detector, at_us, f)

    if f < scenario.open_below_uhz do
      event = %{
        event_id: event_id("island", at_us),
        opened_at_us: at_us,
        closed_at_us: nil,
        nadir_uhz: f,
        nadir_at_us: at_us,
        rocof_uhz_per_s: min(slope, 0)
      }

      {%{detector | event: event, calm_since_us: nil}, event}
    else
      {detector, nil}
    end
  end

  defp look(%{looks: [{before_us, _f} | _]} = detector, at_us, f, scenario)
       when at_us - before_us > @deaf_us and f > scenario.close_above_uhz do
    {detector, _slope} = remember(detector, at_us, f)
    event = %{detector.event | closed_at_us: before_us + @slot_us}
    {%{detector | event: event, calm_since_us: nil}, event}
  end

  defp look(%{event: event, looks: [{before_us, _f} | _]} = detector, at_us, f, scenario) do
    {detector, slope} = remember(detector, at_us, f)
    event = %{event | rocof_uhz_per_s: min(event.rocof_uhz_per_s, slope)}
    event = if f < event.nadir_uhz, do: %{event | nadir_uhz: f, nadir_at_us: at_us}, else: event

    calm_since_us =
      cond do
        f <= scenario.close_above_uhz -> nil
        at_us - before_us > @silence_us -> at_us
        true -> detector.calm_since_us || at_us
      end

    if calm_since_us != nil and at_us - calm_since_us >= scenario.close_after_us do
      event = %{event | closed_at_us: at_us}
      {%{detector | event: event, calm_since_us: nil}, event}
    else
      {%{detector | event: event, calm_since_us: calm_since_us}, nil}
    end
  end

  # Keeps the looks of the last half second and the one before them, and returns the slope since that one.
  defp remember(detector, at_us, f) do
    {recent, older} = Enum.split_while(detector.looks, fn {t, _f} -> at_us - t < @slope_us end)
    looks = [{at_us, f} | recent] ++ Enum.take(older, 1)

    slope =
      case older do
        [{t, before} | _] -> div((f - before) * 1_000_000, at_us - t)
        [] -> 0
      end

    {%{detector | looks: looks}, slope}
  end

  @doc "Named after the scenario second in which it opened: `conformance/vectors/event_id.json`."
  @spec event_id(String.t(), integer) :: String.t()
  def event_id(grid, opened_at_us) do
    :crypto.hash(:sha256, "#{grid}|#{div(opened_at_us, 1_000_000)}")
    |> Base.encode16(case: :lower)
    |> binary_part(0, 16)
  end
end
