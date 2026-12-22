defmodule Pulse.Pipeline do
  @moduledoc """
  Reads `telemetry.readings.v1` and hands the readings to their districts, then tells the grid.

  Both calls wait for the answer. That keeps the order (the grid never closes a moment whose readings are still on their
  way to a district) and it is the backpressure: when the grid is busy, Broadway stops asking Kafka for more.
  """

  use Broadway

  alias Broadway.Message
  alias Pulse.{District, Grid, Kafka, Reading, Store, Telemetry}

  require Logger

  def start_link(districts) do
    Broadway.start_link(__MODULE__,
      name: __MODULE__,
      context: districts,
      shutdown: 5_000,
      producer: [
        module: {
          BroadwayKafka.Producer,
          # The producer asks one partition after the other. An empty one may hold up the others only this long.
          client: Kafka,
          hosts: Kafka.brokers(),
          group_id: Application.fetch_env!(:pulse, :group),
          topics: [Application.fetch_env!(:pulse, :readings_topic)],
          offset_reset_policy: :earliest,
          receive_interval: 10,
          fetch_config: [max_wait_time: 10],
          offset_commit_on_ack: false,
          group_config: [
            session_timeout_seconds: Application.fetch_env!(:pulse, :group_session_s),
            heartbeat_rate_seconds: 2,
            offset_commit_interval_seconds: 1
          ]
        },
        concurrency: 1
      ],
      processors: [default: [concurrency: 3, max_demand: 1_000]],
      batchers: [default: [concurrency: 3, batch_size: 1_000, batch_timeout: 20]]
    )
  end

  @impl Broadway
  def handle_message(_processor, message, districts) do
    case Reading.parse(message.data, districts) do
      {:ok, reading} -> Message.put_data(message, reading)
      {:error, reason} -> Message.failed(message, reason)
    end
  end

  # A batch holds messages of one partition only: the producer sees to that.
  @impl Broadway
  def handle_batch(_batcher, messages, _info, _districts) do
    messages |> Enum.map(& &1.data) |> Enum.group_by(& &1.district) |> Enum.each(&hand_over/1)
    Telemetry.count(:accepted, length(messages))
    :ok = Grid.heard(hd(messages).metadata.partition, Enum.map(messages, &{&1.metadata.offset, &1.data}))
    messages
  end

  # The live path may lose readings. It may not stop because one district did.
  defp hand_over({district, readings}) do
    District.hear(district, readings)
  catch
    :exit, reason ->
      Telemetry.count(:lost, length(readings))
      Logger.warning(%{msg: "readings lost", district: district, readings: length(readings), reason: inspect(reason)})
  end

  @impl Broadway
  def handle_failed(messages, _districts) do
    rejected =
      for %Message{status: {:failed, reason}, metadata: from} when is_binary(reason) <- messages do
        %{topic: from.topic, partition: from.partition, offset: from.offset, reason: reason}
      end

    if rejected != [] do
      Logger.warning(%{msg: "readings rejected", count: length(rejected), reason: hd(rejected).reason})
      Telemetry.count(:rejected, length(rejected))
      Store.reject(rejected)
    end

    messages
  end
end
