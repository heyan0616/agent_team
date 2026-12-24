#!/bin/sh
set -eu

# The API and worker run as one unprivileged account; a freshly attached named
# volume may arrive owned by root. Fix ownership once, then drop privileges.
if [ "$(id -u)" = "0" ]; then
    mkdir -p /data
    chown -R nexus:nexus /data 2>/dev/null || true
    exec gosu nexus "$@"
fi

exec "$@"
