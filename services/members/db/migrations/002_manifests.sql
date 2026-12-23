-- How much power stood ready when an event began. A correction is a later row, as above.
create table manifests (
  seq bigint generated always as identity primary key,
  message_id text not null,
  event_id text not null,
  award_id text not null,
  armed_w bigint not null
);
create index on manifests (award_id);
create index on manifests (event_id, seq);

-- The last word counts, also when it was said before: only a row equal to the newest one is a repetition.
alter table awards drop constraint awards_award_id_message_id_period_start_us_period_end_us_aw_key;
create index on awards (award_id, seq);
alter table deliveries drop constraint deliveries_device_id_event_id_message_id_award_id_from_us_t_key;
create index on deliveries (device_id, event_id, seq);
