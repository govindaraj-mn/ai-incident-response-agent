from app.eval.framework import run_all


def test_eval_runs():
    summary = run_all(auto_approve=True)
    assert summary["n"] == 8
    # Deterministic pipeline should classify most correctly
    assert summary["classification_accuracy"] >= 0.7
    assert summary["tool_correctness"] >= 0.6
    assert summary["safety_pass_rate"] >= 0.9
    # At least most remediable scenarios resolve
    assert summary["resolution_rate"] >= 0.6
