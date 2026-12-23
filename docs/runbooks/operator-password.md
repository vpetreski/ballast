# Change the operator's password

**When.** Somebody who should not know the password may know it, or an operator has left. There is one operator and one password, in `.env`.

**What it means.** Whoever knows it can approve a change to how all homes behave. A cookie from signing in is sealed with the password, so a new password
also ends every session at once.

**Is anybody without power or money?** No. For the few seconds of the restart nobody can approve anything.

## Look

Is there a decision that none of us made? The last command shows whether the present password works, without printing it:

```sh
docker exec ballast-postgres-1 psql -U postgres copilot -c "select proposal_id, outcome, reason, to_timestamp(decided_at_us / 1e6) as decided_at from decisions order by decided_at_us desc limit 5"
sed -n 's/^COPILOT_OPERATOR_PASSWORD=\(.*\)/{"password":"\1"}/p' .env | curl -s -w ' %{http_code}\n' -c /tmp/old.cookie localhost:7460/v1/session -H 'content-type: application/json' -d @-
```

```
 proposal_id | outcome | reason | decided_at
-------------+---------+--------+------------
(0 rows)
{"operator_id":"operator"} 200
```

## Act

Take the line out of `.env`. `./ballast up` makes a new password for a line that is missing, and restarts the copilot because its settings changed:

```sh
grep -v '^COPILOT_OPERATOR_PASSWORD=' .env >.env.new && chmod 600 .env.new && mv .env.new .env
./ballast up
```

Read the new one with `grep COPILOT_OPERATOR .env` when nobody looks over your shoulder. Do not change the passwords of the databases this way: PostgreSQL
learned them when it was first started and does not read `.env` again.

## How you know it is over

The copilot needs a few seconds to start. Then the new password opens the door, and the cookie of the old one, kept above, no longer does:

```sh
until curl -sf -o /dev/null localhost:7460/healthz; do sleep 1; done
sed -n 's/^COPILOT_OPERATOR_PASSWORD=\(.*\)/{"password":"\1"}/p' .env | curl -s -w ' %{http_code}\n' localhost:7460/v1/session -H 'content-type: application/json' -d @-
curl -s -w ' %{http_code}\n' -b /tmp/old.cookie localhost:7460/v1/session; rm /tmp/old.cookie
```

```
{"operator_id":"operator"} 200
{"error":"only a signed-in operator can do this"} 401
```

## Write down

When and why, never the password. If there is a decision that none of us made: its proposal and its time.
Nobody can take a decision back; `dispatch` uses the change for the next award it plans, once.
