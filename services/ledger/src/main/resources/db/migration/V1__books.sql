-- What other services told us. A row is never changed: a correction is a later row, and the highest seq is the newest.
-- The unique constraints name every column that matters, so a redelivery is ignored and a real difference is kept.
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

create table manifests (
  seq bigint generated always as identity primary key,
  message_id text not null,
  event_id text not null,
  award_id text not null,
  event_time_us bigint not null,
  deliveries integer not null,
  accepted_j bigint not null,
  sha256 text not null,
  unique (event_id, message_id, award_id, event_time_us, deliveries, accepted_j, sha256)
);
create index on manifests (award_id);

create table deliveries (
  seq bigint generated always as identity primary key,
  message_id text not null,
  event_id text not null,
  award_id text not null,
  device_id text not null,
  owed_j bigint not null,
  metered_j bigint not null,
  accepted_j bigint not null,
  verdict text not null,
  unique (event_id, device_id, message_id, award_id, owed_j, metered_j, accepted_j, verdict)
);

-- A message that can never be understood. It is kept, counted and does not block the ones behind it.
create table rejected (
  topic text not null,
  kafka_partition integer not null,
  kafka_offset bigint not null,
  reason text not null,
  payload bytea,
  primary key (topic, kafka_partition, kafka_offset)
);

-- Where each event stands. Derived from the facts, so it may change.
create table outcomes (
  event_id text primary key,
  state text not null check (state in ('WAITING', 'PARKED', 'SETTLED')),
  reason text
);

-- Which homes a settled event proved to be on an award. Derived, so it may change.
create table homes (
  event_id text not null,
  device_id text not null,
  award_id text not null,
  standing text not null,
  primary key (event_id, device_id)
);
create index on homes (award_id);

-- The books.
create table entries (
  seq bigint generated always as identity unique,
  entry_id text primary key,
  scope text not null check (scope in ('AWARD', 'EVENT')),
  scope_id text not null,
  kind text not null check (kind in ('AVAILABILITY', 'UTILISATION', 'PENALTY', 'FEE', 'REVERSAL')),
  digest text not null,
  award_id text not null,
  event_time_us bigint not null,
  currency text not null,
  reverses_entry_id text unique references entries, -- an entry can be cancelled once
  check ((kind = 'REVERSAL') = (reverses_entry_id is not null))
);
create index on entries (scope, scope_id);

create table postings (
  posting_id text primary key,
  entry_id text not null references entries,
  account_id text not null,
  amount_micros bigint not null check (amount_micros <> 0)
);
create index on postings (entry_id);
create index on postings (account_id);

create function refuse_change() returns trigger language plpgsql as $$
begin
  raise exception '% is append-only: book a reversal instead', tg_table_name using errcode = 'restrict_violation';
end $$;

create trigger append_only before update or delete or truncate on entries
  for each statement execute function refuse_change();
create trigger append_only before update or delete or truncate on postings
  for each statement execute function refuse_change();

-- All sides of an entry must arrive in one statement and add up to zero. That is stricter than a check at commit, and it costs
-- one pass over the new rows, where a deferred row trigger would add up a 10,000-home entry 10,000 times.
create function refuse_unbalanced() returns trigger language plpgsql as $$
declare
  bad text;
begin
  select a.entry_id into bad
    from (select entry_id, sum(amount_micros) as total, count(*) as sides from added group by entry_id) a
   where a.total <> 0 or a.sides <> (select count(*) from postings p where p.entry_id = a.entry_id)
   limit 1;
  if found then
    raise exception 'entry % does not balance to zero in one statement', bad using errcode = 'check_violation';
  end if;
  return null;
end $$;

create trigger balanced after insert on postings referencing new table as added
  for each statement execute function refuse_unbalanced();

-- Messages about new postings, written with them and deleted once Kafka has confirmed them.
create table outbox (
  id bigint generated always as identity primary key,
  message_key text not null,
  payload bytea not null,
  traceparent text
);
