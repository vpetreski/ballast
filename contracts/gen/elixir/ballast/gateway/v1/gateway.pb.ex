defmodule Ballast.Gateway.V1.ConnectRequest do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.gateway.v1.ConnectRequest",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  oneof :frame, 0

  field :hello, 1, type: Ballast.Gateway.V1.Hello, oneof: 0
  field :reading, 2, type: Ballast.Device.V1.Reading, oneof: 0
  field :state, 3, type: Ballast.Device.V1.DeviceState, oneof: 0
  field :evidence, 4, type: Ballast.Device.V1.Evidence, oneof: 0
  field :meter, 5, type: Ballast.Device.V1.MeterReading, oneof: 0
  field :ack, 6, type: Ballast.Device.V1.CommandAck, oneof: 0
end

defmodule Ballast.Gateway.V1.Hello do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.gateway.v1.Hello",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :concentrator_id, 1, type: :string, json_name: "concentratorId"
  field :device_ids, 2, repeated: true, type: :string, json_name: "deviceIds"
end

defmodule Ballast.Gateway.V1.ConnectResponse do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.gateway.v1.ConnectResponse",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  oneof :frame, 0

  field :command, 1, type: Ballast.Dispatch.V1.Command, oneof: 0
  field :durable, 2, type: Ballast.Gateway.V1.Durable, oneof: 0
  field :slow_down, 3, type: Ballast.Gateway.V1.SlowDown, json_name: "slowDown", oneof: 0
end

defmodule Ballast.Gateway.V1.Durable do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.gateway.v1.Durable",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :message_ids, 1, repeated: true, type: :string, json_name: "messageIds"
end

defmodule Ballast.Gateway.V1.SlowDown do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.gateway.v1.SlowDown",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :min_interval_ms, 1, type: :int32, json_name: "minIntervalMs"
end
