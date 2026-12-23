defmodule Pulse.Hindsight do
  @moduledoc """
  Names the events that nobody heard live. The live path may lose everything, for instance while Kafka is away. The evidence
  of the homes arrives in the end, and without an event it would never be paid.

  Evidence for a time that pulse heard completely is dropped at once, which is what happens to nearly all of it. The rest
  waits in the database until no more arrives, and is then shown to the detector.
  """

  use GenServer

  alias Pulse.{Clock, District, Evidence, Outbox, Scenario, Store}

  require Logger

  @second_us 1_000_000
  # Evidence of one failure comes from all homes at about the same time, but a concentrator that lost its gateway may
  # wait ten seconds before it tries again. Nobody is in a hurry here. [chosen]
  @quiet_ms 15_000
  # Somebody who never stops sending must not hold up the others. [chosen]
  @longest_ms 60_000
  # So many homes speak for all that began to write in the same second. The samples of ten thousand would not fit into
  # memory, and the middle one of two hundred is no worse. [chosen]
  @voters 200

  # `span` is the time that the evidence is about which was not looked at yet, or `nil`.
  @enforce_keys [:scenario, :span, :since_ms, :heard_ms]
  defstruct @enforce_keys

  def start_link(%Scenario{} = scenario), do: GenServer.start_link(__MODULE__, scenario, name: __MODULE__)

  @doc "Takes over evidence. When it returns, what matters of it is in the database."
  @spec keep([Evidence.piece(), ...]) :: :ok
  def keep(pieces), do: GenServer.call(__MODULE__, {:keep, pieces}, 30_000)

  @impl GenServer
  def init(scenario) do
    {:ok, _timer} = :timer.send_interval(1_000, :look)
    now_ms = Clock.monotonic_ms()
    {:ok, %__MODULE__{scenario: scenario, span: Store.evidence_span(), since_ms: now_ms, heard_ms: now_ms}}
  end

  @impl GenServer
  def handle_call({:keep, pieces}, _from, state) do
    {:reply, :ok, pieces |> missed(state.scenario) |> wait_for(state)}
  end

  @impl GenServer
  def handle_info(:look, %{span: nil} = state), do: {:noreply, state}

  def handle_info(:look, state) do
    now_ms = Clock.monotonic_ms()

    if now_ms - state.heard_ms >= @quiet_ms or now_ms - state.since_ms >= @longest_ms do
      span = if :wait in look(state), do: state.span
      # Hibernating gives back the memory that the samples took.
      {:noreply, %{state | span: span, since_ms: now_ms, heard_ms: now_ms}, :hibernate}
    else
      {:noreply, state}
    end
  end

  # An event ends with some seconds of calm, so none began in the last seconds of a piece.
  defp missed(pieces, scenario) do
    until_us = &(&1.to_us - scenario.close_after_us + @second_us)
    first_us = pieces |> Enum.map(& &1.from_us) |> Enum.min()
    last_us = pieces |> Enum.map(until_us) |> Enum.max()
    heard = Store.heard(first_us - @second_us, last_us)

    Enum.reject(pieces, fn piece ->
      seconds = District.second(piece.from_us - @second_us)..until_us.(piece)//@second_us
      Enum.all?(seconds, &MapSet.member?(heard, &1))
    end)
  end

  defp wait_for([], state), do: state

  defp wait_for(pieces, state) do
    :ok = Store.keep_evidence(pieces)
    now_ms = Clock.monotonic_ms()
    {from_us, to_us} = state.span || {hd(pieces).from_us, hd(pieces).to_us}

    span = {
      pieces |> Enum.map(& &1.from_us) |> Enum.min() |> min(from_us),
      pieces |> Enum.map(& &1.to_us) |> Enum.max() |> max(to_us)
    }

    %{state | span: span, since_ms: if(state.span, do: state.since_ms, else: now_ms), heard_ms: now_ms}
  end

  defp look(state) do
    starts = Store.evidence_starts(state.span)
    agreed = Evidence.agreed(starts, Store.fleet())
    alone = Enum.count(starts, fn {_device, from_us} -> District.second(from_us) not in agreed end)
    if alone > 0, do: Logger.warning(%{msg: "evidence that too few homes agree with", pieces: alone})

    for {opened, closed} = fall <- agreed |> Store.evidence(@voters) |> Evidence.falls(state.scenario) do
      decision = Evidence.decide(fall, Store.facts(fall))

      if decision == :name do
        :ok = Store.save_late(opened, closed)
        Outbox.wake()
        Logger.info(Map.put(closed, :msg, "event named from evidence"))
      end

      decision
    end
  end
end
