defmodule Pulse.Live do
  @moduledoc """
  The newest picture of the grid, in one place that everybody reads and nobody subscribes to.

  Whoever wants to follow looks here again when ready for more. So there is no queue between the grid and a slow browser that
  could grow: what the browser missed is gone, and what it gets next is the newest.
  """

  @table __MODULE__

  @doc "Makes the table. It belongs to the calling process, which should outlive everything else."
  @spec init() :: :ok
  def init do
    @table = :ets.new(@table, [:named_table, :public, read_concurrency: true])
    :ok
  end

  @spec put(map) :: :ok
  def put(picture) do
    true = :ets.insert(@table, {:newest, JSON.encode!(picture)})
    :ok
  end

  @doc "The newest picture as JSON, or `nil` before the first."
  @spec newest() :: String.t() | nil
  def newest, do: :ets.lookup_element(@table, :newest, 2, nil)
end
