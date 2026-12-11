# Copyright (C) 2026 Leonid Dalin <infoLeonid@protonmail.com>
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
"""Reproducible tooling for the independent catalogue extraction steps.

The module covers four steps and writes a manifest for each: inventory a
package container, assemble an Aladin extractor view, run the pinned
extractor, and convert KVROM locale payloads to JSON. It never stores key
material and never writes into the repository tree unless the caller asks
for an output path inside it.
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

SCHEMA_VERSION = 1
READ_CHUNK = 1 << 20
ASSETPACK_PARTS = ("blob", "index")


class CatalogueError(RuntimeError):
    """Raised when an input, tool or output fails a checked precondition."""


def sha256_file(path):
    """Return the hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(READ_CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def _write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _count_files(path):
    files = [item for item in Path(path).rglob("*") if item.is_file()]
    return len(files), sum(item.stat().st_size for item in files)


def inventory(container, manifest_path):
    """Inventory a zip-based package container and write a manifest."""
    container = Path(container)
    if not container.is_file():
        raise CatalogueError(f"container not found: {container}")
    if not zipfile.is_zipfile(container):
        raise CatalogueError(f"not a zip container: {container}")
    with zipfile.ZipFile(container) as archive:
        rows = [
            {
                "name": info.filename,
                "method": info.compress_type,
                "stored_bytes": info.compress_size,
                "raw_bytes": info.file_size,
            }
            for info in archive.infolist()
        ]
        info = {}
        if "info.json" in archive.namelist():
            info = json.loads(archive.read("info.json"))
    manifest = {
        "schema": SCHEMA_VERSION,
        "step": "inventory",
        "container": str(container),
        "bytes": container.stat().st_size,
        "sha256": sha256_file(container),
        "entries": rows,
        "package": info.get("pname"),
        "version": info.get("release_version"),
        "version_code": info.get("versioncode"),
        "locales": len(info.get("languages") or []),
        "arches": info.get("arches"),
    }
    _write_json(manifest_path, manifest)
    return manifest


def assemble(data_dir, assetpack, src_cph, out_dir, force=False):
    """Assemble the extractor input view from a package split and key asset."""
    data_dir = Path(data_dir).resolve()
    assetpack = Path(assetpack).resolve()
    src_cph = Path(src_cph).resolve()
    out_dir = Path(out_dir).resolve()
    if not data_dir.is_dir():
        raise CatalogueError(f"data directory not found: {data_dir}")
    if not assetpack.is_file():
        raise CatalogueError(f"asset pack not found: {assetpack}")
    if not src_cph.is_file():
        raise CatalogueError(f"key container not found: {src_cph}")
    for label, path in (("data directory", data_dir), ("asset pack", assetpack), ("key container", src_cph)):
        if path.is_relative_to(out_dir):
            raise CatalogueError(f"output directory contains the {label}: {out_dir}")
    if out_dir.is_relative_to(data_dir):
        raise CatalogueError(f"output directory is inside the data directory: {out_dir}")
    if not zipfile.is_zipfile(assetpack):
        raise CatalogueError(f"asset pack is not a zip container: {assetpack}")
    with zipfile.ZipFile(assetpack) as archive:
        names = archive.namelist()
        for part in ASSETPACK_PARTS:
            prefix = f"assets/assetpack/{part}/"
            if not any(name.startswith(prefix) for name in names):
                raise CatalogueError(f"asset pack has no {prefix}")
    if out_dir.exists() and any(out_dir.iterdir()):
        if not force:
            raise CatalogueError(f"output directory is not empty: {out_dir}")
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(assetpack) as archive:
        for name in archive.namelist():
            if name.startswith("assets/assetpack/"):
                archive.extract(name, out_dir)
    pack_root = out_dir / "assets" / "assetpack"
    for part in ASSETPACK_PARTS:
        shutil.move(str(pack_root / part), str(out_dir / part))
    shutil.rmtree(out_dir / "assets")
    shutil.copyfile(src_cph, out_dir / "src_cph_1001")
    data_files, data_bytes = _count_files(data_dir)
    blob_files, blob_bytes = _count_files(out_dir / "blob")
    index_files, index_bytes = _count_files(out_dir / "index")
    manifest = {
        "schema": SCHEMA_VERSION,
        "step": "assemble",
        "data_dir": str(data_dir),
        "data_files": data_files,
        "data_bytes": data_bytes,
        "assetpack": str(assetpack),
        "assetpack_sha256": sha256_file(assetpack),
        "key_container_source": str(src_cph),
        "key_container_sha256": sha256_file(src_cph),
        "key_container_bytes": (out_dir / "src_cph_1001").stat().st_size,
        "blob_files": blob_files,
        "blob_bytes": blob_bytes,
        "index_files": index_files,
        "index_bytes": index_bytes,
        "output": str(out_dir),
    }
    _write_json(out_dir / "assembly.json", manifest)
    return manifest


def run_aladump(input_dir, binary, manifest_path):
    """Run the pinned extractor against an assembled input view."""
    input_dir = Path(input_dir).resolve()
    binary = Path(binary).resolve()
    if not input_dir.is_dir():
        raise CatalogueError(f"input directory not found: {input_dir}")
    if not (input_dir / "src_cph_1001").is_file():
        raise CatalogueError(f"input view has no src_cph_1001: {input_dir}")
    blob_dir = input_dir / "blob"
    if not blob_dir.is_dir():
        raise CatalogueError(f"input view has no blob directory: {input_dir}")
    expected_blobs = sum(1 for item in blob_dir.rglob("*") if item.is_file())
    if expected_blobs == 0:
        raise CatalogueError(f"input view has no blobs: {blob_dir}")
    if not binary.is_file():
        raise CatalogueError(f"extractor not found: {binary}")
    output = input_dir / "output"
    if output.exists() and any(output.iterdir()):
        raise CatalogueError(f"output directory already has content: {output}")
    manifest_path = Path(manifest_path)
    log_path = manifest_path.with_suffix(".log")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [str(binary), str(input_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    log = (completed.stdout or "") + (completed.stderr or "")
    log_path.write_text(log, encoding="utf-8")
    files, total_bytes = _count_files(output) if output.is_dir() else (0, 0)
    total_match = re.search(r"Total index entries: (\d+)", log)
    reported_total = int(total_match.group(1)) if total_match else None
    skipped = log.count("skipping (not found)")
    complete = "Extraction complete" in log
    manifest = {
        "schema": SCHEMA_VERSION,
        "step": "extract",
        "input": str(input_dir),
        "binary": str(binary),
        "binary_sha256": sha256_file(binary),
        "exit_code": completed.returncode,
        "expected_blobs": expected_blobs,
        "reported_total": reported_total,
        "skipped_blobs": skipped,
        "complete": complete,
        "output": str(output),
        "output_files": files,
        "output_bytes": total_bytes,
        "log": str(log_path),
    }
    _write_json(manifest_path, manifest)
    if completed.returncode != 0:
        raise CatalogueError(f"extractor exited {completed.returncode}; see {log_path}")
    if skipped:
        raise CatalogueError(f"extractor skipped {skipped} missing blobs; see {log_path}")
    if reported_total is None:
        raise CatalogueError(f"extractor did not report an index total; see {log_path}")
    if reported_total != expected_blobs:
        raise CatalogueError(
            f"index total {reported_total} does not match {expected_blobs} blobs; see {log_path}")
    if files != reported_total:
        raise CatalogueError(
            f"extracted {files} files for {reported_total} index entries; see {log_path}")
    if not complete:
        raise CatalogueError(f"extractor did not report completion; see {log_path}")
    return manifest


def convert_locales(input_dir, binary, out_dir):
    """Convert KVROM payloads to JSON with the pinned converter."""
    input_dir = Path(input_dir)
    binary = Path(binary)
    if not input_dir.is_dir():
        raise CatalogueError(f"locale input directory not found: {input_dir}")
    if not binary.is_file():
        raise CatalogueError(f"converter not found: {binary}")
    input_dir = input_dir.resolve()
    binary = binary.resolve()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sources = sorted(
        item
        for item in input_dir.iterdir()
        if item.is_file() and item.suffix.lower() != ".json"
    )
    targets = {}
    collisions = []
    for source in sources:
        target = f"{source.stem}.json"
        if target in targets:
            collisions.append(f"{targets[target]} and {source.name}")
        targets[target] = source.name
    if collisions:
        raise CatalogueError("locale names collide: " + "; ".join(sorted(set(collisions))))
    ledger = []
    failures = []
    with tempfile.TemporaryDirectory(prefix="kvrom-") as staging:
        staging = Path(staging)
        for source in sources:
            staged = staging / f"{source.name}.bytes"
            shutil.copyfile(source, staged)
            completed = subprocess.run(
                [str(binary), str(staged)],
                capture_output=True,
                text=True,
                cwd=staging,
                check=False,
            )
            produced = staged.with_suffix(".json")
            row = {
                "input": source.name,
                "input_sha256": sha256_file(source),
                "exit_code": completed.returncode,
            }
            if completed.returncode == 0 and produced.is_file():
                payload = json.loads(produced.read_text(encoding="utf-8"))
                target = out_dir / f"{source.stem}.json"
                shutil.copyfile(produced, target)
                row.update({
                    "status": "ok",
                    "entries": len(payload),
                    "output": target.name,
                    "output_sha256": sha256_file(target),
                })
            else:
                row.update({"status": "error", "stderr": (completed.stderr or "")[:400]})
                failures.append(source.name)
            ledger.append(row)
    ledger_path = out_dir / "ledger.json"
    _write_json(ledger_path, {
        "schema": SCHEMA_VERSION,
        "step": "convert-locales",
        "binary_sha256": sha256_file(binary),
        "rows": ledger,
    })
    if failures:
        raise CatalogueError(f"converter failed for: {', '.join(sorted(failures))}")
    return ledger


def _build_parser():
    parser = argparse.ArgumentParser(prog="catalogue_tools")
    subparsers = parser.add_subparsers(dest="command", required=True)

    inventory_parser = subparsers.add_parser("inventory", help="inventory a package container")
    inventory_parser.add_argument("container")
    inventory_parser.add_argument("--manifest", required=True)

    assemble_parser = subparsers.add_parser("assemble", help="assemble the extractor input view")
    assemble_parser.add_argument("--data-dir", required=True)
    assemble_parser.add_argument("--assetpack", required=True)
    assemble_parser.add_argument("--src-cph", required=True)
    assemble_parser.add_argument("--out", required=True)
    assemble_parser.add_argument("--force", action="store_true")

    extract_parser = subparsers.add_parser("run-aladump", help="run the pinned extractor")
    extract_parser.add_argument("--input", required=True)
    extract_parser.add_argument("--binary", required=True)
    extract_parser.add_argument("--manifest", required=True)

    locale_parser = subparsers.add_parser("convert-locales", help="convert KVROM payloads")
    locale_parser.add_argument("--input", required=True)
    locale_parser.add_argument("--binary", required=True)
    locale_parser.add_argument("--out", required=True)
    return parser


def main(argv=None):
    """Run one tooling step and return a process exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "inventory":
            manifest = inventory(args.container, args.manifest)
            print(f"inventory: {len(manifest['entries'])} entries, {manifest['sha256']}")
        elif args.command == "assemble":
            manifest = assemble(args.data_dir, args.assetpack, args.src_cph, args.out, args.force)
            print(f"assemble: {manifest['blob_files']} blobs, {manifest['index_files']} indices")
        elif args.command == "run-aladump":
            manifest = run_aladump(args.input, args.binary, args.manifest)
            print(f"extract: exit {manifest['exit_code']}, {manifest['output_files']} files")
        elif args.command == "convert-locales":
            ledger = convert_locales(args.input, args.binary, args.out)
            print(f"convert-locales: {len(ledger)} payloads")
    except CatalogueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
