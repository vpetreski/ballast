defmodule Pulse.MixProject do
  use Mix.Project

  def project do
    [
      app: :pulse,
      version: "1.0.0",
      elixir: "~> 1.20",
      start_permanent: Mix.env() == :prod,
      elixirc_paths: elixirc_paths(Mix.env()) ++ contracts(),
      elixirc_options: [warnings_as_errors: true],
      deps: deps(),
      aliases: aliases(),
      dialyzer: [flags: [:unmatched_returns, :extra_return, :missing_return], plt_add_apps: [:mix, :ex_unit]],
      releases: [pulse: [include_executables_for: [:unix], strip_beams: true]]
    ]
  end

  def application, do: [mod: {Pulse.Application, []}, extra_applications: [:logger, :crypto, :inets, :ssl]]

  def cli, do: [preferred_envs: [check: :test]]

  defp elixirc_paths(:test), do: ["lib", "test/support"]
  defp elixirc_paths(_env), do: ["lib"]

  # Generated code, compiled in place. Only the messages this service speaks.
  defp contracts do
    for package <- ~w(common device grid),
        do: Path.expand("../../contracts/gen/elixir/ballast/#{package}", __DIR__)
  end

  defp aliases do
    [
      # The tests start what they need themselves; none of them wants a whole pulse in its own process.
      test: "test --no-start",
      check: ["format --check-formatted", "credo --strict", "dialyzer", "test --include integration"]
    ]
  end

  defp deps do
    [
      {:broadway, "1.3.1"},
      {:broadway_kafka, "0.7.2"},
      {:brod, "4.7.2"},
      {:protobuf, "0.17.1"},
      {:toml, "0.7.0"},
      {:ecto_sql, "3.15.0"},
      {:postgrex, "0.23.1"},
      {:bandit, "1.16.0"},
      # The exporter comes first so that it is up when the SDK looks for it.
      {:opentelemetry_exporter, "1.11.0"},
      {:opentelemetry_api, "1.5.1"},
      {:opentelemetry, "1.7.0"},
      # Metrics and logs. "Experimental" is the Erlang project's own word for them.
      {:opentelemetry_api_experimental, "0.6.0"},
      {:opentelemetry_experimental, "0.6.0"},
      {:stream_data, "1.4.0", only: [:dev, :test]},
      {:credo, "1.7.19", only: [:dev, :test], runtime: false},
      {:dialyxir, "1.4.9", only: [:dev, :test], runtime: false}
    ]
  end
end
