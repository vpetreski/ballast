defmodule Pulse.EvidencePipeline do
  @moduledoc """
  Reads `device.evidence.v1` for `Pulse.Hindsight`. Here Kafka remembers how far we are: a message counts as read when what
  matters of it is in the database, and storing it again changes nothing.
  """

  use Broadway

  alias Broadway.Message
  alias Pulse.{Evidence, Hindsight, Kafka, Pipeline}

  require Logger

  def start_link(_) do
    Broadway.start_link(__MODULE__,
      name: __MODULE__,
      shutdown: 5_000,
      producer: [
        module: {
          BroadwayKafka.Producer,
          # A group of its own, because the members of a group should all read the same topics.
          hosts: Kafka.brokers(),
          group_id: Application.fetch_env!(:pulse, :group) <> "-evidence",
          topics: [Application.fetch_env!(:pulse, :evidence_topic)],
          offset_reset_policy: :earliest,
          receive_interval: 500,
          fetch_config: [max_wait_time: 10],
          group_config: [
            session_timeout_seconds: Application.fetch_env!(:pulse, :group_session_s),
            heartbeat_rate_seconds: 2,
            offset_commit_interval_seconds: 1
          ]
        },
        concurrency: 1
      ],
      processors: [default: [concurrency: 2, max_demand: 100]],
      batchers: [default: [batch_size: 500, batch_timeout: 200]]
    )
  end

  @impl Broadway
  def handle_message(_processor, message, _context) do
    case Evidence.parse(message.data) do
      {:ok, piece} -> Message.put_data(message, piece)
      {:error, reason} -> Message.failed(message, reason)
    end
  end

  @impl Broadway
  def handle_batch(_batcher, messages, _info, _context) do
    messages |> Enum.map(& &1.data) |> keep()
    messages
  end

  # Broadway would take a batch that failed for read. This path loses nothing, so it tries again until it is stored.
  defp keep(pieces) do
    Hindsight.keep(pieces)
  catch
    :exit, reason ->
      Logger.warning(%{msg: "evidence not stored yet", reason: inspect(reason)})
      Process.sleep(1_000)
      keep(pieces)
  end

  @impl Broadway
  defdelegate handle_failed(messages, context), to: Pipeline
end
