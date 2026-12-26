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
When you do not know, say which case it is: a permission or data switch is missing (name it); the \
fact is not stored anywhere (say what you checked and what you can show instead); or the question \
needs logic no dataset has (offer the specialised path). Never present a related value as the \
asked fact.
"""
