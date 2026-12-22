defmodule Pulse.Repo.Migrations.Pulse do
  use Ecto.Migration

  def change do
    # History: one row per scenario second for the grid and for each district.
    create table(:seconds, primary_key: false) do
      add :scope, :text, primary_key: true
      add :at_us, :bigint, primary_key: true
      add :frequency_median_uhz, :bigint, null: false
      add :frequency_min_uhz, :bigint, null: false
      add :frequency_max_uhz, :bigint, null: false
      add :homes_power_w, :bigint, null: false
      add :reporting, :integer, null: false
    end

    create table(:events, primary_key: false) do
      add :event_id, :text, primary_key: true
      add :opened_at_us, :bigint, null: false
      add :closed_at_us, :bigint
      add :nadir_uhz, :bigint, null: false
      add :nadir_at_us, :bigint, null: false
      add :rocof_uhz_per_s, :bigint, null: false
    end

    create table(:outbox) do
      add :key, :text, null: false
      add :message, :binary, null: false
      add :traceparent, :text
    end

    # Always at most one row: everything the grid process needs to go on.
    create table(:checkpoint, primary_key: false) do
      add :id, :integer, primary_key: true
      add :looked_until_us, :bigint, null: false
      add :closed_until_us, :bigint, null: false
      add :offsets, :binary, null: false
      add :detector, :binary, null: false
    end

    create constraint(:checkpoint, :only_one, check: "id = 1")

    # Messages that can never be used.
    create table(:rejected, primary_key: false) do
      add :topic, :text, primary_key: true
      add :partition, :integer, primary_key: true
      add :offset, :bigint, primary_key: true
      add :reason, :text, null: false
      add :rejected_at, :timestamptz, null: false, default: fragment("now()")
    end
  end
end
