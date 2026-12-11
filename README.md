# Mod Packager

[![checks](https://github.com/TheRevda/mod-packager/actions/workflows/ci.yml/badge.svg)](https://github.com/TheRevda/mod-packager/actions/workflows/ci.yml)

Check a small mod asset set, build a repeatable release archive, and check that its contents still match the release index.

The focus here is the unglamorous part of shipping content: missing files, broken dependency links, paths that only work on one machine, and releases whose contents are hard to identify afterward. This is a local command-line tool, not a game SDK integration.

## Try it

Use Python 3.11 or newer. No runtime packages are needed.

```console
python examples/create_sample.py
python -m modpack check .build/sample/mod.json
python -m modpack build .build/sample/mod.json dist/marsh-pack.zip
python -m modpack verify dist/marsh-pack.zip
```

The first command creates two original fixtures: a fictional creature JSON file and a short PCM audio pulse. The sample contains no extracted game assets.

`build` prints a SHA-256 digest for the complete archive. Build the same input twice and the bytes should match when using the same Python/zlib environment.

For an installed command, run `python -m pip install -e .`, then use `mod-packager` instead of `python -m modpack`.

## Manifest shape

```json
{
  "id": "marsh_pack",
  "version": "1.0.0",
  "assets": [
    {"id": "runner_data", "path": "assets/creature.json", "kind": "data", "depends_on": ["runner_step"]},
    {"id": "runner_step", "path": "assets/footstep.wav", "kind": "audio"}
  ]
}
```

Paths are relative to the manifest. `data` means UTF-8 JSON. `audio` means mono/stereo, 16-bit PCM WAV at 22050, 44100 or 48000 Hz. Other asset formats are deliberately outside the current version.

## Checks worth knowing about

- Missing files, duplicate IDs and case-insensitive path collisions are errors.
- Parent traversal, absolute paths, Windows device names and symlinks escaping the project root are rejected.
- Dependencies must exist and must not contain cycles.
- Data files must be valid JSON without non-finite constants. WAV headers and actual frame lengths are checked.
- Individual files are limited to 32 MiB; the package asset total is limited to 128 MiB.
- Verification checks the archive's listed files, sizes, hashes and format metadata without extracting files.
- An output path cannot overwrite a source asset or its manifest. Archive writes use a temporary file and replacement.

The generated index is named `package-index.json`. ZIP entries are sorted and use normalized permissions and the ZIP format's minimum timestamp, 1980-01-01. That timestamp is a reproducible-build convention, not a claim about when this project or its source files were created. Git history keeps actual commit dates.

## Tests

```console
python -m unittest discover -s tests -v
```

Tests include byte-for-byte rebuilds, path rejection, dependency cycles, malformed JSON/audio, modified archive contents, unlisted files and source-overwrite protection. The symlink test may skip on Windows accounts without symlink privileges. CI runs on Windows and Linux.

## Limits

Checksums detect changes relative to the supplied index. They are not signatures: someone who can replace both an asset and the index can make a new internally consistent archive. Reproducible compressed bytes are not guaranteed across different zlib versions. This tool neither uploads packages nor installs them into a game, and it is not an official Alderon product.

Developed with AI assistance. The sample data, tests and implementation are included so the behavior can be inspected and reproduced.
