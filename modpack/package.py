import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile
import wave
import zipfile

MAX_FILE = 32 * 1024 * 1024
MAX_TOTAL = 128 * 1024 * 1024
IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]{1,47}$")
VERSION = re.compile(r"^\d+\.\d+\.\d+$")
INDEX = "package-index.json"


class PackageError(ValueError):
    pass


def safe_name(name):
    if not isinstance(name, str) or not name or any(char in name for char in '\\:<>|?*'):
        raise PackageError(f"Invalid asset path: {name!r}")
    if any(part in ("", ".", "..") for part in name.split("/")) or PurePosixPath(name).is_absolute():
        raise PackageError(f"Asset path must be a normal relative path: {name}")
    if name.casefold() == INDEX:
        raise PackageError(f"{INDEX} is reserved for the generated index")
    devices = {'con', 'prn', 'aux', 'nul'} | {f'{prefix}{i}' for prefix in ('com', 'lpt') for i in range(1, 10)}
    if any(part.endswith((' ', '.')) or part.split('.')[0].casefold() in devices for part in name.split('/')):
        raise PackageError(f"Asset path is not portable to Windows: {name}")
    return name


def identifier(value, field):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise PackageError(f"{field}: expected a lowercase identifier (2–48 characters)")


def metadata(kind, data, path):
    try:
        if kind == "data":
            def reject_constant(value):
                raise ValueError(f"Non-finite JSON value: {value}")
            json.loads(data.decode("utf-8"), parse_constant=reject_constant)
            return {"format": "json"}
        if kind == "audio":
            with wave.open(io.BytesIO(data), "rb") as wav:
                if wav.getnchannels() not in (1, 2) or wav.getsampwidth() != 2 or wav.getframerate() not in (22050, 44100, 48000):
                    raise ValueError("use mono/stereo 16-bit PCM at 22050, 44100 or 48000 Hz")
                expected = wav.getnframes() * wav.getnchannels() * wav.getsampwidth()
                if expected == 0 or len(wav.readframes(wav.getnframes())) != expected:
                    raise ValueError("empty or truncated audio frames")
                return {"format": "wav", "sample_rate": wav.getframerate(), "channels": wav.getnchannels(), "frames": wav.getnframes()}
        raise PackageError(f"{path}: unsupported kind {kind!r}; use data or audio")
    except (ValueError, UnicodeError, wave.Error, EOFError) as error:
        raise PackageError(f"{path}: {error}") from error


def load(manifest):
    manifest = Path(manifest).resolve()
    try:
        raw = json.loads(manifest.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError) as error:
        raise PackageError(f"Invalid manifest JSON: {error}") from error
    if not isinstance(raw, dict):
        raise PackageError("Manifest must be an object")
    identifier(raw.get("id"), "id")
    if not isinstance(raw.get("version"), str) or not VERSION.fullmatch(raw["version"]):
        raise PackageError("version: expected MAJOR.MINOR.PATCH")
    assets = raw.get("assets")
    if not isinstance(assets, list) or not 1 <= len(assets) <= 512:
        raise PackageError("assets: expected 1–512 entries")
    ids, paths, result = set(), set(), []
    total = 0
    for asset in assets:
        if not isinstance(asset, dict):
            raise PackageError("Each asset must be an object")
        key = asset.get("id")
        identifier(key, "asset.id")
        name = safe_name(asset.get("path"))
        if key in ids or name.casefold() in paths:
            raise PackageError(f"Duplicate asset ID or case-insensitive path: {key} / {name}")
        ids.add(key); paths.add(name.casefold())
        source = (manifest.parent / name).resolve()
        if not source.is_relative_to(manifest.parent):
            raise PackageError(f"Asset escapes the project root: {name}")
        if source == manifest or not source.is_file():
            raise PackageError(f"Asset is missing or points at the manifest: {name}")
        if source.stat().st_size > MAX_FILE:
            raise PackageError(f"Asset exceeds {MAX_FILE} bytes: {name}")
        data = source.read_bytes()
        total += len(data)
        if len(data) > MAX_FILE or total > MAX_TOTAL:
            raise PackageError("Package exceeds size limits")
        dependencies = asset.get("depends_on", [])
        if not isinstance(dependencies, list) or not all(isinstance(value, str) for value in dependencies):
            raise PackageError(f"{key}.depends_on: expected a list of asset IDs")
        result.append({"id": key, "path": name, "kind": asset.get("kind"), "depends_on": dependencies,
                       "metadata": metadata(asset.get("kind"), data, name), "sha256": hashlib.sha256(data).hexdigest(),
                       "size": len(data), "data": data})
    by_id = {asset["id"]: asset for asset in result}
    active, complete = set(), set()

    def visit(key):
        if key in active:
            raise PackageError(f"Dependency cycle at {key}")
        if key in complete:
            return
        active.add(key)
        for dependency in by_id[key]["depends_on"]:
            if dependency not in by_id:
                raise PackageError(f"{key}: missing dependency {dependency}")
            visit(dependency)
        active.remove(key); complete.add(key)

    for key in by_id:
        visit(key)
    return {"id": raw["id"], "version": raw["version"], "assets": sorted(result, key=lambda asset: asset["path"])}, manifest


