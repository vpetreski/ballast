# verdicts-paid

Verdicts have been lying in front of the ledger for ten seconds, so members wait for their money. None is lost: Kafka keeps them until the
ledger has booked them. `./ballast status` tells whether the ledger runs, `./ballast logs ledger` why it does not get on, most often because
PostgreSQL refuses it. `./ballast up --observe` starts it again; it goes on where its last transaction ended and pays nobody
twice. If the lag is gone and an event is still unpaid, this alert is not about it: `GET /v1/books` lists what is waiting or parked, with the reason.
