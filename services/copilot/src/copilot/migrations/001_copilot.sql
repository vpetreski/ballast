-- What arrived. The newest message about a thing holds, until the event has its proposal; from then on nothing changes any
-- more, so that a cited question keeps its answer.
create table clock (
  only_one boolean primary key default true check (only_one),
  revision bigint not null, wall_us bigint not null, scenario_us bigint not null, speed_milli bigint not null
);
create table events (
  event_id text primary key,
  opened_at_us bigint not null, closed_at_us bigint not null,
  nadir_uhz bigint not null, nadir_at_us bigint not null, rocof_uhz_per_s bigint not null
);
create table verdicts (
  event_id text not null, device_id text not null,
  verdict text not null, owed_j bigint not null, evidence_j bigint not null, metered_j bigint not null, accepted_j bigint not null,
  primary key (event_id, device_id)
);
create table manifests (
  event_id text primary key,
  deliveries integer not null, accepted_j bigint not null, deliveries_sha256 text not null,
  traceparent text not null
);
create table rejected (
  topic text not null, "partition" integer not null, "offset" bigint not null, reason text not null, value bytea,
  primary key (topic, "partition", "offset")
);

-- What was said. One proposal per event, whoever writes it and however often.
create table proposals (
  event_id text primary key,
  proposal_id text not null unique,
  closed_at_us bigint not null,
  findings jsonb not null, change jsonb, rationale jsonb,
  writer text not null, note text, dropped integer not null
);

-- What a person decided. A mistake in this service cannot change what was said or decided. Its own password could: the owner
-- of a table can drop a trigger.
create table decisions (
  proposal_id text primary key references proposals (proposal_id),
  outcome text not null check (outcome in ('APPROVED', 'REJECTED')),
  operator_id text not null, reason text not null, decided_at_us bigint not null
);
create function refuse() returns trigger language plpgsql as $$ begin raise exception '% is final', tg_table_name; end $$;
create trigger decisions_are_final before update or delete or truncate on decisions
  for each statement execute function refuse();
create trigger proposals_are_final before update or delete or truncate on proposals
  for each statement execute function refuse();

create table outbox (
  id bigint generated always as identity primary key,
  topic text not null, key text not null, value bytea not null, traceparent text not null
);
