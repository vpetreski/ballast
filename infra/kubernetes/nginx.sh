#!/usr/bin/env bash
# Prints the control room's nginx.conf as a cluster needs it: ./nginx.sh DNS_ADDRESS NAMESPACE
# The file names the DNS server of Docker, and nginx does not know that "pulse" is short for pulse.<namespace>.svc.cluster.local.
set -euo pipefail
sed -e "s|resolver 127\.0\.0\.11 |resolver $1 |" -e "s|http://\$service:|http://\$service.$2.svc.cluster.local:|" \
  "$(dirname "${BASH_SOURCE[0]}")/../../services/control-room/nginx.conf" |
  awk -v dns="resolver $1 " -v name="\$service.$2." '{ print; if (index($0, dns)) a = 1; if (index($0, name)) b = 1 }
    END { if (!(a && b)) { print "nginx.sh: nginx.conf has changed, both replacements must be checked" >"/dev/stderr"; exit 1 } }'
