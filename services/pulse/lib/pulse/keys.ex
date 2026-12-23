defmodule Pulse.Keys do
  @moduledoc "The public keys of the homes, which tell whether a home really signed what comes in its name."

  alias Ballast.Common.V1.Signed

  @doc "Reads the file that `infra/identity` makes: one key id and one Ed25519 key in hex per line."
  @spec load(Path.t()) :: :ok
  def load(path) do
    keys =
      for line <- File.stream!(path), "device:" <> _ = line <- [line], into: %{} do
        [id, hex] = line |> String.trim() |> String.split(",")
        {id, Base.decode16!(hex, case: :lower)}
      end

    # Every process reads them where they are. Ten thousand keys are too many to copy into each.
    :persistent_term.put(__MODULE__, keys)
  end

  @doc "Whether the home it names signed exactly these payload bytes. To be asked before reading them."
  @spec signed?(Signed.t()) :: boolean
  def signed?(%Signed{} = envelope) do
    key = :persistent_term.get(__MODULE__)[envelope.key_id]

    key != nil and envelope.key_id == "device:" <> envelope.device_id and
      :crypto.verify(:eddsa, :none, envelope.payload, envelope.signature, [key, :ed25519])
  end
end
