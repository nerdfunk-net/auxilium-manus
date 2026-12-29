---
name: backup-status-of-devices
title: When were devices last backed up
when: "when was the last backup of X; which devices have no backup; no backup for N days; backups per location; why is there no backup"
tools: [describe_query_dataset, query_dataset, get_run, get_step_result]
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
   Do not filter `kind` unless the user names one; show running and startup per device. If the result notes that
   the last backup run failed for a device, say that first.
3. No backup for N days: query `checked_age_days` gt N, and a second time `last_checked` is_null. Report both
   groups apart: "older than N days" and "never recorded".
4. No backup file at all: filter `has_backup` eq false, and ask a second time with `has_backup` is_null. The second
   group is "unknown", not "has a backup": report it apart, with the note that says why. Count per location with
   `group_by` and `count_devices`.
5. Why a device has none: after step 2, `query_dataset` on `runs` with `device_name` eq and
   `backup_workflow` eq true; select the run number, `workflow`, `started`, `recency_rank`, `participation`,
   `failed_step`, `failed_step_type`, `failure_kind`, `failure_hint`, `stored_backup_marker`. Judge by the
   newest runs first. For "the last backup run" add `recency_rank` eq 1, and for the devices that failed in
   it `participation` eq failed, without naming a device. Name the failed step with its name and step id. For more detail on one run use
   `get_run` or `get_step_result`.
6. `not_in_run`: say that the run did not contain the device; do not guess why. `unknown`: say that the run
   does not tell. No rows: no stored backup run you may see, which does not mean there never was one.

## Stop conditions
- The question is answered with the rows: stop.

## Report
1. The devices or the date, with the meaning of the date (last backup run or last configuration change).
2. What could not be determined, and why.

## Limits
- Read-only. Never present `last_changed` as the time of the last backup.
- Use only the tools listed for this playbook; if one is unavailable, skip its step and say so.

## Flowchart

```mermaid
flowchart TD
    A["1. describe_query_dataset config_backups"] --> Q{"Question"}
    Q -->|one device| O["2. query_dataset: state of running and startup"]
    Q -->|no backup for N days| N["3. Two queries: older than N days,<br/>and never recorded"]
    Q -->|no backup file at all| F["4. Two queries: has_backup false,<br/>and unknown"]
    Q -->|why is there none| W["5. query_dataset on runs<br/>get_run, get_step_result"]
    O --> Z([Report, groups kept apart])
    N --> Z
    F --> Z
    W --> Z
```
