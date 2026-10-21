# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Audit an explicitly authorized prefix resume without changing the frozen plan."""
from __future__ import annotations
from copy import deepcopy
from .scientific_validation import usable


def resume_prefix(plan, completed_records, verify_completed):
    """Only independently audited COMPLETE results occupy scheduled science slots.

    This is not Trial recovery. The caller must create a new live Fresh context
    and a distinct execution identity for the incomplete scheduled point.
    """
    records = deepcopy(completed_records)
    if len(records) >= len(plan['points']):
        raise ValueError('No incomplete scheduled probe to resume')
    jobs = set()
    for point, record in zip(plan['points'], records):
        if any(record.get(key) != value for key, value in point.items()):
            raise ValueError('Completed records are not the frozen ordered prefix')
        if not usable(record) or not record.get('job_id') or record['job_id'] in jobs:
            raise ValueError('Incomplete, failed or duplicate result cannot enter resume statistics')
        if verify_completed(record) is not True:
            raise ValueError('Completed result did not pass independent artifact audit')
        jobs.add(record['job_id'])
    return records, deepcopy(plan['points'][len(records):])
