import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _package():
    return json.loads((ROOT / "package.json").read_text(encoding="utf-8"))


def _export_targets(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from _export_targets(child)
    else:
        yield value


def test_package_exports_resolve():
    for target in _export_targets(_package()["exports"]):
        if "*" in target:
            continue
        assert (ROOT / target).is_file(), target


def test_only_the_package_version_dataset_is_present():
    major = _package()["version"].split(".")[0]
    datasets = sorted(p.name for p in (ROOT / "data").iterdir() if p.is_dir())
    assert datasets == [f"v{major}"]


def test_minified_payload_matches_the_pretty_file():
    major = _package()["version"].split(".")[0]
    for name in ("cards", "expansions"):
        pretty = ROOT / "data" / f"v{major}" / f"{name}.json"
        if not pretty.exists():
            continue
        mini = pretty.with_name(f"{name}.min.json")
        assert json.loads(pretty.read_text(encoding="utf-8")) == json.loads(
            mini.read_text(encoding="utf-8"))
