#!/bin/sh
# Writes the passwd entry for the user ID the container was started with, then runs the command.
# /etc/passwd is a link to /tmp/passwd (see Dockerfile).
set -eu
{ cat /etc/passwd.base; echo "app:x:$(id -u):$(id -g)::/tmp:/usr/sbin/nologin"; } > /tmp/passwd
exec "$@"
