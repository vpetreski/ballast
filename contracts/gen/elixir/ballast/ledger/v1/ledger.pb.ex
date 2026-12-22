defmodule Ballast.Ledger.V1.PostingKind do
  @moduledoc false

  use Protobuf,
    enum: true,
    full_name: "ballast.ledger.v1.PostingKind",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :POSTING_KIND_UNSPECIFIED, 0
  field :POSTING_KIND_AVAILABILITY, 1
  field :POSTING_KIND_UTILISATION, 2
  field :POSTING_KIND_PENALTY, 3
  field :POSTING_KIND_FEE, 4
  field :POSTING_KIND_REVERSAL, 5
end

defmodule Ballast.Ledger.V1.Posting do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.ledger.v1.Posting",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :posting_id, 2, type: :string, json_name: "postingId"
  field :entry_id, 3, type: :string, json_name: "entryId"
  field :account_id, 4, type: :string, json_name: "accountId"
  field :kind, 5, type: Ballast.Ledger.V1.PostingKind, enum: true
  field :amount_micros, 6, type: :int64, json_name: "amountMicros"
  field :currency, 7, type: :string
  field :award_id, 8, type: :string, json_name: "awardId"
  field :event_id, 9, type: :string, json_name: "eventId"
  field :reverses_entry_id, 10, type: :string, json_name: "reversesEntryId"
end
