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
