defmodule Ballast.Sim.V1.ClockAnchor do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.sim.v1.ClockAnchor",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :anchor_wall, 2, type: Google.Protobuf.Timestamp, json_name: "anchorWall"
  field :anchor_scenario_us, 3, type: :int64, json_name: "anchorScenarioUs"
  field :speed_milli, 4, type: :int64, json_name: "speedMilli"
  field :revision, 5, type: :int64
end
