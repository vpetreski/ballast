defmodule Pulse.Instance do
  @moduledoc "A whole pulse in an operating system process of its own, so that a test can really kill it."

  alias Pulse.Broker

  @enforce_keys [:peer, :os_pid]
  defstruct @enforce_keys

  # A busy machine may need a minute for what usually takes two seconds.
  @patience_ms 120_000

  @doc """
  Starts a pulse that reads and writes the given topics. Without evidence it gets an empty topic for it. It ends with the
  test, even if it never got ready.
  """
  def start(readings_topic, events_topic, http_port, evidence_topic \\ Broker.topic("evidence", 1)) do
    paths = Enum.flat_map(:code.get_path(), &[~c"-pa", &1])
    {:ok, peer, _node} = :peer.start(%{connection: :standard_io, args: paths, wait_boot: @patience_ms})
    instance = %__MODULE__{peer: peer, os_pid: call(peer, System, :pid, [])}
    ExUnit.Callbacks.on_exit(fn -> stop(instance) end)

    for app <- [:pulse, :opentelemetry], {key, value} <- Application.get_all_env(app) do
      call(peer, Application, :put_env, [app, key, value, [persistent: true]])
    end

    changes = [
      readings_topic: readings_topic,
      events_topic: events_topic,
      evidence_topic: evidence_topic,
      group: readings_topic,
      http_port: http_port
    ]

    call(peer, Application, :put_all_env, [[pulse: changes], [persistent: true]])
    {:ok, _} = call(peer, Application, :ensure_all_started, [:logger])
    call(peer, Logger, :configure, [[level: :error]])
    {:ok, _} = call(peer, Application, :ensure_all_started, [:pulse])
    instance
  end

  def call(%__MODULE__{peer: peer}, module, function, args), do: call(peer, module, function, args)
  def call(peer, module, function, args), do: :peer.call(peer, module, function, args, @patience_ms)

  def on_duty?(instance), do: call(instance, Process, :whereis, [Pulse.Pipeline]) != nil

  @doc "SIGKILL: no goodbye to Kafka, to PostgreSQL or to anybody."
  def kill(%__MODULE__{os_pid: os_pid, peer: peer}) do
    ref = Process.monitor(peer)
    {_, 0} = System.cmd("sh", ["-c", "kill -9 #{os_pid}"])

    receive do
      {:DOWN, ^ref, _, _, _} -> :ok
    after
      10_000 -> raise "the peer survived"
    end
  end

  def stop(%__MODULE__{peer: peer} = instance) do
    if Process.alive?(peer), do: kill(instance)
  end
end
