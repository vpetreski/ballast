-- How much power stood ready when an event began. A correction is a later row, as above.
create table manifests (
  seq bigint generated always as identity primary key,
  message_id text not null,
  event_id text not null,
  award_id text not null,
  armed_w bigint not null,
  unique (event_id, message_id, award_id, armed_w)
);
create index on manifests (award_id);
