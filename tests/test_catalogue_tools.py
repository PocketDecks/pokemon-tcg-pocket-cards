"""Unit tests for the catalogue extraction tooling."""
import json
import zipfile

import pytest

from catalogue_tools import (
    CatalogueError,
    assemble,
    convert_locales,
    inventory,
    main,
    run_aladump,
)

INFO = {
    "apkm_version": 5,
    "release_version": "1.8.1",
    "versioncode": "399771",
    "pname": "jp.pokemon.pokemontcgp",
    "languages": ["en", "ja"],
    "arches": ["arm64-v8a"],
}


def write_container(path, with_assetpack=True):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("info.json", json.dumps(INFO))
        archive.writestr("base.apk", b"base-bytes")
        if with_assetpack:
            archive.writestr("split_bundledtree.apk", b"split-bytes")
        archive.writestr("META-INF/MANIFEST.MF", b"manifest")


def write_assetpack(path, with_blob=True, with_index=True):
    with zipfile.ZipFile(path, "w") as archive:
        if with_blob:
            archive.writestr("assets/assetpack/blob/00/aa.aladin", b"blob-one")
            archive.writestr("assets/assetpack/blob/00/ab.aladin", b"blob-two")
        if with_index:
            archive.writestr("assets/assetpack/index/31/ii.aladin", b"index-one")


def write_tool(path, body):
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


SUCCESSFUL_EXTRACTOR = """#!/bin/sh
mkdir -p "$1/output"
printf 'payload' > "$1/output/asset.bin"
echo "Extraction complete"
"""

FAILING_EXTRACTOR = """#!/bin/sh
echo "boom" >&2
exit 3
"""

SUCCESSFUL_CONVERTER = """#!/bin/sh
python3 - "$1" <<'PY'
import json
import sys
from pathlib import Path

source = Path(sys.argv[1])
target = source.with_suffix(".json")
target.write_text(json.dumps([{"key": "one"}, {"key": "two"}]))
print("Created", target)
PY
"""

FAILING_CONVERTER = """#!/bin/sh
echo "bad payload" >&2
exit 4
"""


class TestInventory:
    def test_records_entries_and_package_metadata(self, tmp_path):
        container = tmp_path / "bundle.apkm"
        write_container(container)
        manifest = inventory(container, tmp_path / "inventory.json")
        assert manifest["bytes"] == container.stat().st_size
        assert len(manifest["sha256"]) == 64
        assert [row["name"] for row in manifest["entries"]] == [
            "info.json", "base.apk", "split_bundledtree.apk", "META-INF/MANIFEST.MF"]
        assert manifest["package"] == "jp.pokemon.pokemontcgp"
        assert manifest["version"] == "1.8.1"
        assert manifest["version_code"] == "399771"
        assert manifest["locales"] == 2
        saved = json.loads((tmp_path / "inventory.json").read_text())
        assert saved == manifest

    def test_refuses_a_file_that_is_not_a_zip(self, tmp_path):
        challenge = tmp_path / "challenge.html"
        challenge.write_text("<html>blocked</html>")
        with pytest.raises(CatalogueError, match="not a zip container"):
            inventory(challenge, tmp_path / "inventory.json")

    def test_refuses_a_missing_container(self, tmp_path):
        with pytest.raises(CatalogueError, match="container not found"):
            inventory(tmp_path / "absent.apkm", tmp_path / "inventory.json")


class TestAssemble:
    def fixture_inputs(self, tmp_path):
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        (data_dir / "globalgamemanagers").write_bytes(b"data")
        assetpack = tmp_path / "split.apk"
        write_assetpack(assetpack)
        src_cph = tmp_path / "src_cph_1001.bytes"
        src_cph.write_bytes(b"key-container")
        return data_dir, assetpack, src_cph

    def test_builds_the_extractor_view(self, tmp_path):
        data_dir, assetpack, src_cph = self.fixture_inputs(tmp_path)
        out = tmp_path / "view"
        manifest = assemble(data_dir, assetpack, src_cph, out)
        assert (out / "src_cph_1001").read_bytes() == b"key-container"
        assert (out / "blob" / "00" / "aa.aladin").read_bytes() == b"blob-one"
        assert (out / "index" / "31" / "ii.aladin").read_bytes() == b"index-one"
        assert not (out / "assets").exists()
        assert manifest["blob_files"] == 2
        assert manifest["index_files"] == 1
        assert manifest["data_files"] == 1

    def test_refuses_an_assetpack_without_blob_data(self, tmp_path):
        data_dir, _, src_cph = self.fixture_inputs(tmp_path)
        assetpack = tmp_path / "empty.apk"
        write_assetpack(assetpack, with_blob=False)
        with pytest.raises(CatalogueError, match="no assets/assetpack/blob/"):
            assemble(data_dir, assetpack, src_cph, tmp_path / "view")

    def test_refuses_a_non_empty_output(self, tmp_path):
        data_dir, assetpack, src_cph = self.fixture_inputs(tmp_path)
        out = tmp_path / "view"
        out.mkdir()
        (out / "stale").write_text("old")
        with pytest.raises(CatalogueError, match="not empty"):
            assemble(data_dir, assetpack, src_cph, out)

    def test_force_replaces_a_non_empty_output(self, tmp_path):
        data_dir, assetpack, src_cph = self.fixture_inputs(tmp_path)
        out = tmp_path / "view"
        out.mkdir()
        (out / "stale").write_text("old")
        manifest = assemble(data_dir, assetpack, src_cph, out, force=True)
        assert manifest["blob_files"] == 2
        assert not (out / "stale").exists()


