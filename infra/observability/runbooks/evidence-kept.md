# evidence-kept

More than one message in a hundred needed over a second from a home's stream into Kafka. Homes keep their evidence until the gateway has
confirmed it, so nothing is lost yet, but settlement will be late. Compare the topics of `ballast_gateway_evidence_duration_seconds`: if all
are slow, Kafka is, and `./ballast memory` shows whether it has reached its limit; if one is, look for a crowd of homes sending it at once,
which passes by itself. Do not make the gateway confirm earlier: a confirmation before Kafka's is a promise nobody keeps.
