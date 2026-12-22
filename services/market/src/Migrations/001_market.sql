-- Every forecast for the whole fleet that came in time. The newest one of a period is bid with.
create table forecasts (
    message_id  text primary key,
    period      int not null,
    made_at_us  bigint not null,
    p10_w       bigint not null check (p10_w >= 0),
    traceparent text
);
create index on forecasts (period, made_at_us desc, message_id desc);

-- One row per period, for ever: this key is why a period is never sold twice.
create table auctions (
    period              int primary key check (period > 0),
    held_at_us          bigint not null,
    forecast_message_id text references forecasts, -- null: there was none, so we did not bid
    demand_w            bigint not null,
    price_micros        bigint not null
);

-- The order book: every offer, ours included, and how much of it was accepted.
create table offers (
    period       int not null references auctions,
    seller       text not null,
    power_w      bigint not null check (power_w > 0),
    price_micros bigint not null,
    accepted_w   bigint not null check (accepted_w between 0 and power_w),
    primary key (period, seller)
);

-- What we sold. The exact bytes go to Kafka, however often they are sent.
create table awards (
    period      int primary key references auctions,
    message     bytea not null,
    traceparent text,
    sent        boolean not null default false
);
create index on awards (period) where not sent;

-- Messages that change nothing, with the reason. Their place in Kafka is the key, so reading one again does not count it twice.
create table set_aside (
    kafka_partition int not null,
    kafka_offset    bigint not null,
    reason          text not null,
    period          int, -- known for a forecast that came too late
    message         bytea,
    primary key (kafka_partition, kafka_offset)
);
