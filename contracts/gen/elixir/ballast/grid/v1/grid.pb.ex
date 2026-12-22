defmodule Ballast.Grid.V1.GridEventKind do
  @moduledoc false

  use Protobuf,
    enum: true,
    full_name: "ballast.grid.v1.GridEventKind",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :GRID_EVENT_KIND_UNSPECIFIED, 0
  field :GRID_EVENT_KIND_UNDERFREQUENCY, 1
end

defmodule Ballast.Grid.V1.GridEventPhase do
  @moduledoc false

  use Protobuf,
    enum: true,
    full_name: "ballast.grid.v1.GridEventPhase",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :GRID_EVENT_PHASE_UNSPECIFIED, 0
  field :GRID_EVENT_PHASE_OPENED, 1
  field :GRID_EVENT_PHASE_CLOSED, 2
end

defmodule Ballast.Grid.V1.GridEvent do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.grid.v1.GridEvent",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :event_id, 2, type: :string, json_name: "eventId"
  field :kind, 3, type: Ballast.Grid.V1.GridEventKind, enum: true
  field :phase, 4, type: Ballast.Grid.V1.GridEventPhase, enum: true
  field :opened_at_us, 5, type: :int64, json_name: "openedAtUs"
  field :closed_at_us, 6, type: :int64, json_name: "closedAtUs"
  field :nadir_uhz, 7, type: :int64, json_name: "nadirUhz"
  field :nadir_at_us, 8, type: :int64, json_name: "nadirAtUs"
  field :rocof_uhz_per_s, 9, type: :int64, json_name: "rocofUhzPerS"
end
