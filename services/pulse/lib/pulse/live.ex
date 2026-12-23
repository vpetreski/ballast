defmodule Pulse.Live do
  @moduledoc """
  The newest picture of the grid, in one place that everybody reads and nobody subscribes to.

  Whoever wants to follow looks here again when ready for more. So there is no queue between the grid and a slow browser that
  could grow: what the browser missed is gone, and what it gets next is the newest.

  The picture belongs to the grid process and goes with it. Whoever looks while no grid is at work finds nothing, not
  something old.
  """

  @table __MODULE__

  @doc "Makes the table. It lives as long as the calling process."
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

  @doc "The newest picture as JSON, or `nil` when there is none: before the first, and off duty."
  @spec newest() :: String.t() | nil
  def newest do
    :ets.lookup_element(@table, :newest, 2, nil)
  rescue
    ArgumentError -> nil
  end
end
