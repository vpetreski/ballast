defmodule Ballast.Common.V1.Meta do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.common.v1.Meta",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :message_id, 1, type: :string, json_name: "messageId"
  field :event_time_us, 2, type: :int64, json_name: "eventTimeUs"
  field :produced_at, 3, type: Google.Protobuf.Timestamp, json_name: "producedAt"
  field :producer, 4, type: :string
end

defmodule Ballast.Common.V1.Signed do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.common.v1.Signed",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :device_id, 2, type: :string, json_name: "deviceId"
  field :key_id, 3, type: :string, json_name: "keyId"
  field :payload, 4, type: :bytes
  field :signature, 5, type: :bytes
end
