"""Offline validation and summary of completed optimization trial records.

This module only analyzes supplied records. It does not connect to Fluent,
start optimizers, or modify campaign state.
"""
from __future__ import annotations

import math
from collections.abc import Collection, Mapping


def summarize_completed_trials(trials: Collection[Mapping], *, startup_trials: int,
                               adaptive_trial_numbers: Collection[int]) -> dict:
    """Return a deterministic summary of complete, gate-passing trial records.

    ``adaptive_trial_numbers`` must be a finite collection of non-negative
    integer trial numbers. Rejecting duplicate values avoids silently masking
    an invalid campaign partition before it is reported.
    """
    if isinstance(startup_trials, bool) or not isinstance(startup_trials, int) or startup_trials < 0:
        raise ValueError("startup_trials must be a non-negative integer")
    if isinstance(adaptive_trial_numbers, (str, bytes)):
        raise ValueError("adaptive_trial_numbers must be a collection of integers")

    adaptive_numbers = list(adaptive_trial_numbers)
    if any(isinstance(number, bool) or not isinstance(number, int) or number < 0
           for number in adaptive_numbers):
        raise ValueError("adaptive_trial_numbers must contain non-negative integers")
    if len(set(adaptive_numbers)) != len(adaptive_numbers):
        raise ValueError("adaptive_trial_numbers must not contain duplicates")
    adaptive_set = set(adaptive_numbers)

    best_value = None
    best_trial = None
    startup_values = []
    adaptive_values = []
    complete_trials = 0
    failed_trials = 0
    curve = []

    for trial in trials:
        if not isinstance(trial, Mapping):
            raise ValueError("each trial must be a mapping")
        state = trial.get("optuna_state")
        gate = trial.get("gate")
        number = trial.get("trial_number")
        if isinstance(number, bool) or not isinstance(number, int) or number < 0:
            raise ValueError("trial_number must be a non-negative integer")
        if state not in {"COMPLETE", "FAIL"}:
            raise ValueError("optuna_state must be COMPLETE or FAIL")

        if state == "COMPLETE":
            complete_trials += 1
            if gate == "PASS":
                value = trial.get("Tmax_K")
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise ValueError("gate-passing COMPLETE trial requires finite Tmax_K")
                if best_value is None or value < best_value:
                    best_value = value
                    best_trial = number
                (adaptive_values if number in adaptive_set else startup_values).append(value)
        else:
            failed_trials += 1
        curve.append({"trial_number": number, "best_objective_K": best_value,
                      "gate": gate, "optuna_state": state})

    startup_best = min(startup_values, default=None)
    adaptive_best = min(adaptive_values, default=None)
    return {
        "best_objective_vs_trial": curve,
        "startup_random_best_K": startup_best,
        "adaptive_best_K": adaptive_best,
        "adaptive_improved_best": startup_best is not None and adaptive_best is not None
        and adaptive_best < startup_best,
        "adaptive_trial_count": len(adaptive_set),
        "n_startup_trials": startup_trials,
        "best_first_trial_number": best_trial,
        "complete_trials": complete_trials,
        "failed_trials": failed_trials,
    }
