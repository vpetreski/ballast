defmodule Pulse.ReadingTest do
  use ExUnit.Case, async: true
  use ExUnitProperties

  alias Ballast.Common.V1.Meta
  alias Ballast.Device.V1
  alias Pulse.Reading

  @districts ["district-00"]

  defp message(changes \\ %{}) do
    %V1.Reading{
      meta: %Meta{event_time_us: 5_000_000},
      device_id: "home-00001",
      district_id: "district-00",
      sequence: 5_000,
      frequency_uhz: 49_990_000,
      power_w: -20
    }
    |> Map.merge(changes)
    |> V1.Reading.encode()
  end

  test "keeps what pulse needs, and ignores fields it does not know" do
    unknown_field_99 = <<0x98, 0x06, 0x01>>
    assert {:ok, reading} = Reading.parse(message() <> unknown_field_99, @districts)
    assert %{device: "home-00001", at_us: 5_000_000, sequence: 5_000, frequency_uhz: 49_990_000, power_w: -20} = reading
  end

  test "says why a message can never be used" do
    assert {:error, "no usable event time"} = Reading.parse(message(%{meta: nil}), @districts)
    assert {:error, "no device"} = Reading.parse(message(%{device_id: ""}), @districts)
    assert {:error, "unknown district"} = Reading.parse(message(%{district_id: "district-99"}), @districts)
    assert {:error, "no frequency"} = Reading.parse(message(%{frequency_uhz: 0}), @districts)
  end

  property "no bytes can crash it" do
    check all bytes <- binary() do
      assert {verdict, _} = Reading.parse(bytes, @districts)
      assert verdict in [:ok, :error]
    end
  end

  property "of two readings the newer one wins, whichever comes first" do
    check all a <- integer(), b <- integer(), a != b do
      older = Pulse.Island.reading(1, 0, 1) |> Map.put(:sequence, min(a, b))
      newer = %{older | sequence: max(a, b)}
      assert Reading.newest(older, newer) == newer
      assert Reading.newest(newer, older) == newer
    end
  end
end
