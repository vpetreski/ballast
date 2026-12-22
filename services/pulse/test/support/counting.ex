defmodule Pulse.Counting do
  @moduledoc "The smallest group subscriber: tells somebody how many messages came."

  @behaviour :brod_group_subscriber

  @impl true
  def init(_group, listener), do: {:ok, listener}

  @impl true
  def handle_message(_topic, _partition, {:kafka_message_set, _, _, _, messages}, listener) do
    send(listener, {:read, length(messages)})
    {:ok, :ack, listener}
  end
end
