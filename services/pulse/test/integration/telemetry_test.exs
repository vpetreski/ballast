defmodule Pulse.TelemetryTest do
  @moduledoc "Whether traces, metrics and logs really leave: somebody listens where OTLP is sent."

  use ExUnit.Case

  @moduletag :integration

  defmodule Collector do
    @moduledoc false
    use Plug.Router
    plug :match
    plug :dispatch

    post "/v1/:signal" do
      {:ok, body, conn} = read_body(conn)
      send(:telemetry_test, {signal, body})
      send_resp(conn, 200, "")
    end
  end

  test "all three signals arrive at the endpoint" do
    Process.register(self(), :telemetry_test)
    start_supervised!({Bandit, plug: Collector, port: 17_443, startup_log: false})
    paths = Enum.flat_map(:code.get_path(), &[~c"-pa", &1])
    env = [{~c"OTEL_EXPORTER_OTLP_ENDPOINT", ~c"http://localhost:17443"}]
    {:ok, peer, _} = :peer.start_link(%{connection: :standard_io, args: paths, env: env, wait_boot: 60_000})
    call = fn module, function, args -> :peer.call(peer, module, function, args, 30_000) end

    # The configuration a release would read at start.
    for {app, settings} <- Config.Reader.read!("config/runtime.exs", env: :prod), {key, value} <- settings do
      value = if app == :opentelemetry and key == :traces_exporter, do: :otlp, else: value
      call.(Application, :put_env, [app, key, value, [persistent: true]])
    end

    readers = [
      %{module: :otel_metric_reader, config: %{export_interval_ms: 500, exporter: {:otel_exporter_metrics_otlp, %{}}}}
    ]

    call.(Application, :put_all_env, [
      [
        opentelemetry: [traces_exporter: :otlp],
        opentelemetry_experimental: [readers: readers],
        pulse: [log_export: %{level: :info, exporter: {:otel_exporter_logs_otlp, %{}}}]
      ],
      [persistent: true]
    ])

    apps = [:logger, :inets, :ssl, :opentelemetry_exporter, :opentelemetry, :opentelemetry_experimental]
    for app <- apps, do: assert({:ok, _} = call.(Application, :ensure_all_started, [app]))
    # The table belongs to the process that makes it, so make it in one that stays.
    {:ok, _} = call.(Agent, :start, [Pulse.Live, :init, []])
    :ok = call.(Pulse.Telemetry, :start, [])
    :ok = call.(Pulse.Telemetry, :count, [:accepted, 7])
    call.(:logger, :warning, [%{msg: "a district did not answer"}])

    assert <<"00-", _::binary-size(32), "-", _::binary-size(16), "-01">> =
             call.(Pulse.Telemetry, :event, ["grid event opened", "35a25e0302513740"])

    assert_receive {"traces", traces}, 20_000
    assert traces =~ "35a25e0302513740"
    assert_receive {"metrics", metrics}, 20_000
    assert metrics =~ "pulse.readings"
    assert_receive {"logs", logs}, 20_000
    assert logs =~ "a district did not answer"
  end
end
