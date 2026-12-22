defmodule Pulse.Scenario do
  @moduledoc "What pulse needs from `scenario/island.toml`, as integers."

  @enforce_keys [:open_below_uhz, :close_above_uhz, :close_after_us, :districts]
  defstruct @enforce_keys

  @type t :: %__MODULE__{
          open_below_uhz: integer,
          close_above_uhz: integer,
          close_after_us: integer,
          districts: [String.t()]
        }

  @spec load(Path.t()) :: t
  def load(path) do
    %{"detector" => detector, "homes" => homes} = Toml.decode_file!(path)

    %__MODULE__{
      open_below_uhz: millionths(detector["open_below_hz"]),
      close_above_uhz: millionths(detector["close_above_hz"]),
      close_after_us: millionths(detector["close_after_s"]),
      districts:
        for(n <- 0..(homes["districts"] - 1), do: "district-" <> String.pad_leading(Integer.to_string(n), 2, "0"))
    }
  end

  defp millionths(number), do: round(number * 1_000_000)
end
