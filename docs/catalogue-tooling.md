# Catalogue extraction tooling

`scripts/catalogue_tools.py` is a single entry point for the reproducible steps that sit before any catalogue mapping: inventory a package container, assemble an Aladin extractor view, run the pinned extractor, and convert KVROM locale payloads to JSON. Every step writes a JSON manifest with input hashes, tool hashes and counts.

The tooling does not decode masterdata tables and does not build a card-to-game-identifier mapping. G4 remains open until real Pokémon and Trainer rows and the printed-card/native-ID relationship are demonstrated.

## What stays out of the repository

Package containers, APKs, key containers, decrypted assets and converted game text are inputs or derived game data. Keep them outside the checkout. The tool writes only to the paths you pass, and the commands below use an external workspace.

## Commands and measured results

Run from the repository root with inputs in an external workspace. Results come from the 1.8.1 package on 2026-12-11.

```bash
python scripts/catalogue_tools.py inventory \
    ../inputs/jp.pokemon.pokemontcgp_1.8.1-399771.apkm \
    --manifest ../reports/demo/inventory.json
```

Nine entries, `673,443,479` bytes, SHA-256 `c67afa3326764748b13c217474882b50607c98a2a36611e14cda5e794bce6069`, package `jp.pokemon.pokemontcgp`, version `1.8.1`, version code `399771`, 74 Android locales.

```bash
python scripts/catalogue_tools.py assemble \
    --data-dir ../inputs/base-data/assets/bin/Data \
    --assetpack ../inputs/container/split_bundledtree.apk \
    --src-cph ../decoded/assetripper-primary/Assets/Resources/src_cph_1001.bytes \
    --out ../decrypted/demo-input
```

`7,966` blobs (`571,148,968` bytes), one index (`1,360,040` bytes), key container `1,024` bytes with SHA-256 `ce345329279f3488af28eafdb4034dc380a588902ac28c0c009d3e14fe847dbf`, `165` Data entries.

```bash
python scripts/catalogue_tools.py run-aladump \
    --input ../decrypted/demo-input \
    --binary ../tools/aladump/build/aladump \
    --manifest ../reports/demo/aladump.json
```

Exit `0`, `7,966` output files, `571,148,968` bytes, extractor SHA-256 `dd7da8aa6c0f32da4ccf042be21257f93aebd3d615596608206c21c4c2ef68ab`.

```bash
python scripts/catalogue_tools.py convert-locales \
    --input ../decoded/locale/en_US \
    --binary ../tools/kvrom2json/build/kvrom2json \
    --out ../decoded/locale-json-demo
```

Six payloads: `Master` 11,896 entries, `Master_Attribute` 129, `UI` 3,685, `UI_Attribute` 53, `System` 14, `System_Attribute` 1. Converter SHA-256 `383c09d6cab04087f529b9405334cb33fe011e5bd8b4efe7d88bd386ef55cf93`. `Master.json` contains `CARD_NAME_654 = Ferroseed` and `CARD_NAME_655 = Ferrothorn`.

## Manifest shapes

`inventory` records the container hash, byte length, every zip entry with stored and raw sizes, and the package fields from `info.json`.

`assemble` records the Data file count, blob and index counts and sizes, and the key container hash. Hashes identify the key container; no key bytes are written to a manifest or log.

`run-aladump` records the extractor hash, exit code, expected blob count, the index total from the extractor log, skipped-blob count, output counts and the log path. It refuses a pre-existing output directory and fails when the log reports a skipped blob, when the index total differs from the input blob count, when the output count differs from the index total, or when completion is not reported. A failed run still writes its manifest.

`convert-locales` writes `ledger.json` beside the converted files, with one row per payload: input hash, exit code, entry count and output hash. Inputs with a `.json` suffix are skipped, and colliding output names are refused before anything is written. Each payload is staged with a `.bytes` suffix because the converter resolves its output path from the final dot in the full path, so an extensionless file under a dotted parent directory writes elsewhere.

## Safety checks

`assemble` validates the asset pack, its required entries and the path relationships before it removes anything. It refuses an output directory that contains an input or sits inside the Data directory, and a failed replacement leaves the previous result and every input untouched.

`run-aladump` refuses to run into an existing output directory, so stale files cannot be counted as fresh output. It cross-checks the extractor's own index total against the assembled blob count and the extracted file count.

`convert-locales` refuses two payloads that would write the same output name, so a ledger cannot record a hash that another conversion later overwrites.

## Tests

`tests/test_catalogue_tools.py` covers the manifest fields, refusal of non-zip containers, assembly validation and overlap refusal with prior results preserved, extractor success and failure plus skipped-blob and count mismatches, converter success and failure, colliding names, ledger hash consistency, `.bytes` staging, the dotted-directory output regression, JSON input skipping and the command-line exit codes. All fixtures are synthetic and built in `tmp_path`.

## Tool pins

- aladump `1abc309674158c9797009691af8670c3431fe825`, built with `make`
- kvrom2json `cedf696b63d40eca0e28dbb5567fd40d8523e5c7`, built with `make`
- AssetRipper 2.0.0, used for the `src_cph_1001` export and recorded in the external workspace

## G4 status

The localisation side is reproducible, but no card row or identity join has been decoded. No card rows or printed-card/native-ID join have been demonstrated through the inspected paths. Post-install resources remain a candidate input. This tooling does not change published card exports and does not close G4.
