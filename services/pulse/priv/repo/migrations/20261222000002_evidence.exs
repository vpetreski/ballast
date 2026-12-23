defmodule Pulse.Repo.Migrations.Evidence do
  use Ecto.Migration

  def change do
    # Evidence of the homes for times that pulse did not hear live. It stays for a day, in case more homes come back.
    create table(:evidence, primary_key: false) do
      add :device, :text, primary_key: true
      add :from_us, :bigint, primary_key: true
      add :to_us, :bigint, null: false
      add :payload, :binary, null: false
      add :arrived_at, :timestamptz, null: false, default: fragment("now()")
    end
  end
end
