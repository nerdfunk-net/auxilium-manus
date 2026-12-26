---
name: backup-status-of-devices
title: When were devices last backed up
when: "when was the last backup of X; which devices have no backup; no backup for N days; backups per location; why is there no backup"
tools: [describe_query_dataset, query_dataset, list_runs, get_run, get_step_result]
scope: read-only
---
# Backup status of devices

## When to use
The question is about whether or when devices were backed up, not about what their configuration says.

## Inputs to collect
- The device name as the inventory has it, or the group asked about (all devices, a location).
- The number of days, when the question is "no backup for N days". Ask if it is missing.

## Steps
1. Call `describe_query_dataset` for `config_backups`, then `query_dataset`.
2. One device: filter `device_name` eq; select `kind`, `last_checked`, `checked_age_days`, `last_changed`, `has_backup`.
3. No backup for N days: query `checked_age_days` gt N, and a second time `last_checked` is_null. Report both
   groups apart: "older than N days" and "never recorded".
4. No backup file at all: filter `has_backup` eq false, and ask a second time with `has_backup` is_null. The second
   group is "unknown", not "has a backup": report it apart, with the note that says why. Count per location with
   `group_by` and `count_devices`.
5. Why a device has none: `list_runs` for failed runs of the backup workflow, then `get_run` and
   `get_step_result`. Say also when the device was not part of the run at all.

## Stop conditions
- The question is answered with the rows: stop.

## Report
1. The devices or the date, with the meaning of the date (last backup run or last configuration change).
2. What could not be determined, and why.

## Limits
- Read-only. Never present `last_changed` as the time of the last backup.
- Use only the tools listed for this playbook; if one is unavailable, skip its step and say so.
