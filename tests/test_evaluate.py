"""Tests for M6 end-to-end evaluation harness."""
from __future__ import annotations

from mm.evaluate import build_eval_scenarios, format_report, main, run_evaluation
from mm.sim import Split


def test_eval_scenarios_use_only_test_and_stress_splits() -> None:
    scenarios = build_eval_scenarios(steps=100)
    assert len(scenarios) == 8
    splits = [s.split for s in scenarios]
    assert splits.count(Split.TEST) == 4
    assert splits.count(Split.STRESS) == 4
    assert len({s.seed for s in scenarios}) == 8

    shifted = build_eval_scenarios(steps=100, seed_offset=100)
    assert {s.seed for s in shifted}.isdisjoint({s.seed for s in scenarios})
    assert all(s.split in (Split.TEST, Split.STRESS) for s in shifted)


def test_run_evaluation_deterministic_and_invariant_clean() -> None:
    res_a, elapsed = run_evaluation(steps=150)
    res_b, _ = run_evaluation(steps=150)
    assert elapsed < 30.0
    assert len(res_a) == 16
    assert all(r.invariant_ok for r in res_a)
    assert [(r.scenario_name, r.agent_name, r.pnl, r.max_inventory) for r in res_a] == [
        (r.scenario_name, r.agent_name, r.pnl, r.max_inventory) for r in res_b
    ]
    report = format_report(res_a, elapsed)
    assert "NaiveBaselineMM" in report
    assert "AdversarialMM" in report
    assert "TEST SPLIT" in report
    assert "STRESS SPLIT" in report


def test_evaluate_main_succeeds() -> None:
    assert main() == 0
