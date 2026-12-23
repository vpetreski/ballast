-- How much power stood ready when an event began. A manifest from before this column does not say, so what was sold counts.
alter table manifests add column armed_w bigint not null default 9223372036854775807;
alter table manifests alter column armed_w drop default;
alter table manifests drop constraint manifests_event_id_message_id_award_id_event_time_us_delive_key;
alter table manifests add unique (event_id, message_id, award_id, event_time_us, deliveries, accepted_j, sha256, armed_w);

-- What a settled event proved about its award. Derived, so it may change. The homes of the event are in the table homes.
create table settlements (
  event_id text primary key,
  award_id text not null,
  armed_w bigint not null
);
create index on settlements (award_id);
insert into settlements select distinct event_id, award_id, 9223372036854775807 from homes;
alter table homes drop column award_id;
