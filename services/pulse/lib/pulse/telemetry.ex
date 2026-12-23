defmodule Pulse.Telemetry do
  @moduledoc """
  Traces, metrics and logs over OTLP when `OTEL_EXPORTER_OTLP_ENDPOINT` says where, and nothing when it does not.
  """

  require OpenTelemetry.Tracer, as: Tracer
  require OpenTelemetryAPIExperimental.Counter, as: Counter
  require OpenTelemetryAPIExperimental.ObservableGauge, as: ObservableGauge

  @doc "Makes the instruments and, if somebody listens, sends the log there too."
  @spec start() :: :ok
  def start do
    _ = Counter.create(:"pulse.readings", %{description: "Readings by what became of them", unit: :"{reading}"})
    _ = gauge(:"pulse.grid.frequency", "frequency_uhz", :uHz)
    _ = gauge(:"pulse.homes.power", "homes_power_w", :W)
    _ = gauge(:"pulse.homes.reporting", "reporting", :"{home}")

    case Application.get_env(:pulse, :log_export) do
      nil -> :ok
      handler -> :ok = :logger.add_handler(:otlp, :otel_log_handler, handler)
    end
  end

  defp gauge(name, field, unit), do: ObservableGauge.create(name, &observe/1, field, %{unit: unit})

  @doc """
  Counts readings: all that could be used are `accepted`. Among them, some came too `late` for the detector and some were
  `lost` with their district. The others are `rejected`, and so is evidence that nobody can use.
  """
  @spec count(:accepted | :late | :lost | :rejected, non_neg_integer) :: :ok
  def count(_outcome, 0), do: :ok

  def count(outcome, readings) do
    _ = Counter.add(:"pulse.readings", readings, %{outcome: outcome})
    :ok
  end

  @doc """
  Records that something happened to an event. Returns the W3C `traceparent` to send along, if tracing is on.

  An event is the beginning of a story, so it begins a trace; the services that act on it link to it. Readings carry no
  trace: ten thousand spans a second would tell nobody anything.
  """
  @spec event(String.t(), String.t()) :: String.t() | nil
  def event(name, event_id) do
    Tracer.with_span name, %{kind: :producer, attributes: %{"ballast.event_id" => event_id}} do
      [] |> :otel_propagator_text_map.inject() |> Map.new() |> Map.get("traceparent")
    end
  end

  defp observe(field) do
    case Pulse.Live.newest() do
      nil -> []
      picture -> [{Map.fetch!(JSON.decode!(picture), field), %{}}]
    end
  end
end
