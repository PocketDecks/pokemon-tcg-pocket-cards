"""The audit workflow keeps the guards that make a weekly run trustworthy."""
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"


def test_the_audit_issue_lookup_uses_the_exact_title():
    """A substring search adopts an unrelated issue and comments into it."""
    text = (WORKFLOWS / "audit.yml").read_text(encoding="utf-8")
    assert '"Source audit: our payload disagrees with two sources" in:title' in text


def test_the_audit_runs_one_at_a_time():
    """Two overlapping runs both find no issue and both create one."""
    text = (WORKFLOWS / "audit.yml").read_text(encoding="utf-8")
    assert "concurrency:" in text
    assert "cancel-in-progress: false" in text


def test_the_audit_issue_is_gated_on_the_report_not_the_exit_code():
    """A crashed audit has no report, so it must not open an issue."""
    text = (WORKFLOWS / "audit.yml").read_text(encoding="utf-8")
    assert "steps.counts.outputs.ours" in text
    assert "steps.sources.outcome == 'failure'" in text
    assert "steps.text.outcome == 'failure'" in text
