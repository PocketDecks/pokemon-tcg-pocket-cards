"""The audit workflow keeps the guards that make a weekly run trustworthy."""
import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"


def test_every_action_is_pinned_to_a_commit():
    """A floating tag lets a compromised release run with our token."""
    for path in WORKFLOWS.glob("*.yml"):
        for match in re.finditer(r"uses: ([\w.-]+/[\w.-]+)@(\S+)",
                                 path.read_text(encoding="utf-8")):
            assert re.fullmatch(r"[0-9a-f]{40}", match.group(2)), f"{path.name}: {match.group(0)}"


def test_every_job_has_a_timeout():
    """A hung step otherwise sits for the six-hour default."""
    for path in WORKFLOWS.glob("*.yml"):
        text = path.read_text(encoding="utf-8")
        jobs = text.split("jobs:", 1)[1]
        assert jobs.count("runs-on:") == jobs.count("timeout-minutes:"), path.name


def test_publish_workflow_can_dispatch_a_legacy_tag():
    """Legacy tags predate the workflow file, so dispatch checks them out by input."""
    text = (WORKFLOWS / "publish.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch:" in text
    assert "ref: ${{ github.event.inputs.tag || github.ref }}" in text
    assert "RELEASE_TAG: ${{ github.event.inputs.tag || github.ref_name }}" in text
    assert 'case "$RELEASE_TAG" in' in text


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
