defmodule Pulse.Outbox do
  @moduledoc """
  Sends what the grid stored and deletes it when Kafka has confirmed it. A crash in between sends the same bytes again, with
  the same message id.
  """

  use GenServer

  alias Pulse.{Kafka, Store}

  require Logger

  @retry_ms 1_000
  # A brod client registers itself under its id, so this must not be the name of a process of ours.
  @client :pulse_outbox_client

  def start_link(_), do: GenServer.start_link(__MODULE__, nil, name: __MODULE__)

  @doc "There is something new to send. Without this it would go out a second later."
  @spec wake() :: :ok
  def wake, do: GenServer.cast(__MODULE__, :send)

  @impl GenServer
  def init(nil) do
    {:ok, _timer} = :timer.send_interval(@retry_ms, :send)
    {:ok, Application.fetch_env!(:pulse, :events_topic), {:continue, :connect}}
  end

  @impl GenServer
  def handle_continue(:connect, topic) do
    :ok = :brod.start_client(Kafka.brokers(), @client)
    send_all(topic)
  end

  @impl GenServer
  def handle_cast(:send, topic), do: send_all(topic)

  @impl GenServer
  def handle_info(:send, topic), do: send_all(topic)

  defp send_all(topic) do
    _all_sent = Enum.all?(Store.unsent(), &(send_one(topic, &1) == :ok))
    {:noreply, topic}
  end

  defp send_one(topic, message) do
    headers = if message.traceparent, do: [{"traceparent", message.traceparent}], else: []
    value = %{value: message.message, headers: headers}

    # brod sends one request at a time per partition and waits for all replicas, so the order holds.
    with :ok <- :brod.start_producer(@client, topic, []),
         :ok <- :brod.produce_sync(@client, topic, :hash, message.key, value) do
      Store.sent(message)
    else
      {:error, reason} ->
        Logger.warning(%{msg: "event not sent yet", id: message.id, reason: inspect(reason)})
        :error
    end
  end
end
