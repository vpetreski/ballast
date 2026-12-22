defmodule Pulse.District do
  @moduledoc """
  One process per district: the newest reading of each of its homes, and the readings of moments that are still open.

  A district that crashes comes back empty and fills up again with the next readings, within a second. The others do not
  notice, and the grid's median hardly does. A process per *home* would be decoration: ten thousand of them would each hold
  one record, never fail alone, and all be asked for every answer.
  """

  use GenServer

  alias Pulse.{Detector, Reading}

  @second_us 1_000_000
  # A home counts as reporting for five seconds, and is forgotten after a minute.
  @reporting_us 5_000_000
  @forget_us 60_000_000

  defstruct homes: %{}, slots: %{}, seconds: %{}

  @type readings :: %{String.t() => Reading.t()}
  @type answer :: %{
          slots: %{integer => readings},
          seconds: %{integer => readings},
          reporting: non_neg_integer,
          power_w: integer
        }

  def start_link(id), do: GenServer.start_link(__MODULE__, id, name: name(id))
  def child_spec(id), do: %{id: id, start: {__MODULE__, :start_link, [id]}}

  @spec name(String.t()) :: GenServer.name()
  def name(id), do: {:via, Registry, {Pulse.Districts, id}}

  @doc "Hands over readings. Returns when they are in, so a district cannot fall behind unnoticed."
  @spec hear(String.t(), [Reading.t()]) :: :ok
  def hear(id, readings), do: GenServer.call(name(id), {:hear, readings})

  @doc """
  Everything before `until_us` is over: gives it back and forgets it. Slots end at `until_us`, seconds at the last whole
  second before it. What claims to be after `horizon_us` is forgotten too.
  """
  @spec close(String.t(), integer, integer) :: answer
  def close(id, until_us, horizon_us), do: GenServer.call(name(id), {:close, until_us, horizon_us})

  @doc "What a district says that is not there at the moment."
  @spec silence() :: answer
  def silence, do: %{slots: %{}, seconds: %{}, reporting: 0, power_w: 0}

  @impl GenServer
  def init(_id), do: {:ok, %__MODULE__{}}

  @impl GenServer
  def handle_call({:hear, readings}, _from, state), do: {:reply, :ok, Enum.reduce(readings, state, &keep/2)}

  def handle_call({:close, until_us, horizon_us}, _from, state) do
    {slots, open_slots} = split(state.slots, until_us, horizon_us)
    {seconds, open_seconds} = split(state.seconds, until_us - @second_us + 1, horizon_us)
    homes = Map.filter(state.homes, fn {_device, r} -> r.at_us >= until_us - @forget_us end)
    reporting = for {_device, r} <- homes, r.at_us >= until_us - @reporting_us, do: r.power_w

    answer = %{slots: slots, seconds: seconds, reporting: length(reporting), power_w: Enum.sum(reporting)}
    {:reply, answer, %__MODULE__{homes: homes, slots: open_slots, seconds: open_seconds}}
  end

  defp keep(reading, state) do
    %__MODULE__{
      homes: put_newest(state.homes, reading),
      slots: put_newest_at(state.slots, Detector.slot(reading.at_us), reading),
      seconds: put_newest_at(state.seconds, second(reading.at_us), reading)
    }
  end

  defp put_newest_at(moments, at_us, reading) do
    Map.update(moments, at_us, %{reading.device => reading}, &put_newest(&1, reading))
  end

  defp put_newest(homes, reading), do: Map.update(homes, reading.device, reading, &Reading.newest(&1, reading))

  defp split(moments, until_us, horizon_us) do
    {over, open} = Map.split_with(moments, fn {at_us, _readings} -> at_us < until_us end)
    {over, Map.filter(open, fn {at_us, _readings} -> at_us <= horizon_us end)}
  end

  @doc "The scenario second a moment belongs to, named by its first microsecond."
  @spec second(integer) :: integer
  def second(at_us), do: at_us - Integer.mod(at_us, @second_us)
end
