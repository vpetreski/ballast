-- Everything here is copied from Kafka. Drop it, and the next start reads it all again from offset zero.

-- The place to continue reading. Written in the same transaction as the rows below, so the two always agree.
create table offsets (
  topic text not null,
  kafka_partition integer not null,
  next_offset bigint not null,
  primary key (topic, kafka_partition)
);

-- All sides of every entry, also those of other accounts: only an entry that adds up to zero is here in full.
create table postings (
  posting_id text primary key,
  entry_id text not null,
  account_id text not null,
  kind text not null,
  amount_micros bigint not null,
  currency text not null,
  award_id text not null,
  event_id text,                -- null when the money is for standing ready
  reverses_entry_id text,
  event_time_us bigint not null,
  check ((kind = 'reversal') = (reverses_entry_id is not null))
);
create index on postings (account_id);
create index on postings (entry_id);

-- A correction is a later row, because an amount that was booked before it can only be explained by the earlier one.
create table awards (
  seq bigint generated always as identity primary key,
  message_id text not null,
  award_id text not null,
  period_start_us bigint not null,
  period_end_us bigint not null,
  awarded_w bigint not null,
  availability_micros_per_mw_h bigint not null,
  utilisation_micros_per_mwh bigint not null,
  currency text not null,
  unique (award_id, message_id, period_start_us, period_end_us, awarded_w, availability_micros_per_mw_h, utilisation_micros_per_mwh, currency)
);
create table deliveries (
  seq bigint generated always as identity primary key,
  message_id text not null,
  event_id text not null,
  award_id text not null,
  device_id text not null,
  from_us bigint not null,
  to_us bigint not null,
  owed_j bigint not null,
  evidence_j bigint not null,
  metered_j bigint not null,
  accepted_j bigint not null,
  verdict text not null,
  unique (device_id, event_id, message_id, award_id, from_us, to_us, owed_j, evidence_j, metered_j, accepted_j, verdict)
);

create table grid_events (
  event_id text primary key,
  opened_at_us bigint not null,
  closed_at_us bigint,          -- null while it goes on
  nadir_uhz bigint not null
);

-- A message that can never be used: kept, counted, and not in the way of the ones behind it.
create table rejected (
  topic text not null,
  kafka_partition integer not null,
  kafka_offset bigint not null,
  reason text not null,
  payload bytea,
  primary key (topic, kafka_partition, kafka_offset)
);
