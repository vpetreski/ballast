defmodule Pulse.Grid do
  @moduledoc """
  The one process that sees the whole island. It decides which moments are over, runs the detector over them in order, and
  stores what follows: history, events, messages to send and the place to continue from, all in one transaction.

  It crashes when it cannot store. Its supervisor then starts it, the districts and the pipeline again from the last
  transaction, and the readings since then are read again from Kafka.
  """

  use GenServer

  alias Pulse.{Clock, Detector, District, Frontier, Live, Outbox, Positions, Reading, Scenario, Telemetry}

  require Logger

  # How much later than its neighbours in scenario time a reading may arrive and still count.
  # The homes' own concentrator drops what is older than this.
  @lateness_us 1_000_000
  # A home that claims to be further ahead than this of every partition has a broken clock. Its readings are forgotten,
  # or they would fill the memory and hold back the place to continue from.
  @absurd_us 60_000_000

  @enforce_keys [:scenario, :store, :frontier, :positions, :detector, :looked_until_us, :closed_until_us]
  defstruct @enforce_keys

  def start_link(scenario: scenario, partitions: partitions, store: store) do
    GenServer.start_link(__MODULE__, {scenario, partitions, store}, name: __MODULE__)
  end

  @doc "Tells the grid that these readings of one partition are with their districts. Each comes with its offset."
  @spec heard(non_neg_integer, [{non_neg_integer, Reading.t()}, ...]) :: :ok
  def heard(partition, readings), do: GenServer.call(__MODULE__, {:heard, partition, readings}, 30_000)

  @doc "The offset to read a partition from, or `:undefined` if it was never read."
  @spec position(non_neg_integer) :: non_neg_integer | :undefined
  def position(partition), do: GenServer.call(__MODULE__, {:position, partition})

  @impl GenServer
  def init({%Scenario{} = scenario, partitions, store}) do
    {:ok, _timer} = :timer.send_interval(1_000, :look_again)
    saved = store.checkpoint()

    {:ok,
     %__MODULE__{
       scenario: scenario,
       store: store,
       frontier: Frontier.new(partitions, Clock.monotonic_ms()),
       positions: Positions.new(saved.offsets),
       detector: saved.detector,
       looked_until_us: saved.looked_until_us,
       closed_until_us: saved.closed_until_us
     }}
  end

  @impl GenServer
  def handle_call({:heard, partition, readings}, _from, state) do
    now_ms = Clock.monotonic_ms()

    positions =
      Enum.reduce(readings, state.positions, fn {offset, r}, positions ->
        Positions.note(positions, partition, offset, District.second(r.at_us))
      end)

    frontier = Frontier.hear(state.frontier, partition, Enum.map(readings, &elem(&1, 1)), now_ms)
    {:reply, :ok, advance(%{state | positions: positions, frontier: frontier}, now_ms)}
  end

  def handle_call({:position, partition}, _from, state) do
    {:reply, Map.get(Positions.resume(state.positions), partition, :undefined), state}
  end

  # When a partition goes silent, nothing arrives that could tell. Time has to.
  @impl GenServer
  def handle_info(:look_again, state), do: {:noreply, advance(state, Clock.monotonic_ms())}

  defp advance(state, now_ms) do
    case Frontier.reached(state.frontier, now_ms) do
      nil ->
        state

      reached_us ->
        until_us = Detector.slot(reached_us - @lateness_us)
        if until_us > state.looked_until_us, do: close(state, until_us), else: state
    end
  end

  defp close(state, until_us) do
    horizon_us = Frontier.furthest(state.frontier) + @absurd_us
    answers = Map.new(state.scenario.districts, &{&1, ask(&1, until_us, horizon_us)})
    {detector, changes} = look(state, answers)

    closed_until_us = max(District.second(until_us), state.closed_until_us)
    positions = Positions.close(state.positions, closed_until_us, horizon_us)

    # A slot in which nothing happened is not worth a transaction: after a crash it is looked at again.
    if changes != [] or closed_until_us > state.closed_until_us do
      state.store.save(%{
        rows: rows(answers, state.closed_until_us),
        changes: changes,
        event: detector.event,
        detector: detector,
        looked_until_us: until_us,
        closed_until_us: closed_until_us,
        offsets: Positions.resume(positions)
      })
    end

    if changes != [], do: announce(changes)
    show(detector, answers)

    %{
      state
      | detector: detector,
        positions: positions,
        looked_until_us: until_us,
        closed_until_us: closed_until_us
    }
  end

  defp ask(district, until_us, horizon_us) do
    District.close(district, until_us, horizon_us)
  catch
    :exit, reason ->
      Logger.warning(%{msg: "a district did not answer", district: district, reason: inspect(reason)})
      District.silence()
  end

  defp look(state, answers) do
    {late, on_time} =
      answers
      |> Enum.map(fn {_district, answer} -> answer.slots end)
      |> Enum.reduce(%{}, fn slots, all -> Map.merge(all, slots, fn _slot, a, b -> Map.merge(a, b) end) end)
      |> Enum.sort_by(&elem(&1, 0))
      |> Enum.split_while(fn {slot_us, _readings} -> slot_us < state.looked_until_us end)

    Telemetry.count(:late, Enum.sum_by(late, fn {_slot, readings} -> map_size(readings) end))

    Enum.reduce(on_time, {state.detector, []}, fn {slot_us, readings}, {detector, changes} ->
      case Detector.step(detector, slot_us, readings, state.scenario) do
        {detector, nil} -> {detector, changes}
        {detector, event} -> {detector, changes ++ [event]}
      end
    end)
  end

  defp rows(answers, closed_until_us) do
    districts =
      for {district, answer} <- answers, {second_us, readings} <- answer.seconds, second_us >= closed_until_us do
        {district, second_us, Map.values(readings)}
      end

    grid =
      districts
      |> Enum.group_by(&elem(&1, 1), &elem(&1, 2))
      |> Enum.map(fn {second_us, readings} -> {"grid", second_us, Enum.concat(readings)} end)

    for {scope, second_us, readings} <- grid ++ districts do
      frequencies = Enum.map(readings, & &1.frequency_uhz)

      %{
        scope: scope,
        at_us: second_us,
        frequency_median_uhz: Reading.median(frequencies),
        frequency_min_uhz: Enum.min(frequencies),
        frequency_max_uhz: Enum.max(frequencies),
        homes_power_w: readings |> Enum.map(& &1.power_w) |> Enum.sum(),
        reporting: length(readings)
      }
    end
  end

  defp announce(changes) do
    Outbox.wake()

    Enum.each(changes, fn event ->
      Logger.info(Map.put(event, :msg, if(event.closed_at_us, do: "event closed", else: "event opened")))
    end)
  end

  defp show(detector, answers) do
    with {at_us, frequency_uhz} <- Detector.latest(detector) do
      answers = Map.values(answers)

      Live.put(%{
        at_us: at_us,
        frequency_uhz: frequency_uhz,
        homes_power_w: answers |> Enum.map(& &1.power_w) |> Enum.sum(),
        reporting: answers |> Enum.map(& &1.reporting) |> Enum.sum(),
        event: detector.event && brief(detector.event)
      })
    end
  end

  defp brief(event) do
    %{
      event_id: event.event_id,
      phase: if(event.closed_at_us, do: "CLOSED", else: "OPENED"),
      opened_at_us: event.opened_at_us,
      closed_at_us: event.closed_at_us,
      nadir_uhz: event.nadir_uhz,
      nadir_at_us: event.nadir_at_us
    }
  end
end
