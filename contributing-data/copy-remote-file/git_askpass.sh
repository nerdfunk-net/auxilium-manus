#!/bin/sh
# Called by git instead of a terminal prompt when [git] auth = "token".
case "$1" in
    Username*) printf '%s\n' "$SSH_FETCH_GIT_USERNAME" ;;
    *) printf '%s\n' "$SSH_FETCH_GIT_TOKEN" ;;
esac
