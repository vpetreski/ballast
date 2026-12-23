defmodule Pulse.Kafka do
  @moduledoc """
  Broadway's Kafka client with one difference: the offset to start from comes from pulse's own checkpoint.

  The group's offsets in Kafka say what was *read*. The checkpoint says what was *stored*, in the same transaction as what
  followed from it, and after a crash only that is true. Kafka's copy still serves to watch the lag.
  """

  @behaviour BroadwayKafka.KafkaClient

  alias BroadwayKafka.BrodClient

  @impl true
  def init(opts), do: opts |> Keyword.delete(:client) |> BrodClient.init()

  @impl true
  def resolve_offset(topic, partition, _in_kafka, policy, config) do
    BrodClient.resolve_offset(topic, partition, Pulse.Grid.position(partition), policy, config)
  end

  @impl true
  defdelegate setup(stage_pid, client_id, callback_module, config), to: BrodClient
  @impl true
  defdelegate fetch(client_id, topic, partition, offset, opts, config), to: BrodClient
  @impl true
  defdelegate ack(group_coordinator, generation_id, topic, partition, offset, config), to: BrodClient
  @impl true
  defdelegate update_topics(group_coordinator, topics), to: BrodClient
  @impl true
  defdelegate connected?(client_id), to: BrodClient
  @impl true
  defdelegate disconnect(client_id), to: BrodClient

  @doc """
  How pulse joins a group: always under the same name. Only the pulse on duty reads, so whoever comes with this name is the
  successor, and Kafka gives it the place of the one before at once.

  Without a name each start is a new member. Kafka counts the dead ones until their session ends, and may hand half of the
  partitions to one that was killed while it joined. The grid would wait five seconds for them and go on with half of the homes.
  """
  @spec membership() :: keyword
  def membership do
    [
      group_instance_id: "pulse",
      session_timeout_seconds: 10,
      heartbeat_rate_seconds: 2,
      offset_commit_interval_seconds: 1
    ]
  end

  @doc "The brokers of `KAFKA_BROKERS`, as brod wants them."
  @spec brokers() :: [{String.t(), :inet.port_number()}]
  def brokers do
    for broker <- String.split(Application.fetch_env!(:pulse, :kafka_brokers), ",", trim: true) do
      [host, port] = String.split(broker, ":")
      {host, String.to_integer(port)}
    end
  end

  @doc "The partitions a topic has. Raises when the topic or Kafka is not there."
  @spec partitions(String.t()) :: [non_neg_integer]
  def partitions(topic) do
    {:ok, %{topics: [%{error_code: :no_error, partitions: partitions}]}} = :brod.get_metadata(brokers(), [topic])
    for partition <- partitions, do: partition.partition_index
  end
end
