defmodule Pulse.MemoryStore do
  @moduledoc "The two functions of `Pulse.Store` that the grid uses, for tests that crash a grid hundreds of times."

  use Agent

  def start_link(_) do
    Agent.start_link(fn -> %{checkpoint: nil, rows: %{}, events: []} end, name: __MODULE__)
  end

  def checkpoint do
    Agent.get(__MODULE__, & &1.checkpoint) ||
      %{offsets: %{}, detector: %Pulse.Detector{}, looked_until_us: 0, closed_until_us: 0}
  end

  def save(step) do
    Agent.update(__MODULE__, fn state ->
      rows = Map.new(step.rows, &{{&1.scope, &1.at_us}, &1})

      %{
        checkpoint: Map.take(step, [:offsets, :detector, :looked_until_us, :closed_until_us]),
        rows: Map.merge(state.rows, rows, fn _key, stored, _new -> stored end),
        events: state.events ++ step.changes
      }
    end)
  end

  @doc "Everything stored: the rows of the history by scope and second, and the events as they were announced."
  def told, do: Agent.get(__MODULE__, &Map.take(&1, [:rows, :events]))
end