class TestRunAladump:
    def fixture_input(self, tmp_path):
        view = tmp_path / "view"
        view.mkdir()
        (view / "src_cph_1001").write_bytes(b"key-container")
        return view

    def test_records_a_successful_run(self, tmp_path):
        view = self.fixture_input(tmp_path)
        binary = write_tool(tmp_path / "aladump", SUCCESSFUL_EXTRACTOR)
        manifest = run_aladump(view, binary, tmp_path / "extract.json")
        assert manifest["exit_code"] == 0
        assert manifest["output_files"] == 1
        assert manifest["output_bytes"] == len(b"payload")
        assert "Extraction complete" in (tmp_path / "extract.log").read_text()

    def test_records_a_failed_run_and_raises(self, tmp_path):
        view = self.fixture_input(tmp_path)
        binary = write_tool(tmp_path / "aladump", FAILING_EXTRACTOR)
        with pytest.raises(CatalogueError, match="exited 3"):
            run_aladump(view, binary, tmp_path / "extract.json")
        manifest = json.loads((tmp_path / "extract.json").read_text())
        assert manifest["exit_code"] == 3
        assert "boom" in (tmp_path / "extract.log").read_text()

    def test_refuses_a_view_without_the_key_container(self, tmp_path):
        view = tmp_path / "view"
        view.mkdir()
        binary = write_tool(tmp_path / "aladump", SUCCESSFUL_EXTRACTOR)
        with pytest.raises(CatalogueError, match="no src_cph_1001"):
            run_aladump(view, binary, tmp_path / "extract.json")

    def test_refuses_a_missing_extractor(self, tmp_path):
        view = self.fixture_input(tmp_path)
        with pytest.raises(CatalogueError, match="extractor not found"):
            run_aladump(view, tmp_path / "absent", tmp_path / "extract.json")


class TestConvertLocales:
    def fixture_inputs(self, tmp_path):
        source = tmp_path / "locale"
        source.mkdir()
        (source / "Master").write_bytes(b"kvrom-master")
        (source / "UI").write_bytes(b"kvrom-ui")
        return source

    def test_converts_and_records_a_ledger(self, tmp_path):
        source = self.fixture_inputs(tmp_path)
        binary = write_tool(tmp_path / "kvrom2json", SUCCESSFUL_CONVERTER)
        out = tmp_path / "json"
        ledger = convert_locales(source, binary, out)
        assert [row["status"] for row in ledger] == ["ok", "ok"]
        assert [row["entries"] for row in ledger] == [2, 2]
        assert (out / "Master.json").is_file()
        assert (out / "UI.json").is_file()
        saved = json.loads((out / "ledger.json").read_text())
        assert len(saved["rows"]) == 2

    def test_output_stays_inside_a_dotted_output_directory(self, tmp_path):
        source = self.fixture_inputs(tmp_path)
        binary = write_tool(tmp_path / "kvrom2json", SUCCESSFUL_CONVERTER)
        out = tmp_path / "json.with.dots"
        convert_locales(source, binary, out)
        assert (out / "Master.json").is_file()
        assert not (tmp_path / "json.json").exists()

    def test_records_a_failed_conversion_and_raises(self, tmp_path):
        source = self.fixture_inputs(tmp_path)
        binary = write_tool(tmp_path / "kvrom2json", FAILING_CONVERTER)
        out = tmp_path / "json"
        with pytest.raises(CatalogueError, match="UI, Master|Master, UI"):
            convert_locales(source, binary, out)
        saved = json.loads((out / "ledger.json").read_text())
        assert [row["status"] for row in saved["rows"]] == ["error", "error"]

    def test_ignores_json_files_in_the_input_directory(self, tmp_path):
        source = self.fixture_inputs(tmp_path)
        (source / "Master.json").write_text("{}")
        binary = write_tool(tmp_path / "kvrom2json", SUCCESSFUL_CONVERTER)
        ledger = convert_locales(source, binary, tmp_path / "json")
        assert [row["input"] for row in ledger] == ["Master", "UI"]

    def test_accepts_a_relative_converter_path(self, tmp_path, monkeypatch):
        source = self.fixture_inputs(tmp_path)
        write_tool(tmp_path / "kvrom2json", SUCCESSFUL_CONVERTER)
        monkeypatch.chdir(tmp_path)
        ledger = convert_locales("locale", "kvrom2json", "json")
        assert [row["status"] for row in ledger] == ["ok", "ok"]

    def test_refuses_a_missing_converter(self, tmp_path):
        source = self.fixture_inputs(tmp_path)
        with pytest.raises(CatalogueError, match="converter not found"):
            convert_locales(source, tmp_path / "absent", tmp_path / "json")


class TestCommandLine:
    def test_inventory_command_returns_zero(self, tmp_path, capsys):
        container = tmp_path / "bundle.apkm"
        write_container(container)
        code = main(["inventory", str(container), "--manifest", str(tmp_path / "m.json")])
        assert code == 0
        assert "4 entries" in capsys.readouterr().out

    def test_a_bad_input_returns_two(self, tmp_path, capsys):
        bad = tmp_path / "bad.apkm"
        bad.write_text("not a zip")
        code = main(["inventory", str(bad), "--manifest", str(tmp_path / "m.json")])
        assert code == 2
        assert "not a zip container" in capsys.readouterr().err
