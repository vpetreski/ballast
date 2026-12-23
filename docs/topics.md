# Topics

Generated from [`contracts/topics.toml`](../contracts/topics.toml) by `python3 checks/topics.py --write`.

| Topic | Message | Key | Partitions | Kept | From | To |
|---|---|---|---:|---|---|---|
| `sim.clock.v1` | ballast.sim.v1.ClockAnchor | clock | 1 | newest per key | edge | all |
| `device.state.v1` | ballast.device.v1.DeviceState | device_id | 6 | newest per key | gateway | forecast, dispatch |
| `telemetry.readings.v1` | ballast.device.v1.Reading | device_id | 6 | 1 h | gateway | pulse |
| `device.evidence.v1` | ballast.common.v1.Signed carrying ballast.device.v1.Evidence | device_id | 6 | 2160 h | gateway | dispatch, pulse |
| `meter.readings.v1` | ballast.common.v1.Signed carrying ballast.device.v1.MeterReading | device_id | 6 | 2160 h | gateway | dispatch |
| `device.acks.v1` | ballast.device.v1.CommandAck | device_id | 6 | 168 h | gateway | dispatch |
| `dispatch.commands.v1` | ballast.common.v1.Signed carrying ballast.dispatch.v1.Command | device_id | 6 | 168 h | dispatch | gateway |
| `forecast.availability.v1` | ballast.market.v1.AvailabilityForecast | scope | 6 | 720 h | forecast | market |
| `market.awards.v1` | ballast.market.v1.Award | award_id | 6 | 2160 h | market | dispatch, ledger, members |
| `grid.events.v1` | ballast.grid.v1.GridEvent | grid | 1 | 2160 h | pulse | dispatch, forecast, copilot, members |
| `delivery.verified.v1` | ballast.dispatch.v1.DeliveryVerified | device_id | 6 | 2160 h | dispatch | ledger, members, copilot |
| `delivery.manifest.v1` | ballast.dispatch.v1.DeliveryManifest | event_id | 1 | 2160 h | dispatch | ledger, copilot, members |
| `ledger.postings.v1` | ballast.ledger.v1.Posting | account_id/posting_id | 6 | newest per key | ledger | members |
| `copilot.proposals.v1` | ballast.copilot.v1.Proposal | proposal_id | 1 | 2160 h | copilot | control-room (through the copilot API) |
| `operator.decisions.v1` | ballast.copilot.v1.OperatorDecision | proposal_id | 1 | 2160 h | copilot | dispatch |
