defmodule Pulse.Work do
  @moduledoc """
  What runs on duty, in the order of dependence. If a child fails, those after it start again too:

    * without the grid nothing else makes sense: everything starts again from the last checkpoint;
    * a district fails alone, inside its own supervisor;
    * the pipeline, the outbox and what reads the evidence can start again without the grid noticing.
  """

  use Supervisor, restart: :temporary

  alias Pulse.{District, EvidencePipeline, Grid, Hindsight, Kafka, Keys, Outbox, Pipeline, Scenario, Store}

  def start_link(_), do: Supervisor.start_link(__MODULE__, nil, name: __MODULE__)

  @impl Supervisor
  def init(nil) do
    scenario = Scenario.load(Application.fetch_env!(:pulse, :scenario_file))
    :ok = Keys.load(Application.fetch_env!(:pulse, :keys_file))
    partitions = Kafka.partitions(Application.fetch_env!(:pulse, :readings_topic))

    children = [
      %{id: :migrate, start: {Store, :migrate, []}},
      {Grid, scenario: scenario, partitions: partitions, store: Store},
      %{id: :districts, type: :supervisor, start: {__MODULE__, :start_districts, [scenario.districts]}},
      {Pipeline, scenario.districts},
      Outbox,
      {Hindsight, scenario},
      EvidencePipeline
    ]

    Supervisor.init(children, strategy: :rest_for_one)
  end

  @doc false
  def start_districts(districts) do
    children = Enum.map(districts, &{District, &1})
    # Enough for every district to fail once in the same moment.
    Supervisor.start_link(children, strategy: :one_for_one, max_restarts: length(districts), max_seconds: 5)
  end
end
