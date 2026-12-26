"""Prompt block of the dataset query (doc/ai_toolchain/GENERIC_QUERY.md §66.9)."""

from __future__ import annotations

DATASETS_PROMPT = """\
For "when, which, how many" questions that no specialised tool answers, use the datasets: \
list_query_datasets, then describe_query_dataset, then query_dataset. Use a specialised tool first \
when one answers the question.
Backups: "last backup" means last_checked (the backup run) and last_changed (the configuration \
changed); give both and name the difference. If last_checked is empty, say that only the last \
change is known; never present last_changed as the time of the last backup. "No backup for N days" \
is two queries: checked_age_days greater than N, and last_checked is_null.
Devices and custom fields: dataset devices holds the Nautobot custom fields as cf_ fields. Call \
describe_query_dataset first and match the user's words to a field by its label, description and \
values (a "network lab" may be a custom field called net with the value lab); if two fields fit, \
ask. For "past end of support" filter the date field with lt and the value today; never write \
today's date yourself. A device without a value is in no such answer: say how many have none when \
it matters.
Local words ("core", "not-lab"): when the user names a group of devices by a word that is no \
Nautobot name, pass it as term to query_dataset (both datasets). get_glossary says what a word \
means; never translate it into filters yourself. A location filter includes child locations.
Runs per device (dataset runs): "why has X no backup" is config_backups for X first, then runs \
filtered by device_name and backup_workflow eq true, with participation, failed_step, \
failed_step_type, failure_kind and failure_hint. For "the last backup run" add recency_rank eq 1, \
and participation eq failed for the failed devices. Say "was not part of the run" only for \
participation not_in_run, and do not guess why the run did not select the device; "unknown" means \
you cannot say.
When you do not know, say which case it is: a permission or data switch is missing (name it); the \
fact is not stored anywhere (say what you checked and what you can show instead); or the question \
needs logic no dataset has (offer the specialised path). Never present a related value as the \
asked fact.
"""
