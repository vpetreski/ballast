defmodule Pulse.Witness do
  @moduledoc "Homes that write down what they measure, and sign it: the evidence path without the homes."

  alias Ballast.Common.V1.Signed
  alias Ballast.Device.V1.{Evidence, EvidenceSample}

  # Like the recorder of `edge`: it writes below this, until it was calm for so long.
  @disturbed_uhz 49_985_000
  @calm_us 30_000_000

  @doc "Writes a file with the public keys of so many homes, and returns its path."
  def keys_file(homes) do
    path = Path.join(System.tmp_dir!(), "pulse-test-keys.csv")

    lines =
      for home <- 0..(homes - 1), kind <- ["device", "meter"], id = "#{kind}:home-#{home}" do
        {public, _seed} = :crypto.generate_key(:eddsa, :ed25519, seed(id))
        "#{id},#{Base.encode16(public, case: :lower)}\n"
      end

    File.write!(path, lines)
    path
  end

  defp seed(id), do: :crypto.hash(:sha256, id)

  @doc """
  The pieces of evidence a home writes during a course: `{slot_us, frequency_uhz}` every tenth of a second. Each home looks
  at its own moment of the slot. A sample is written when the frequency moved, and at least once a second.
  """
  def write(course, home) do
    offset_us = rem(home * 7_919, 100_000)

    course
    |> Enum.map(fn {slot_us, f} -> {slot_us + offset_us, f} end)
    |> Enum.chunk_while(nil, &observe/2, fn open -> {:cont, open, nil} end)
    |> Enum.reject(&is_nil/1)
    |> Enum.map(fn %{samples: samples} -> evidence(home, Enum.reverse(samples)) end)
  end

  defp observe({_at, f}, nil) when f >= @disturbed_uhz, do: {:cont, nil}
  defp observe({at, f}, nil), do: {:cont, %{samples: [{at, f}], low_us: at}}

  defp observe({at, f}, %{samples: [{before, last} | _] = samples} = open) do
    low_us = if f < @disturbed_uhz, do: at, else: open.low_us
    samples = if abs(f - last) >= 5_000 or at - before >= 1_000_000, do: [{at, f} | samples], else: samples
    open = %{samples: samples, low_us: low_us}
    if at - low_us > @calm_us, do: {:cont, open, nil}, else: {:cont, open}
  end

  @doc "Evidence with these samples, `{at_us, frequency_uhz}`."
  def evidence(home, samples) do
    %Evidence{
      device_id: "home-#{home}",
      district_id: "district-00",
      from_us: samples |> hd() |> elem(0),
      to_us: samples |> List.last() |> elem(0),
      samples: for({at, f} <- samples, do: %EvidenceSample{at_us: at, frequency_uhz: f, power_w: 0})
    }
  end

  @doc "The message of `device.evidence.v1`, signed by the home it is from or by another key."
  def sign(evidence, key_id \\ nil) do
    payload = Evidence.encode(evidence)
    key_id = key_id || "device:" <> evidence.device_id
    signature = :crypto.sign(:eddsa, :none, payload, [seed(key_id), :ed25519])
    Signed.encode(%Signed{device_id: evidence.device_id, key_id: key_id, payload: payload, signature: signature})
  end
end
