defmodule Pulse.Http do
  @moduledoc "The HTTP interface: README.md, section HTTP."

  use Plug.Router, copy_opts_to_assign: :districts
  use Plug.ErrorHandler

  alias Pulse.{Live, Question, Scenario, Store}

  # Up to ten pictures a second.
  @picture_ms 100
  # A quiet stream says something now and then, or nobody would notice that the browser is gone.
  @quiet_ms 15_000

  plug :allow_control_room
  plug :match
  plug :fetch_query_params
  plug :dispatch

  def child_spec(_) do
    Bandit.child_spec(
      plug: {__MODULE__, Scenario.load(Application.fetch_env!(:pulse, :scenario_file)).districts},
      port: Application.fetch_env!(:pulse, :http_port),
      startup_log: false,
      thousand_island_options: [
        num_acceptors: 4,
        # Streams do not end by themselves on duty, so there is nothing to wait for.
        shutdown_timeout: 1_000,
        # Little room between pulse and a slow browser: what waits in a socket is already old.
        transport_options: [sndbuf: 4_096, send_timeout: 10_000]
      ]
    )
  end

  get "/healthz" do
    if Process.whereis(Pulse.Pipeline),
      do: json(conn, 200, %{status: "ok", service: "pulse"}),
      else: json(conn, 503, %{status: "waiting", service: "pulse"})
  end

  get "/v1/grid" do
    case Live.newest() do
      nil -> json(conn, 503, %{error: "no picture at the moment"})
      picture -> conn |> put_resp_content_type("application/json") |> send_resp(200, picture)
    end
  end

  get "/v1/grid/stream" do
    conn
    |> put_resp_content_type("text/event-stream")
    |> put_resp_header("cache-control", "no-store")
    |> send_chunked(200)
    |> stream(nil, 0)
  end

  get "/v1/events" do
    json(conn, 200, Enum.map(Store.events(), &Map.put(&1, :phase, if(&1.closed_at_us, do: "CLOSED", else: "OPENED"))))
  end

  get "/v1/telemetry/query" do
    with {:ok, question} <- Question.parse(conn.query_params, conn.assigns.districts),
         {:ok, answer} <- Question.answer(question) do
      json(conn, 200, answer)
    else
      {:error, reason} -> json(conn, 400, %{error: reason})
      {:not_yet, until_us} -> json(conn, 409, %{error: "this time is not over yet", closed_until_us: until_us})
      {:gone, from_us} -> json(conn, 410, %{error: "this time is no longer stored", stored_from_us: from_us})
    end
  end

  match _ do
    json(conn, 404, %{error: "not found"})
  end

  # Usually the database is away, or not set up yet. The reason is in the log.
  @impl Plug.ErrorHandler
  def handle_errors(conn, _error), do: json(conn, 503, %{error: "cannot answer at the moment"})

  # Looks for the newest picture when there is time for one. Sending blocks while the browser is slow; nobody waits for
  # it, nothing queues up behind it, and afterwards it looks again.
  defp stream(conn, shown, quiet_ms) do
    newest = Live.newest()

    cond do
      # Off duty. The end tells the browser that what it shows is old. It asks again, and waits for the next picture.
      shown != nil and newest == nil -> conn
      newest != shown -> send_on(conn, "data: #{newest}\n\n", newest)
      quiet_ms >= @quiet_ms -> send_on(conn, ": still here\n\n", newest)
      true -> pause(conn, newest, quiet_ms + @picture_ms)
    end
  end

  defp send_on(conn, text, shown) do
    case chunk(conn, text) do
      {:ok, conn} -> pause(conn, shown, 0)
      {:error, _gone} -> conn
    end
  end

  defp pause(conn, shown, quiet_ms) do
    Process.sleep(@picture_ms)
    stream(conn, shown, quiet_ms)
  end

  defp allow_control_room(conn, _options) do
    origin = conn |> get_req_header("origin") |> List.first()
    conn = put_resp_header(conn, "vary", "origin")

    if origin in Application.fetch_env!(:pulse, :control_room_origins),
      do: put_resp_header(conn, "access-control-allow-origin", origin),
      else: conn
  end

  defp json(conn, status, body) do
    conn |> put_resp_content_type("application/json") |> send_resp(status, JSON.encode!(body))
  end
end
