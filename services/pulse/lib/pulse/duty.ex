defmodule Pulse.Duty do
  @moduledoc """
  Of several pulses one is on duty, and the others wait. Two at once would share the partitions between them, and each would
  store a history of half the homes.

  Whoever holds an advisory lock in PostgreSQL is on duty. The lock lives as long as this connection, so it cannot be left
  behind by a dead process. Losing the connection ends the duty.
  """

  @behaviour Postgrex.SimpleConnection

  require Logger

  @ask "select pg_try_advisory_lock(hashtext('pulse on duty'))"
  @again_ms 500

  def child_spec(_), do: %{id: __MODULE__, start: {__MODULE__, :start_link, []}}

  def start_link do
    options =
      Pulse.Repo.config()
      |> Keyword.take([:hostname, :port, :database, :username, :password])
      |> Keyword.merge(name: __MODULE__, sync_connect: false, auto_reconnect: true, reconnect_backoff: @again_ms)

    Postgrex.SimpleConnection.start_link(__MODULE__, nil, options)
  end

  # `:away` without a connection, `:waiting` for the lock, `:idle` with the lock but nothing running yet, or
  # `{:working, monitor}`.
  @impl true
  def init(nil), do: {:ok, :away}

  @impl true
  def handle_connect(:away), do: {:query, @ask, :waiting}

  @impl true
  def handle_result([%{rows: [["t"]]}], :waiting), do: {:noreply, work()}

  def handle_result(_not_ours, state) do
    ask_again()
    {:noreply, state}
  end

  @impl true
  def handle_info(:again, :waiting), do: {:query, @ask, :waiting}
  def handle_info(:again, :idle), do: {:noreply, work()}

  def handle_info({:DOWN, monitor, :process, _pid, reason}, {:working, monitor}) do
    Logger.error(%{msg: "the work stopped", reason: inspect(reason)})
    ask_again()
    {:noreply, :idle}
  end

  def handle_info(_outdated, state), do: {:noreply, state}

  @impl true
  def handle_disconnect(state) do
    Logger.warning(%{msg: "lost the database, off duty"})

    with {:working, monitor} <- state do
      Process.demonitor(monitor, [:flush])
      # It may have stopped by itself, for the same reason.
      _ = if pid = Process.whereis(Pulse.Work), do: DynamicSupervisor.terminate_child(Pulse.OnDuty, pid)
    end

    {:noreply, :away}
  end

  @impl true
  def notify(_channel, _payload, _state), do: :ok

  defp work do
    case DynamicSupervisor.start_child(Pulse.OnDuty, Pulse.Work) do
      {:ok, pid} ->
        Logger.info(%{msg: "on duty"})
        {:working, Process.monitor(pid)}

      {:error, reason} ->
        Logger.error(%{msg: "cannot start to work", reason: inspect(reason)})
        ask_again()
        :idle
    end
  end

  defp ask_again do
    _timer = Process.send_after(self(), :again, @again_ms)
    :ok
  end
end
