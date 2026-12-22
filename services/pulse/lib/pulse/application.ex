defmodule Pulse.Application do
  @moduledoc false

  use Application

  @impl Application
  def start(_type, _args) do
    :ok = Pulse.Live.init()
    :ok = Pulse.Telemetry.start()
    Enum.each([:brod, :kafka_protocol], &Logger.put_application_level(&1, :warning))

    children = [
      Pulse.Repo,
      {Registry, keys: :unique, name: Pulse.Districts},
      {DynamicSupervisor, name: Pulse.OnDuty},
      Pulse.Duty,
      Pulse.Http
    ]

    Supervisor.start_link(children, strategy: :one_for_one, name: Pulse.Supervisor)
  end
end
