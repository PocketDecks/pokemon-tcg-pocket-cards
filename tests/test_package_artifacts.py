"""Tests for the packed-artifact gate and the manifest-driven publisher.

Nothing here touches the live npm registry: tarballs are packed with the
real ``npm pack`` from local staging dirs, and publish calls run through
an injected fake runner.
"""
import base64
import hashlib
import json
import subprocess
import tarfile
from pathlib import Path

import pytest

from build_packages import build_package
from npm_release_shapes import enabled_shapes
from publish_packages import PublishPlan, plan_from_manifest
from verify_package_artifacts import _pack_info, build_artifacts, verify_manifest

@pytest.fixture(scope="module")
def staged(tmp_path_factory):
    root = tmp_path_factory.mktemp("staging")
    for shape in ("core", "full"):
        build_package(shape, "5.5.0+c1", root)
    return root


@pytest.fixture(scope="module")
def artifacts(staged, tmp_path_factory):
    out = tmp_path_factory.mktemp("artifacts")
    manifest = build_artifacts(staged, ["core", "full"], "5.5.0+c1", "abc123", out)
    return out, manifest, staged


def test_enabled_shapes_file_enables_core_only():
    assert list(enabled_shapes()) == ["core"]


def test_npm_pack_info_accepts_npm12_object_output():
    output = json.dumps({
        "pokemon-tcg-pocket-cards-core-5.5.0.tgz": {
            "name": "pokemon-tcg-pocket-cards-core",
            "version": "5.5.0",
            "filename": "pokemon-tcg-pocket-cards-core-5.5.0.tgz",
            "integrity": "sha512-example",
        }
    })
    assert _pack_info(output) == {
        "name": "pokemon-tcg-pocket-cards-core",
        "version": "5.5.0",
        "filename": "pokemon-tcg-pocket-cards-core-5.5.0.tgz",
        "integrity": "sha512-example",
    }


def test_build_artifacts_accepts_object_pack_output(monkeypatch, tmp_path):
    staging = tmp_path / "staging"
    package = staging / "core"
    package.mkdir(parents=True)
    tarball_name = "pokemon-tcg-pocket-cards-core-1.2.3.tgz"
    tarball = package / tarball_name
    tarball.write_bytes(b"packed")
    output = json.dumps({tarball_name: {
        "name": "pokemon-tcg-pocket-cards-core",
        "version": "1.2.3",
        "filename": tarball_name,
        "integrity": integrity_of(tarball),
    }})
    monkeypatch.setattr("verify_package_artifacts._run", lambda *args, **kwargs: output)
    manifest = build_artifacts(staging, ["core"], "1.2.3", "abc", tmp_path / "out")
    assert manifest["packages"] == [{
        "shape": "core",
        "name": "pokemon-tcg-pocket-cards-core",
        "version": "1.2.3",
        "tarball": tarball_name,
        "integrity": integrity_of(tmp_path / "out" / tarball_name),
    }]


def test_parent_artifact_uses_manifest_relative_tarball_paths(tmp_path):
    parent = tmp_path / "parent"
    (parent / "data").mkdir(parents=True)
    (parent / "data" / "index.json").write_text("[]", encoding="utf-8")
    (parent / "package.json").write_text(json.dumps({
        "name": "pokemon-tcg-pocket-cards",
        "version": "1.2.3",
        "exports": {".": "./data/index.json", "./data/*": "./data/*"},
    }), encoding="utf-8")
    (parent / "LICENSE").write_text("licence", encoding="utf-8")
    (parent / "README.md").write_text("readme", encoding="utf-8")
    out = tmp_path / "artifacts"
    manifest = build_artifacts(tmp_path / "staging", [], "1.2.3", "abc", out,
                               parent_root=parent)
    assert manifest["packages"][0]["shape"] == "parent"
    assert not Path(manifest["packages"][0]["tarball"]).is_absolute()
    verify_manifest(out / "manifest.json", staging_root=tmp_path / "staging")


def artifact_path(out, package):
    return out / package["tarball"]



def test_build_artifacts_packs_the_enabled_shapes(artifacts):
    out, manifest, _ = artifacts
    names = {p["name"] for p in manifest["packages"]}
    assert names == {"pokemon-tcg-pocket-cards-core", "pokemon-tcg-pocket-cards-full"}
    for pkg in manifest["packages"]:
        assert artifact_path(out, pkg).is_file()
        assert pkg["integrity"].startswith("sha512-")
        assert pkg["version"] == "5.5.0+c1"
    assert manifest["version"] == "5.5.0+c1"
    assert manifest["commit"] == "abc123"


