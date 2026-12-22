import Config

config :pulse,
  kafka_brokers: System.get_env("KAFKA_BROKERS", "kafka:9092"),
  scenario_file: System.get_env("SCENARIO_FILE", "/scenario/island.toml"),
  control_room_origins:
    "CONTROL_ROOM_ORIGINS"
    |> System.get_env("http://localhost:7400,http://127.0.0.1:7400")
    |> String.split(",", trim: true)

config :pulse, Pulse.Repo,
  hostname: System.get_env("PULSE_DB_HOST", "postgres"),
  # Tests empty their database before they begin, so they get one that nobody else uses.
  database: if(config_env() == :test, do: "pulse_test", else: "pulse"),
  username: "pulse",
  password: System.get_env("PULSE_DB_PASSWORD"),
  pool_size: 4,
  log: false

config :opentelemetry, resource: %{service: %{name: "pulse"}}

# The exporter reads the variable by itself. Without it nothing is exported.
if System.get_env("OTEL_EXPORTER_OTLP_ENDPOINT", "") == "" do
  config :opentelemetry, traces_exporter: :none
else
  config :pulse, log_export: %{level: :info, exporter: {:otel_exporter_logs_otlp, %{}}}

  config :opentelemetry_experimental,
    readers: [
      %{
        module: :otel_metric_reader,
        config: %{export_interval_ms: 10_000, exporter: {:otel_exporter_metrics_otlp, %{}}}
      }
    ]
end
