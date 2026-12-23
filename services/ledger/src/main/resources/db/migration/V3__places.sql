-- Where to go on reading. Written in the transaction that writes what was read, so the two always agree, and an empty database
-- starts at the beginning. A database from before this table reads everything once more and comes to the same balances.
create table places (
  topic text not null,
  kafka_partition integer not null,
  next_offset bigint not null,
  primary key (topic, kafka_partition)
);

-- The last word counts, also when it was said before: only a fact equal to the newest one is a repetition.
alter table awards drop constraint awards_award_id_message_id_period_start_us_period_end_us_aw_key;
alter table manifests drop constraint manifests_event_id_message_id_award_id_event_time_us_delive_key;
alter table deliveries drop constraint deliveries_event_id_device_id_message_id_award_id_owed_j_me_key;
create index on awards (award_id, seq);
create index on manifests (event_id, seq);
create index on deliveries (event_id, device_id, seq);
