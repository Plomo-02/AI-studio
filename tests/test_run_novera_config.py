"""Offline check that repeated one-command runs share the campaign ceiling."""

import json

import pytest

from scripts.experiments.run_novera import campaign_spend, run_plan


def test_new_attempts_and_unknown_costs_reduce_the_shared_budget(tmp_path):
    root = tmp_path / "runs"
    attempt = root / "first"
    attempt.mkdir(parents=True)
    (attempt / "provider-calls.json").write_text(
        json.dumps(
            {
                "calls": [
                    {"cost": 0.08, "estimated_cost_usd": 0.1},
                    {"cost": None, "estimated_cost_usd": 0.02},
                ]
            }
        ),
        encoding="utf-8",
    )
    config = {
        "campaign": {"prior_reported_usd": 0.18, "prior_unknown_reserves_usd": 0.05, "max_usd": 0.5},
        "run": {"output_root": str(root), "budget_usd": 0.1},
    }
    assert campaign_spend(config) == pytest.approx((0.26, 0.07))
    assert run_plan(config) == pytest.approx((0.26, 0.07, 0.1, 0.5))
    config["run"]["budget_usd"] = 0.18
    with pytest.raises(ValueError, match="Budget non disponibile"):
        run_plan(config)
