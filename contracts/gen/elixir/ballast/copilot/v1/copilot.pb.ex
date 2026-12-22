defmodule Ballast.Copilot.V1.DecisionOutcome do
  @moduledoc false

  use Protobuf,
    enum: true,
    full_name: "ballast.copilot.v1.DecisionOutcome",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :DECISION_OUTCOME_UNSPECIFIED, 0
  field :DECISION_OUTCOME_APPROVED, 1
  field :DECISION_OUTCOME_REJECTED, 2
end

defmodule Ballast.Copilot.V1.Citation do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.copilot.v1.Citation",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :query_id, 1, type: :string, json_name: "queryId"
  field :result_sha256, 2, type: :string, json_name: "resultSha256"
end

defmodule Ballast.Copilot.V1.Claim do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.copilot.v1.Claim",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :text, 1, type: :string
  field :citations, 2, repeated: true, type: Ballast.Copilot.V1.Citation
end

defmodule Ballast.Copilot.V1.Proposal do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.copilot.v1.Proposal",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :proposal_id, 2, type: :string, json_name: "proposalId"
  field :event_id, 3, type: :string, json_name: "eventId"
  field :findings, 4, repeated: true, type: Ballast.Copilot.V1.Claim
  field :change, 5, type: Ballast.Copilot.V1.ParameterChange
  field :rationale, 6, type: Ballast.Copilot.V1.Claim
end

defmodule Ballast.Copilot.V1.ParameterChange do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.copilot.v1.ParameterChange",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :deadband_uhz, 1, type: :int64, json_name: "deadbandUhz"
  field :full_at_uhz, 2, type: :int64, json_name: "fullAtUhz"
end

defmodule Ballast.Copilot.V1.OperatorDecision do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.copilot.v1.OperatorDecision",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :proposal_id, 2, type: :string, json_name: "proposalId"
  field :outcome, 3, type: Ballast.Copilot.V1.DecisionOutcome, enum: true
  field :operator_id, 4, type: :string, json_name: "operatorId"
  field :reason, 5, type: :string
  field :change, 6, type: Ballast.Copilot.V1.ParameterChange
end
