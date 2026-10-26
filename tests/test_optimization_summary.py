"""Unit tests for offline optimization summary validation."""

import math

import pytest

from dsh_fluent.analysis.optimization_summary import summarize_completed_trials


def test_summary_uses_only_gate_passing_complete_trials_for_best_values():
    trials = [
        {"trial_number": 0, "optuna_state": "COMPLETE", "gate": "PASS", "Tmax_K": 650.0},
        {"trial_number": 1, "optuna_state": "COMPLETE", "gate": "FAIL", "Tmax_K": 500.0},
        {"trial_number": 2, "optuna_state": "FAIL", "gate": "FAIL"},
        {"trial_number": 3, "optuna_state": "COMPLETE", "gate": "PASS", "Tmax_K": 640.0},
    ]

    summary = summarize_completed_trials(trials, startup_trials=2, adaptive_trial_numbers=[3])

    assert summary["startup_random_best_K"] == 650.0
    assert summary["adaptive_best_K"] == 640.0
    assert summary["adaptive_improved_best"] is True
    assert summary["best_first_trial_number"] == 3
    assert summary["complete_trials"] == 3
    assert summary["failed_trials"] == 1
    assert [row["best_objective_K"] for row in summary["best_objective_vs_trial"]] == [650.0, 650.0, 650.0, 640.0]


@pytest.mark.parametrize(
    ("trials", "startup_trials", "adaptive_trial_numbers", "message"),
    [
        ([], True, [], "startup_trials"),
        ([], 1, [1, 1], "duplicates"),
        ([], 1, [True], "non-negative integers"),
        ([{"trial_number": 0, "optuna_state": "RUNNING", "gate": "PASS"}], 1, [], "COMPLETE or FAIL"),
        ([{"trial_number": 0, "optuna_state": "COMPLETE", "gate": "PASS", "Tmax_K": math.nan}], 1, [], "finite Tmax_K"),
    ],
)
def test_summary_rejects_invalid_campaign_records(trials, startup_trials, adaptive_trial_numbers, message):
    with pytest.raises(ValueError, match=message):
        summarize_completed_trials(
            trials, startup_trials=startup_trials, adaptive_trial_numbers=adaptive_trial_numbers
        )


def test_summary_reports_missing_partitions_without_claiming_improvement():
    summary = summarize_completed_trials(
        [{"trial_number": 4, "optuna_state": "COMPLETE", "gate": "PASS", "Tmax_K": 600.0}],
        startup_trials=0,
        adaptive_trial_numbers=[4],
    )

    assert summary["startup_random_best_K"] is None
    assert summary["adaptive_best_K"] == 600.0
    assert summary["adaptive_improved_best"] is False
    assert summary["adaptive_trial_count"] == 1