def build(manifest, output):
    pack, manifest_path = load(manifest)
    output = Path(output).resolve()
    sources = {(manifest_path.parent / asset["path"]).resolve() for asset in pack["assets"]}
    if output == manifest_path or output in sources:
        raise PackageError("Output would overwrite a source asset or manifest")
    index = {"format": 1, "id": pack["id"], "version": pack["version"],
             "assets": [{key: value for key, value in asset.items() if key != "data"} for asset in pack["assets"]]}
    entries = {asset["path"]: asset["data"] for asset in pack["assets"]}
    entries[INDEX] = (json.dumps(index, sort_keys=True, indent=2) + "\n").encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".tmp", delete=False) as stream:
            temp = Path(stream.name)
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name, data in sorted(entries.items()):
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        temp.replace(output)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()
    return {"archive": str(output), "assets": len(pack["assets"]), "sha256": hashlib.sha256(output.read_bytes()).hexdigest()}


def verify(path):
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            if len(names) != len(set(name.casefold() for name in names)):
                raise PackageError("Duplicate ZIP entry")
            if sum(info.file_size for info in infos) > MAX_TOTAL + 1024 * 1024:
                raise PackageError("Archive exceeds expanded size limit")
            for name in names:
                if name != INDEX:
                    safe_name(name)
            if any(stat.S_ISLNK(info.external_attr >> 16) for info in infos):
                raise PackageError("Symbolic-link ZIP entries are not supported")
            if archive.getinfo(INDEX).file_size > 1024 * 1024:
                raise PackageError("Index is too large")
            index = json.loads(archive.read(INDEX))
            if not isinstance(index, dict) or index.get("format") != 1 or not isinstance(index.get("assets"), list) or not 1 <= len(index['assets']) <= 512:
                raise PackageError("Unsupported package index")
            identifier(index.get('id'), 'index.id')
            if not isinstance(index.get('version'), str) or not VERSION.fullmatch(index['version']):
                raise PackageError('Invalid version in package index')
            expected = {INDEX}
            indexed_ids = {}
            for asset in index["assets"]:
                if not isinstance(asset, dict):
                    raise PackageError("Invalid asset index entry")
                name = safe_name(asset.get("path"))
                identifier(asset.get('id'), 'asset.id')
                if asset['id'] in indexed_ids:
                    raise PackageError('Duplicate asset ID in index')
                dependencies = asset.get('depends_on')
                if not isinstance(dependencies, list) or not all(isinstance(value, str) for value in dependencies):
                    raise PackageError('Invalid dependencies in index')
                indexed_ids[asset['id']] = dependencies
                if name in expected:
                    raise PackageError("Repeated path in index")
                expected.add(name)
                if archive.getinfo(name).file_size > MAX_FILE:
                    raise PackageError("Asset exceeds size limit")
                data = archive.read(name)
                if len(data) != asset.get("size") or hashlib.sha256(data).hexdigest() != asset.get("sha256"):
                    raise PackageError(f"Checksum or size mismatch: {name}")
                if metadata(asset.get("kind"), data, name) != asset.get("metadata"):
                    raise PackageError(f"Metadata mismatch: {name}")
            if set(names) != expected:
                raise PackageError("Archive contains missing or unlisted files")
            active, complete = set(), set()
            def visit(key):
                if key not in indexed_ids:
                    raise PackageError(f'Missing indexed dependency: {key}')
                if key in active:
                    raise PackageError(f'Indexed dependency cycle: {key}')
                if key in complete:
                    return
                active.add(key)
                for dependency in indexed_ids[key]:
                    visit(dependency)
                active.remove(key); complete.add(key)
            for key in indexed_ids:
                visit(key)
            return {"id": index.get("id"), "version": index.get("version"), "assets": len(index["assets"]), "verified": True}
    except (zipfile.BadZipFile, KeyError, TypeError, ValueError, RuntimeError, UnicodeError) as error:
        if isinstance(error, PackageError):
            raise
        raise PackageError(f"Invalid package: {error}") from error
