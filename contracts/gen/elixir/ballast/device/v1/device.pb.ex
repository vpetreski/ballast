defmodule Ballast.Device.V1.DeviceHealth do
  @moduledoc false

  use Protobuf,
    enum: true,
    full_name: "ballast.device.v1.DeviceHealth",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :DEVICE_HEALTH_UNSPECIFIED, 0
  field :DEVICE_HEALTH_OK, 1
  field :DEVICE_HEALTH_DEGRADED, 2
  field :DEVICE_HEALTH_FAULT, 3
end

defmodule Ballast.Device.V1.AckOutcome do
  @moduledoc false

  use Protobuf,
    enum: true,
    full_name: "ballast.device.v1.AckOutcome",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :ACK_OUTCOME_UNSPECIFIED, 0
  field :ACK_OUTCOME_ACCEPTED, 1
  field :ACK_OUTCOME_REJECTED_STALE, 2
  field :ACK_OUTCOME_REJECTED_EXPIRED, 3
  field :ACK_OUTCOME_REJECTED_SIGNATURE, 4
  field :ACK_OUTCOME_REJECTED_CAPACITY, 5
end

defmodule Ballast.Device.V1.DeviceState do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.device.v1.DeviceState",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :device_id, 2, type: :string, json_name: "deviceId"
  field :district_id, 3, type: :string, json_name: "districtId"
  field :rated_power_w, 4, type: :int32, json_name: "ratedPowerW"
  field :capacity_j, 5, type: :int64, json_name: "capacityJ"
  field :stored_j, 6, type: :int64, json_name: "storedJ"
  field :household_floor_j, 7, type: :int64, json_name: "householdFloorJ"
  field :health, 8, type: Ballast.Device.V1.DeviceHealth, enum: true
  field :armed_epoch, 9, type: :int64, json_name: "armedEpoch"
  field :armed_version, 10, type: :int64, json_name: "armedVersion"
end

defmodule Ballast.Device.V1.Reading do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.device.v1.Reading",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :device_id, 2, type: :string, json_name: "deviceId"
  field :district_id, 3, type: :string, json_name: "districtId"
  field :sequence, 4, type: :int64
  field :frequency_uhz, 5, type: :int64, json_name: "frequencyUhz"
  field :power_w, 6, type: :int32, json_name: "powerW"
  field :stored_j, 7, type: :int64, json_name: "storedJ"
end

defmodule Ballast.Device.V1.EvidenceSample do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.device.v1.EvidenceSample",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :at_us, 1, type: :int64, json_name: "atUs"
  field :frequency_uhz, 2, type: :int64, json_name: "frequencyUhz"
  field :power_w, 3, type: :int32, json_name: "powerW"
end

defmodule Ballast.Device.V1.Evidence do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.device.v1.Evidence",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :device_id, 2, type: :string, json_name: "deviceId"
  field :district_id, 3, type: :string, json_name: "districtId"
  field :award_id, 4, type: :string, json_name: "awardId"
  field :epoch, 5, type: :int64
  field :version, 6, type: :int64
  field :from_us, 7, type: :int64, json_name: "fromUs"
  field :to_us, 8, type: :int64, json_name: "toUs"
  field :delivered_j, 9, type: :int64, json_name: "deliveredJ"
  field :samples, 10, repeated: true, type: Ballast.Device.V1.EvidenceSample
  field :signature, 11, type: :bytes
end

defmodule Ballast.Device.V1.MeterReading do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.device.v1.MeterReading",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :device_id, 2, type: :string, json_name: "deviceId"
  field :meter_id, 3, type: :string, json_name: "meterId"
  field :from_us, 4, type: :int64, json_name: "fromUs"
  field :to_us, 5, type: :int64, json_name: "toUs"
  field :exported_j, 6, type: :int64, json_name: "exportedJ"
  field :signature, 7, type: :bytes
end

defmodule Ballast.Device.V1.CommandAck do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.device.v1.CommandAck",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :device_id, 2, type: :string, json_name: "deviceId"
  field :award_id, 3, type: :string, json_name: "awardId"
  field :epoch, 4, type: :int64
  field :version, 5, type: :int64
  field :outcome, 6, type: Ballast.Device.V1.AckOutcome, enum: true
end
