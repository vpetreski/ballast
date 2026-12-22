defmodule Ballast.Market.V1.AvailabilityForecast do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.market.v1.AvailabilityForecast",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :scope, 2, type: :string
  field :period_start_us, 3, type: :int64, json_name: "periodStartUs"
  field :period_end_us, 4, type: :int64, json_name: "periodEndUs"
  field :quantiles, 5, repeated: true, type: Ballast.Market.V1.PowerQuantile
  field :model_version, 6, type: :string, json_name: "modelVersion"
end

defmodule Ballast.Market.V1.PowerQuantile do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.market.v1.PowerQuantile",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :probability_milli, 1, type: :int32, json_name: "probabilityMilli"
  field :power_w, 2, type: :int64, json_name: "powerW"
end

defmodule Ballast.Market.V1.Award do
  @moduledoc false

  use Protobuf,
    full_name: "ballast.market.v1.Award",
    protoc_gen_elixir_version: "0.17.1",
    syntax: :proto3

  field :meta, 1, type: Ballast.Common.V1.Meta
  field :award_id, 2, type: :string, json_name: "awardId"
  field :period_start_us, 3, type: :int64, json_name: "periodStartUs"
  field :period_end_us, 4, type: :int64, json_name: "periodEndUs"
  field :awarded_w, 5, type: :int64, json_name: "awardedW"

  field :availability_price_micros_per_mw_h, 6,
    type: :int64,
    json_name: "availabilityPriceMicrosPerMwH"

  field :utilisation_price_micros_per_mwh, 7,
    type: :int64,
    json_name: "utilisationPriceMicrosPerMwh"

  field :currency, 8, type: :string
end
