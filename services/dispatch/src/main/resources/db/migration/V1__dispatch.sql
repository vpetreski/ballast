-- Leadership. Every transaction of the leader first renews this row for its own epoch: that one statement is the lease
-- renewal, the fence and the lock that makes writers take turns.
create table lease (
    only_row   boolean primary key default true check (only_row),
    epoch      bigint      not null,
    expires_at timestamptz not null
);
insert into lease (epoch, expires_at) values (0, now());

-- How far each input has been read, committed together with what was read.
create table inputs (
    topic         text    not null,
    partition     integer not null,
    next_offset   bigint  not null,
    primary key (topic, partition)
);

create table clock (
    only_row     boolean primary key default true check (only_row),
    revision     bigint not null,
    wall_us      bigint not null,
    scenario_us  bigint not null,
    speed_milli  bigint not null
);

create table homes (
    device_id         text    primary key,
    district_id       text    not null,
    rated_power_w     integer not null,
    stored_j          bigint  not null,
    household_floor_j bigint  not null,
    healthy           boolean not null,
    seen_at_us        bigint  not null
);

create table awards (
    award_id        text   primary key,
    period_start_us bigint not null,
    period_end_us   bigint not null,
    awarded_w       bigint not null,
    status          text   not null default 'WAITING' check (status in ('WAITING', 'ARMING', 'RELEASED')),
    nominal_uhz     bigint,
    deadband_uhz    bigint,
    full_at_uhz     bigint,
    target_w        bigint,
    ceiling_w       bigint,
    traceparent     text
);

-- The allocation snapshot and where each home stands: one row per Share of Saga.kt.
create table shares (
    award_id   text    not null references awards,
    device_id  text    not null references homes,
    capacity_w integer not null,
    epoch      bigint  not null,
    version    bigint  not null,
    asked_w    integer not null check (asked_w between 0 and capacity_w),
    held_w     integer not null,
    may_hold_w integer not null check (may_hold_w >= held_w),
    failed     boolean not null,
    primary key (award_id, device_id)
);

-- Every order ever issued. Zero watts is a RELEASE. A verdict needs to know what a home held at some moment in the past.
create table orders (
    device_id      text    not null references homes,
    epoch          bigint  not null,
    version        bigint  not null,
    award_id       text    not null references awards,
    watts          integer not null,
    accepted_at_us bigint,
    primary key (device_id, epoch, version)
);
create index orders_by_award on orders (award_id, device_id);

create table curve_changes (
    seq          bigint generated always as identity,
    proposal_id  text   primary key,
    deadband_uhz bigint not null,
    full_at_uhz  bigint not null,
    award_id     text references awards -- the one award it was used for
);

create table events (
    event_id     text    primary key,
    opened_at_us bigint  not null,
    closed_at_us bigint  not null,
    settled      boolean not null default false,
    traceparent  text
);

create table evidence (
    seq         bigint generated always as identity,
    message_id  text    not null,
    device_id   text    not null,
    award_id    text    not null,
    epoch       bigint  not null,
    version     bigint  not null,
    from_us     bigint  not null,
    to_us       bigint  not null,
    delivered_j bigint  not null,
    owed_j      bigint  not null,
    event_id    text references events, -- the one event it was used for
    primary key (device_id, message_id)
);

create table meters (
    seq        bigint generated always as identity,
    message_id text   not null,
    device_id  text   not null,
    from_us    bigint not null,
    to_us      bigint not null,
    exported_j bigint not null,
    event_id   text references events,
    primary key (device_id, message_id)
);

create table deliveries (
    event_id    text   not null references events,
    device_id   text   not null references homes,
    award_id    text   not null references awards,
    owed_j      bigint not null,
    evidence_j  bigint not null,
    metered_j   bigint not null,
    accepted_j  bigint not null,
    verdict     text   not null,
    primary key (event_id, device_id)
);

create table manifests (
    event_id          text    primary key references events,
    award_id          text    not null references awards,
    deliveries        integer not null,
    accepted_j        bigint  not null,
    deliveries_sha256 text    not null
);

-- Messages that changed nothing, with the reason. The key makes a second reading of the same record count once.
create table set_aside (
    topic         text    not null,
    partition     integer not null,
    record_offset bigint  not null,
    reason        text    not null,
    record_key    text,
    value         bytea   not null,
    primary key (topic, partition, record_offset)
);

create table outbox (
    id          bigint generated always as identity primary key,
    message_id  text not null unique,
    topic       text not null,
    key         text not null,
    value       bytea not null,
    traceparent text,
    sent_at     timestamptz
);
create index outbox_unsent on outbox (id) where sent_at is null;
