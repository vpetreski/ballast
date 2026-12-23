defmodule Pulse.Store do
  @moduledoc "Everything pulse must not forget, in PostgreSQL."

  import Ecto.Query

  alias Ballast.Common.V1.Meta
  alias Ballast.Grid.V1.GridEvent
  alias Pulse.{Clock, Detector, District, Evidence, Positions, Repo, Telemetry}

  @retention_us 24 * 3_600 * 1_000_000
  # Rows live an hour longer than anybody may ask for them, so a question never races their deletion.
  @margin_us 3_600 * 1_000_000
  # PostgreSQL takes 65,535 parameters in one statement, and a row needs seven.
  @rows_at_once 5_000

  @type checkpoint :: %{
          offsets: Positions.offsets(),
          detector: Detector.t(),
          looked_until_us: integer,
          closed_until_us: integer
        }

  @doc "Brings the tables up to date. A child of the supervisor that has nothing left to do afterwards."
  @spec migrate() :: :ignore
  def migrate do
    _versions = Ecto.Migrator.run(Repo, :up, all: true, log: false)
    :ignore
  end

  @doc "Where the last transaction left off, or the beginning."
  @spec checkpoint() :: checkpoint
  def checkpoint do
    fields = [:offsets, :detector, :looked_until_us, :closed_until_us]

    case Repo.one(from(c in "checkpoint", select: map(c, ^fields))) do
      nil -> %{offsets: %{}, detector: %Detector{}, looked_until_us: 0, closed_until_us: 0}
      row -> %{row | offsets: :erlang.binary_to_term(row.offsets), detector: :erlang.binary_to_term(row.detector)}
    end
  end

  @doc "Stores one step of the grid, whole or not at all."
  @spec save(%{
          rows: [map],
          changes: [Detector.event()],
          event: Detector.event() | nil,
          detector: Detector.t(),
          looked_until_us: integer,
          closed_until_us: integer,
          offsets: Positions.offsets()
        }) :: :ok
  def save(step) do
    {:ok, :ok} =
      Repo.transact(fn ->
        # First, because it is the one that refuses: see below.
        {1, _} = save_checkpoint(step)

        # A second that is stored never changes.
        step.rows
        |> Enum.chunk_every(@rows_at_once)
        |> Enum.each(&Repo.insert_all("seconds", &1, on_conflict: :nothing))

        Repo.delete_all(from(s in "seconds", where: s.at_us < ^(step.closed_until_us - @retention_us - @margin_us)))
        Enum.each(step.changes, &save_change/1)
        # While it lasts, an event keeps falling. Whoever asks should see how far.
        _ = if step.event != nil and step.event.closed_at_us == nil, do: update_open(step.event)
        {:ok, :ok}
      end)

    :ok
  end

  # An instance that lost its lock and does not know it yet must not overwrite the work of its successor.
  defp save_checkpoint(step) do
    row = %{
      id: 1,
      looked_until_us: step.looked_until_us,
      closed_until_us: step.closed_until_us,
      offsets: :erlang.term_to_binary(step.offsets),
      detector: :erlang.term_to_binary(step.detector)
    }

    newer =
      from(c in "checkpoint",
        where: c.looked_until_us < ^step.looked_until_us,
        update: [
          set: [
            looked_until_us: ^row.looked_until_us,
            closed_until_us: ^row.closed_until_us,
            offsets: ^row.offsets,
            detector: ^row.detector
          ]
        ]
      )

    Repo.insert_all("checkpoint", [row], on_conflict: newer, conflict_target: [:id])
  end

  defp save_change(%{closed_at_us: nil} = event) do
    {inserted, _} = Repo.insert_all("events", [event], on_conflict: :nothing)
    if inserted == 1, do: enqueue(event, :GRID_EVENT_PHASE_OPENED, event.opened_at_us)
  end

  defp save_change(event) do
    if update_open(event) == 1, do: enqueue(event, :GRID_EVENT_PHASE_CLOSED, event.closed_at_us)
  end

  defp update_open(event) do
    changed = event |> Map.delete(:event_id) |> Map.to_list()

    {updated, _} =
      Repo.update_all(from(e in "events", where: e.event_id == ^event.event_id and is_nil(e.closed_at_us)),
        set: changed
      )

    updated
  end

  defp enqueue(event, phase, at_us) do
    name = if phase == :GRID_EVENT_PHASE_OPENED, do: "opened", else: "closed"

    message = %GridEvent{
      meta: %Meta{
        message_id: "event-#{event.event_id}-#{name}",
        event_time_us: at_us,
        produced_at: Clock.wall(),
        producer: "pulse"
      },
      event_id: event.event_id,
      kind: :GRID_EVENT_KIND_UNDERFREQUENCY,
      phase: phase,
      opened_at_us: event.opened_at_us,
      closed_at_us: event.closed_at_us || 0,
      nadir_uhz: event.nadir_uhz,
      nadir_at_us: event.nadir_at_us,
      rocof_uhz_per_s: event.rocof_uhz_per_s
    }

    row = %{
      key: "grid",
      message: GridEvent.encode(message),
      traceparent: Telemetry.event("grid event #{name}", event.event_id)
    }

    {1, _} = Repo.insert_all("outbox", [row])
  end

  @doc "Stores an event that was over before anybody heard of it, with both messages. One that is already there stays."
  @spec save_late(Detector.event(), Detector.event()) :: :ok
  def save_late(opened, closed) do
    {:ok, :ok} = Repo.transact(fn -> {:ok, Enum.each([opened, closed], &save_change/1)} end)
    :ok
  end

  @doc "The seconds in this span that enough homes told live."
  @spec heard(integer, integer) :: MapSet.t(integer)
  def heard(from_us, to_us), do: from_us |> heard_between(to_us) |> Repo.all() |> MapSet.new()

  defp heard_between(from_us, to_us) do
    from(s in "seconds",
      where: s.scope == "grid" and s.reporting >= ^Detector.quorum(),
      where: s.at_us >= ^District.second(from_us) and s.at_us <= ^to_us,
      select: s.at_us
    )
  end

  @doc "Keeps evidence for a day. A piece that is already there stays."
  @spec keep_evidence([Evidence.piece()]) :: :ok
  def keep_evidence(pieces) do
    _ = Repo.insert_all("evidence", pieces, on_conflict: :nothing)
    _ = Repo.delete_all(from(e in "evidence", where: e.arrived_at < ago(1, "day")))
    :ok
  end

  @doc "The time that all kept evidence is about, or `nil`."
  @spec evidence_span() :: {integer, integer} | nil
  def evidence_span do
    with {nil, nil} <- Repo.one(from(e in "evidence", select: {min(e.from_us), max(e.to_us)})), do: nil
  end

  @doc "Who wrote evidence about this span, and when each piece begins."
  @spec evidence_starts({integer, integer}) :: [{String.t(), integer}]
  def evidence_starts({from_us, to_us}) do
    Repo.all(from(e in "evidence", where: e.from_us <= ^to_us and e.to_us >= ^from_us, select: {e.device, e.from_us}))
  end

  @doc """
  The evidence that begins in these seconds, of so many homes at most for each of them. A hash chooses the homes, so they are
  always the same ones.
  """
  @spec evidence([integer], pos_integer) :: [binary]
  def evidence(seconds, homes) do
    ranked =
      from(e in "evidence",
        windows: [same: [partition_by: fragment("? / 1000000", e.from_us), order_by: fragment("md5(?)", e.device)]],
        where: fragment("? / 1000000 * 1000000", e.from_us) in ^seconds,
        select: %{payload: e.payload, rank: over(dense_rank(), :same)}
      )

    Repo.all(from(e in subquery(ranked), where: e.rank <= ^homes, select: e.payload))
  end

  @doc "The most homes that were ever heard in one second."
  @spec fleet() :: non_neg_integer
  def fleet, do: Repo.one(from(s in "seconds", where: s.scope == "grid", select: max(s.reporting))) || 0

  # The samples of a home may be a second apart, so its evidence may show the fall that much later than the live readings.
  @around_us 2_000_000

  @doc "What is known about the time of a fall."
  @spec facts(Evidence.fall()) :: Evidence.facts()
  def facts({%{opened_at_us: opened_us}, %{closed_at_us: closed_us}}) do
    known =
      from(e in "events",
        where: e.opened_at_us <= ^closed_us and (is_nil(e.closed_at_us) or e.closed_at_us >= ^(opened_us - @around_us))
      )

    # A second may be heard in part. So the opening counts as heard if its second was, and the ones before and after it.
    around = heard_between(opened_us - 1_000_000, opened_us + 1_000_000)
    # What was before the first second that is stored cannot be called missed.
    before = from(s in "seconds", where: s.scope == "grid" and s.at_us < ^opened_us)

    %{
      closed_until_us: closed_span() |> elem(1),
      event?: Repo.exists?(from(e in known, select: 1)),
      heard?: Repo.aggregate(around, :count) == 3 or not Repo.exists?(from(s in before, select: 1))
    }
  end

  @type message :: %{id: integer, key: String.t(), message: binary, traceparent: String.t() | nil}

  @doc "Messages that Kafka has not confirmed, oldest first."
  @spec unsent() :: [message]
  def unsent, do: Repo.all(from(o in "outbox", order_by: o.id, select: map(o, [:id, :key, :message, :traceparent])))

  @spec sent(message) :: :ok
  def sent(%{id: id}) do
    {_deleted, _} = Repo.delete_all(from(o in "outbox", where: o.id == ^id))
    :ok
  end

  @doc "Remembers messages that can never be used, for a day. Reading one again does not count it twice."
  @spec reject([%{topic: String.t(), partition: integer, offset: integer, reason: String.t()}]) :: :ok
  def reject(messages) do
    _ = Repo.insert_all("rejected", messages, on_conflict: :nothing)
    _ = Repo.delete_all(from(r in "rejected", where: r.rejected_at < ago(1, "day")))
    :ok
  end

  @spec events() :: [Detector.event()]
  def events do
    fields = [:event_id, :opened_at_us, :closed_at_us, :nadir_uhz, :nadir_at_us, :rocof_uhz_per_s]
    Repo.all(from(e in "events", order_by: [desc: e.opened_at_us], limit: 100, select: map(e, ^fields)))
  end

  @doc "The span of time whose history is complete, final and still there: from the first moment up to the second."
  @spec closed_span() :: {integer, integer}
  def closed_span do
    until_us = Repo.one(from(c in "checkpoint", select: c.closed_until_us)) || 0
    {max(until_us - @retention_us, 0), until_us}
  end

  @doc "One value per step, `{at_us, value}`. Steps in which nobody reported are missing."
  @spec history(String.t(), {atom, :min | :max | :median}, integer, integer, pos_integer) :: [{integer, integer}]
  def history(scope, {column, combine}, from_us, to_us, step_us) do
    seconds =
      from(s in "seconds",
        where: s.scope == ^scope and s.at_us >= ^from_us and s.at_us < ^to_us,
        select: %{step: fragment("? / ?::bigint", s.at_us, ^step_us), value: field(s, ^column)}
      )

    steps = from(s in subquery(seconds), group_by: s.step, order_by: s.step)

    query =
      case combine do
        :min ->
          from(s in steps, select: {s.step, min(s.value)})

        :max ->
          from(s in steps, select: {s.step, max(s.value)})

        :median ->
          from(s in steps, select: {s.step, fragment("percentile_disc(0.5) within group (order by ?)", s.value)})
      end

    for {step, value} <- Repo.all(query), do: {step * step_us, value}
  end
end
