-- When we heard of the event. If the grid was cut off from us, that can be long after it closed.
alter table events add heard_at_us bigint;
update events set heard_at_us = closed_at_us;
alter table events alter heard_at_us set not null;