def test_verify_manifest_accepts_good_artifacts(artifacts):
    out, manifest, staged = artifacts
    verify_manifest(out / "manifest.json", staging_root=staged)


def _repacked_from(tarball, tmp_path, drop=None, mutate=None):
    """Rebuild a tarball from its own contents, optionally dropping a
    member or mutating a JSON payload. Returns the new tarball path."""
    extract = tmp_path / "extract"
    with tarfile.open(tarball) as tar:
        tar.extractall(extract, filter="data")
    package = extract / "package"
    if drop:
        (package / drop).unlink()
    if mutate:
        target = package / mutate
        data = json.loads(target.read_text(encoding="utf-8"))
        data[0]["name"] = "Tamperedmon"
        target.write_text(json.dumps(data), encoding="utf-8")
    new = tmp_path / "repacked.tgz"
    with tarfile.open(new, "w:gz") as tar:
        tar.add(package, arcname="package")
    return new


def test_verify_detects_a_missing_tar_member(artifacts, tmp_path):
    out, manifest, staged = artifacts
    manifest = json.loads(json.dumps(manifest))
    pkg = next(p for p in manifest["packages"] if p["shape"] == "core")
    pkg["tarball"] = str(_repacked_from(
        artifact_path(out, pkg), tmp_path, drop="LICENSE-MIT"))
    pkg["integrity"] = integrity_of(pkg["tarball"])
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(AssertionError, match="LICENSE-MIT"):
        verify_manifest(manifest_path, staging_root=staged)


def test_verify_detects_corrupt_payload_bytes(artifacts, tmp_path):
    out, manifest, staged = artifacts
    manifest = json.loads(json.dumps(manifest))
    pkg = next(p for p in manifest["packages"] if p["shape"] == "core")
    pkg["tarball"] = str(_repacked_from(
        artifact_path(out, pkg), tmp_path, mutate="data/v5/cards.core.min.json"))
    pkg["integrity"] = integrity_of(pkg["tarball"])
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(AssertionError, match="byte"):
        verify_manifest(manifest_path, staging_root=staged)


class FakeRunner:
    def __init__(self, view_results=None):
        self.calls = []
        self.view_results = view_results or {}

    def __call__(self, cmd, **kwargs):
        self.calls.append(cmd)
        if cmd[:2] == ["npm", "view"]:
            spec = cmd[2]
            if spec not in self.view_results:
                # npm exits 1 with E404 for an absent name@version
                raise subprocess.CalledProcessError(1, cmd, output="npm error code E404")
            value = self.view_results[spec]
            if value == "ERR":
                raise subprocess.CalledProcessError(1, cmd, output="npm error ECONNRESET")
            return value
        return ""

    def run(self, cmd, **kwargs):
        return self(cmd, **kwargs)


def integrity_of(path):
    digest = hashlib.sha512(Path(path).read_bytes()).digest()
    return "sha512-" + base64.b64encode(digest).decode()


def write_manifest(path, packages, version="5.5.0+c1", commit="abc123"):
    manifest = {"version": version, "commit": commit, "packages": packages}
    Path(path).write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


def two_package_manifest(tmp_path):
    packages = {
        "parent": ("pokemon-tcg-pocket-cards", "parent.tgz"),
        "core": ("pokemon-tcg-pocket-cards-core", "child.tgz"),
    }
    tarballs = {}
    for shape, (name, filename) in packages.items():
        source = tmp_path / f"{shape}-source"
        (source / "data").mkdir(parents=True)
        (source / "data" / "index.json").write_text("[]", encoding="utf-8")
        (source / "package.json").write_text(json.dumps({
            "name": name,
            "version": "5.5.0+c1",
            "exports": {".": "./data/index.json"},
        }), encoding="utf-8")
        (source / "LICENSE").write_text("licence", encoding="utf-8")
        if shape != "parent":
            (source / "LICENSE-MIT").write_text("mit", encoding="utf-8")
        (source / "README.md").write_text("readme", encoding="utf-8")
        tarball = tmp_path / filename
        with tarfile.open(tarball, "w:gz") as archive:
            archive.add(source, arcname="package")
        tarballs[shape] = tarball
    manifest = write_manifest(tmp_path / "manifest.json", [
        {"shape": "core", "name": packages["core"][0], "version": "5.5.0+c1",
         "tarball": str(tarballs["core"]), "integrity": integrity_of(tarballs["core"])},
        {"shape": "parent", "name": packages["parent"][0], "version": "5.5.0+c1",
         "tarball": str(tarballs["parent"]), "integrity": integrity_of(tarballs["parent"])},
    ])
    return manifest, tarballs["parent"], tarballs["core"]


