#!/usr/bin/env bash
# One database, one owner and one password per service. No service can read another's tables.
set -euo pipefail
for name in $BALLAST_DATABASES; do
  password_var="${name^^}_DB_PASSWORD"
  psql -v ON_ERROR_STOP=1 -v name="$name" -v password="${!password_var}" --username "$POSTGRES_USER" --dbname postgres <<'SQL'
create role :"name" login password :'password';
grant :"name" to current_user with set true; -- a managed admin is no superuser and needs this to give a database away
create database :"name" owner :"name";
revoke all on database :"name" from public;
SQL
done
