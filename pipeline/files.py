"""Shared checkout paths and byte-level file readers for the analysis pipeline."""
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def unique_mapping(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key: " + key)
        result[key] = value
    return result


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_mapping)


def checkout_state(root=ROOT):
    """Report build readiness without blocking inspection of a source export."""
    if not (root / ".git").exists():
        return "source export"

    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(root), *args], stderr=subprocess.DEVNULL, text=True).strip()

    try:
        git("rev-parse", "--verify", "HEAD^{commit}")
        return "dirty" if git("status", "--porcelain") else "clean"
    except (OSError, subprocess.CalledProcessError):
        return "unavailable"