def _repack_parent(tarball, tmp_path, mutate=None, drop=None, add=None):
    label = drop or add or mutate or "base"
    extract = tmp_path / f"parent-extract-{label.replace('/', '_')}"
    with tarfile.open(tarball) as archive:
        archive.extractall(extract, filter="data")
    package = extract / "package"
    if mutate:
        target = package / mutate
        target.write_text(target.read_text(encoding="utf-8") + "x", encoding="utf-8")
    if drop:
        (package / drop).unlink()
    if add:
        (package / add).write_text("extra", encoding="utf-8")
    rebuilt = tmp_path / "parent-rebuilt.tgz"
    with tarfile.open(rebuilt, "w:gz") as archive:
        archive.add(package, arcname="package")
    return rebuilt


def test_verify_parent_rejects_missing_extra_and_changed_members(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    source = tmp_path / "expected-parent-source"
    (source / "data").mkdir(parents=True)
    (source / "data" / "index.json").write_text("[]", encoding="utf-8")
    (source / "package.json").write_text(json.dumps({
        "name": "pokemon-tcg-pocket-cards", "version": "5.5.0+c1",
        "exports": {".": "./data/index.json"},
    }), encoding="utf-8")
    (source / "LICENSE").write_text("licence", encoding="utf-8")
    (source / "README.md").write_text("readme", encoding="utf-8")
    manifest_path = tmp_path / "manifest.json"
    for kwargs, message in [
        ({"drop": "README.md"}, "inventory"),
        ({"add": "extra.txt"}, "inventory"),
        ({"mutate": "data/index.json"}, "byte mismatch"),
    ]:
        altered = _repack_parent(parent, tmp_path, **kwargs)
        case = json.loads(json.dumps(manifest))
        entry = next(p for p in case["packages"] if p["shape"] == "parent")
        entry["tarball"] = str(altered)
        entry["integrity"] = integrity_of(altered)
        manifest_path.write_text(json.dumps(case), encoding="utf-8")
        with pytest.raises(AssertionError, match=message):
            verify_manifest(manifest_path, staging_root=None, parent_root=source)


def test_publisher_rejects_manifest_identity_mismatch(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    manifest["packages"][0]["name"] = "other-package"
    with pytest.raises(AssertionError, match="manifest name"):
        plan_from_manifest(manifest)


def _repack_child_with_metadata(tarball, tmp_path, name=None, version=None):
    extract = tmp_path / "child-extract"
    with tarfile.open(tarball) as archive:
        archive.extractall(extract, filter="data")
    metadata_path = extract / "package" / "package.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if name is not None:
        metadata["name"] = name
    if version is not None:
        metadata["version"] = version
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    rebuilt = tmp_path / "child-rebuilt.tgz"
    with tarfile.open(rebuilt, "w:gz") as archive:
        archive.add(extract / "package", arcname="package")
    return rebuilt


def test_publisher_rejects_embedded_child_identity_before_publish(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    for kwargs in [{"name": "other-package"}, {"version": "9.9.9"}]:
        altered = _repack_child_with_metadata(child, tmp_path, **kwargs)
        case = json.loads(json.dumps(manifest))
        entry = next(p for p in case["packages"] if p["shape"] == "core")
        entry["tarball"] = str(altered)
        entry["integrity"] = integrity_of(altered)
        runner = FakeRunner()
        with pytest.raises(AssertionError, match="embedded package"):
            PublishPlan(plan_from_manifest(case), runner=runner).run(execute=True)
        assert not any(command[:2] == ["npm", "publish"] for command in runner.calls)


def test_publisher_plans_parent_first_and_needs_execute(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    plan = plan_from_manifest(manifest)
    assert [p["name"] for p in plan.entries] == ["pokemon-tcg-pocket-cards", "pokemon-tcg-pocket-cards-core"]
    runner = FakeRunner()
    PublishPlan(plan, runner=runner).run(execute=False)
    assert not any("publish" in c for c in runner.calls)


def test_publisher_passes_an_explicit_dist_tag(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    runner = FakeRunner()
    PublishPlan(plan_from_manifest(manifest), runner=runner, tag="legacy-v1").run(execute=True)
    published = [c for c in runner.calls if c[:2] == ["npm", "publish"]]
    assert len(published) == 2
    assert all(c[c.index("--tag") + 1] == "legacy-v1" for c in published)


def test_publisher_defaults_to_the_latest_dist_tag(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    runner = FakeRunner()
    PublishPlan(plan_from_manifest(manifest), runner=runner).run(execute=True)
    published = [c for c in runner.calls if c[:2] == ["npm", "publish"]]
    assert published and all("--tag" not in c for c in published)


def test_publisher_publishes_missing_and_skips_matching_existing(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    runner = FakeRunner(view_results={"pokemon-tcg-pocket-cards-core@5.5.0+c1": integrity_of(child)})
    PublishPlan(plan_from_manifest(manifest), runner=runner).run(execute=True, recovery=True)
    published = [c for c in runner.calls if c[:2] == ["npm", "publish"]]
    assert len(published) == 1 and str(parent) in published[0] and str(child) not in published[0]


def test_publisher_preflights_all_registry_entries_before_publishing(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    runner = FakeRunner(view_results={"pokemon-tcg-pocket-cards-core@5.5.0+c1": "sha512-DIFFERENT"})
    with pytest.raises(AssertionError, match="integrity"):
        PublishPlan(plan_from_manifest(manifest), runner=runner).run(execute=True, recovery=True)
    published = [c for c in runner.calls if c[:2] == ["npm", "publish"]]
    assert not published


def test_publisher_rejects_blank_registry_integrity(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    runner = FakeRunner(view_results={"pokemon-tcg-pocket-cards@5.5.0+c1": ""})
    with pytest.raises(RuntimeError, match="empty integrity"):
        PublishPlan(plan_from_manifest(manifest), runner=runner).run(execute=True, recovery=True)
    published = [c for c in runner.calls if c[:2] == ["npm", "publish"]]
    assert not published


def test_publisher_aborts_on_registry_lookup_failure(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    runner = FakeRunner(view_results={"pokemon-tcg-pocket-cards@5.5.0+c1": "ERR"})
    with pytest.raises(RuntimeError, match="lookup"):
        PublishPlan(plan_from_manifest(manifest), runner=runner).run(execute=True, recovery=True)
    published = [c for c in runner.calls if c[:2] == ["npm", "publish"]]
    assert not published


def test_publisher_resolves_relative_tarballs_from_manifest_path(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.json"
    manifest["_path"] = str(manifest_path)
    runner = FakeRunner()
    PublishPlan(plan_from_manifest(manifest), manifest, runner=runner).run(execute=True)
    published = [c for c in runner.calls if c[:2] == ["npm", "publish"]]
    assert all(Path(command[2]) == path for command, path in zip(
        published, [parent, child]))


def test_publisher_stops_after_the_first_failure(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    calls = []

    def failing_runner(cmd, **kwargs):
        calls.append(cmd)
        if cmd[:2] == ["npm", "publish"] and str(parent) in cmd:
            raise subprocess.CalledProcessError(1, cmd)
        return ""

    manifest = write_manifest(tmp_path / "manifest.json", [
        {"shape": "parent", "name": "pokemon-tcg-pocket-cards", "version": "5.5.0+c1",
         "tarball": str(parent), "integrity": integrity_of(parent)},
        {"shape": "core", "name": "pokemon-tcg-pocket-cards-core", "version": "5.5.0+c1",
         "tarball": str(child), "integrity": integrity_of(child)},
    ])
    with pytest.raises(subprocess.CalledProcessError):
        PublishPlan(plan_from_manifest(manifest), runner=failing_runner).run(execute=True)
    published = [c for c in calls if c[:2] == ["npm", "publish"]]
    assert len(published) == 1 and str(parent) in published[0] and str(child) not in published[0]


def test_publisher_verifies_retained_integrity_before_publishing(tmp_path):
    manifest, parent, child = two_package_manifest(tmp_path)
    bad = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    bad["packages"][1]["integrity"] = "sha512-WRONG"
    runner = FakeRunner()
    with pytest.raises(AssertionError, match="integrity"):
        PublishPlan(plan_from_manifest(bad), runner=runner).run(execute=True)
    assert not any("publish" in c for c in runner.calls)
