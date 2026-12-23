import Config

config :pulse,
  ecto_repos: [Pulse.Repo],
  readings_topic: "telemetry.readings.v1",
  evidence_topic: "device.evidence.v1",
  events_topic: "grid.events.v1",
  keys_file: "/keys/public/keys.csv",
  group: "pulse",
  # A killed pulse is replaced after ten seconds. Kafka's own default would be thirty and more.
  group_session_s: 10,
  http_port: 7440

config :logger, :default_handler, formatter: {Pulse.JsonLog, %{}}
config :logger, level: :info, handle_sasl_reports: false
