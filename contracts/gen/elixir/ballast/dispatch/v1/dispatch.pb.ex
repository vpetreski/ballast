defmodule Ballast.Dispatch.V1.CommandKind do
  @moduledoc false

  use Protobuf,
    enum: true,
    full_name: "ballast.dispatch.v1.CommandKind",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :COMMAND_KIND_UNSPECIFIED, 0
  field :COMMAND_KIND_ARM, 1
  field :COMMAND_KIND_RELEASE, 2
end

defmodule Ballast.Dispatch.V1.DeliveryVerdict do
  @moduledoc false

  use Protobuf,
    enum: true,
    full_name: "ballast.dispatch.v1.DeliveryVerdict",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :DELIVERY_VERDICT_UNSPECIFIED, 0
  field :DELIVERY_VERDICT_DELIVERED, 1
  field :DELIVERY_VERDICT_SHORT, 2
  field :DELIVERY_VERDICT_ABSENT, 3
  field :DELIVERY_VERDICT_DISPUTED, 4
end

defmodule Ballast.Dispatch.V1.DroopCurve do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.dispatch.v1.DroopCurve",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :nominal_uhz, 1, type: :int64, json_name: "nominalUhz"
  field :deadband_uhz, 2, type: :int64, json_name: "deadbandUhz"
  field :full_at_uhz, 3, type: :int64, json_name: "fullAtUhz"
  field :power_limit_w, 4, type: :int32, json_name: "powerLimitW"
end

defmodule Ballast.Dispatch.V1.Command do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.dispatch.v1.Command",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :device_id, 2, type: :string, json_name: "deviceId"
  field :award_id, 3, type: :string, json_name: "awardId"
  field :kind, 4, type: Ballast.Dispatch.V1.CommandKind, enum: true
  field :epoch, 5, type: :int64
  field :version, 6, type: :int64
  field :valid_from_us, 7, type: :int64, json_name: "validFromUs"
  field :until_us, 8, type: :int64, json_name: "untilUs"
  field :curve, 9, type: Ballast.Dispatch.V1.DroopCurve
end

defmodule Ballast.Dispatch.V1.DeliveryVerified do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.dispatch.v1.DeliveryVerified",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :event_id, 2, type: :string, json_name: "eventId"
  field :award_id, 3, type: :string, json_name: "awardId"
  field :device_id, 4, type: :string, json_name: "deviceId"
  field :district_id, 5, type: :string, json_name: "districtId"
  field :from_us, 6, type: :int64, json_name: "fromUs"
  field :to_us, 7, type: :int64, json_name: "toUs"
  field :owed_j, 8, type: :int64, json_name: "owedJ"
  field :evidence_j, 9, type: :int64, json_name: "evidenceJ"
  field :metered_j, 10, type: :int64, json_name: "meteredJ"
  field :accepted_j, 11, type: :int64, json_name: "acceptedJ"
  field :verdict, 12, type: Ballast.Dispatch.V1.DeliveryVerdict, enum: true
end

defmodule Ballast.Dispatch.V1.DeliveryManifest do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.dispatch.v1.DeliveryManifest",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :event_id, 2, type: :string, json_name: "eventId"
  field :award_id, 3, type: :string, json_name: "awardId"
  field :deliveries, 4, type: :int32
  field :accepted_j, 5, type: :int64, json_name: "acceptedJ"
  field :deliveries_sha256, 6, type: :string, json_name: "deliveriesSha256"
  field :armed_w, 7, type: :int64, json_name: "armedW"
end
