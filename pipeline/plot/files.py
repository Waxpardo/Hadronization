"""Checked file access, digests and atomic writes for plot artifacts."""

import gzip
import hashlib
import io
import json
import os
import re
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def page_stem(token):
    """Accept a filename or a stem, never a path."""
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", token):
        raise ValueError("use an exact page filename or stem from plot list")
    return token[:-4] if token.endswith((".png", ".pdf")) else token


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True)


def sha_bytes(value):
    return hashlib.sha256(value).hexdigest()


def sha_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def exact_keys(value, expected, label):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ValueError("{} field set differs".format(label))


def regular_file(path, label):
    if path.is_symlink() or not path.is_file():
        raise ValueError("{} is not a regular file: {}".format(label, path))


def json_file(path, label="JSON input"):
    regular_file(path, label)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid JSON {}: {}".format(path, error)) from error


def reject_symlink_components(path, label):
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current /= part
        if os.path.lexists(str(current)) and current.is_symlink():
            raise ValueError("{} has a symlink component: {}".format(label, current))


def fsync_file(path):
    descriptor = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def fsync_directory(path):
    descriptor = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def atomic_json(path, value):
    payload = (canonical(value) + "\n").encode("ascii")
    with tempfile.NamedTemporaryFile(prefix="." + path.name + ".",
                                     dir=str(path.parent), delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.link(str(temporary), str(path))
        fsync_directory(path.parent)
    finally:
        if temporary.exists():
            temporary.unlink()


def write_payload(path, payload):
    with path.open("wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


def deterministic_gzip(payload):
    output = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=output,
                       compresslevel=9, mtime=0) as handle:
        handle.write(payload)
    return output.getvalue()


def verify_flat_fileset(directory, names, label):
    if (len(names) != len(set(names)) or any(
            not isinstance(name, str) or Path(name).name != name or
            name in {"", ".", ".."} for name in names)):
        raise ValueError(label + " filesystem set differs")
    entries = list(directory.iterdir())
    if (any(path.is_symlink() or not path.is_file() for path in entries) or
            {path.name for path in entries} != set(names)):
        raise ValueError(label + " filesystem set differs")


def relative_artifact_name(name):
    if (not isinstance(name, str) or not name or "\\" in name or
            Path(name).is_absolute() or Path(name).as_posix() != name or
            any(part in ("", ".", "..") for part in name.split("/"))):
        raise ValueError("unsafe artifact locator")
    return name


def verify_nested_fileset(directory, names, label):
    """Require exact regular files and their canonical parent directories."""
    reject_symlink_components(directory, label)
    if not directory.is_dir() or not isinstance(names, list):
        raise ValueError(label + " filesystem set differs")
    for name in names:
        relative_artifact_name(name)
    if len(names) != len(set(names)):
        raise ValueError(label + " has duplicate artifact locators")
    expected_dirs = {parent.as_posix() for name in names
                     for parent in Path(name).parents if parent != Path(".")}
    files, directories = set(), set()
    for path in directory.rglob("*"):
        if path.is_symlink():
            raise ValueError(label + " contains a symlink")
        name = path.relative_to(directory).as_posix()
        if path.is_file():
            files.add(name)
        elif path.is_dir():
            directories.add(name)
        else:
            raise ValueError(label + " contains a nonregular artifact")
    if files != set(names) or directories != expected_dirs:
        raise ValueError(label + " filesystem set differs")
