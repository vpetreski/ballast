defmodule Pulse.HttpTest do
  use ExUnit.Case
  import Plug.Test
  import Plug.Conn

  alias Pulse.{Http, Island, Live}

  setup do
    Application.put_env(:pulse, :control_room_origins, ["http://localhost:7400"])
    Live.init()
  end

  defp get(path, headers \\ []) do
    conn(:get, path)
    |> then(&Enum.reduce(headers, &1, fn {k, v}, c -> put_req_header(c, k, v) end))
    |> Http.call(Island.scenario().districts)
  end

  test "says so when there is nothing to show yet" do
    assert get("/healthz").status == 503
    assert get("/v1/grid").status == 503
    Live.put(%{at_us: 1})
    assert %{status: 200, resp_body: ~s({"at_us":1})} = get("/v1/grid")
  end

  test "when the grid is gone, so is its picture, and whoever follows it learns that" do
    Application.put_env(:pulse, :http_port, 17_440)
    start_supervised!(Http)
    grid = start_supervised!({Agent, fn -> :ets.delete(Live) && Live.init() && Live.put(%{n: 1}) end})
    assert get("/v1/grid").status == 200
    {:ok, socket} = :gen_tcp.connect(~c"localhost", 17_440, [:binary, active: false])
    :ok = :gen_tcp.send(socket, "GET /v1/grid/stream HTTP/1.1\r\nhost: pulse\r\nconnection: close\r\n\r\n")
    assert read_until(socket, "", 1) == [1]

    Process.exit(grid, :kill)
    assert {:ok, "0\r\n\r\n"} = :gen_tcp.recv(socket, 0, 5_000)
    assert get("/v1/grid").status == 503
  end

  test "lets the control room in, and no other page" do
    allowed = &get_resp_header(get("/v1/grid", [{"origin", &1}]), "access-control-allow-origin")
    assert allowed.("http://localhost:7400") == ["http://localhost:7400"]
    assert allowed.("http://evil.example") == []
  end

  test "explains a bad question" do
    assert %{status: 400, resp_body: body} = get("/v1/telemetry/query?scope=grid")
    assert body =~ "exactly these parameters"

    # The scenario has twenty districts.
    missing = "/v1/telemetry/query?scope=district-20&metric=reporting&from_us=0&to_us=1000000&step=1"
    assert %{status: 400, resp_body: body} = get(missing)
    assert body =~ "scope is grid, or district-00 to district-19"
  end

  test "answers even when the database does not" do
    # There is no Repo in this test, which is as far away as a database can be.
    conn = conn(:get, "/v1/events")
    assert_raise Plug.Conn.WrapperError, fn -> Http.call(conn, Island.scenario().districts) end
    assert {503, _headers, ~s({"error":"cannot answer at the moment"})} = sent_resp(conn)
  end

  test "a browser that stops reading gets the newest picture when it reads on, and nothing piles up for it" do
    Application.put_env(:pulse, :http_port, 17_440)
    server = start_supervised!(Http)
    padding = String.duplicate("x", 50_000)
    show = fn n -> Live.put(%{n: n, padding: padding}) end

    show.(0)
    {:ok, socket} = :gen_tcp.connect(~c"localhost", 17_440, [:binary, active: false, recbuf: 4_096])
    :ok = :gen_tcp.send(socket, "GET /v1/grid/stream HTTP/1.1\r\nhost: pulse\r\n\r\n")

    # Three hundred pictures while the browser does not read a byte.
    for n <- 1..300 do
      show.(n)
      Process.sleep(5)
    end

    assert {:ok, [connection]} = ThousandIsland.connection_pids(server)
    # The one message is Plug's note to itself that the response has begun.
    assert Process.info(connection, :messages) == {:messages, [{:plug_conn, :sent}]}
    assert {:memory, memory} = Process.info(connection, :memory)
    assert memory < 1_000_000

    seen = read_until(socket, "", 300)
    assert List.last(seen) == 300
    assert seen == Enum.sort(seen)
    # What was already in the sockets arrives first: a few old pictures, not three hundred.
    assert length(seen) < 60
  end

  defp read_until(socket, text, last) do
    {:ok, more} = :gen_tcp.recv(socket, 0, 5_000)
    text = text <> more
    seen = for [_, n] <- Regex.scan(~r/"n":(\d+)/, text), do: String.to_integer(n)
    if last in seen, do: seen, else: read_until(socket, text, last)
  end
end
