#!/bin/sh
# Called by ssh-add and ssh-keygen instead of a terminal prompt (see key_agent.py).
# A wrong passphrase is not offered a second time, otherwise ssh-add asks forever.
case "$1" in
    Bad*) exit 1 ;;
esac
printf '%s\n' "$SSH_FETCH_PASSPHRASE"
