"""Build and check the ROOT renderer, its drawing protocol and canvas archive."""

import fcntl
import hashlib
import importlib.util
import math
import os
import re
import shlex
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .files import (
    ROOT, atomic_json, canonical, fsync_directory, fsync_file, json_file,
    reject_symlink_components, sha_bytes, sha_file, write_payload,
)


DRAWING_SCHEMA = "hadronization_plot_drawing_plan_v10"
CANVAS_NAME = "canvases.root"
RECORD_NAME = "drawing-record.tsv.gz"


RENDERER_SOURCE = "pipeline/plot/render.cpp"
RENDERER_WORK = "bin"


def load_module(name, path):
    specification = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def runtime_module():
    return load_module("hadronization_plot_runtime_contract",
                       ROOT / "pipeline/generate/runtime.py")


@contextmanager
def build_lock(path):
    """Serialize one reproducible cache key across cooperating processes."""
    descriptor = os.open(str(path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def cached_build(binary, receipt, identity):
    if not binary.is_file() or not receipt.is_file():
        return None
    try:
        current = json_file(receipt, "plot build receipt")
    except ValueError:
        return None
    if (current.get("build_identity") == identity and
            current.get("binary_sha256") == sha_file(binary)):
        return current
    return None


def command_tokens(command, argument, environment):
    completed = subprocess.run([command, argument], env=environment, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if completed.returncode or completed.stderr.strip():
        raise ValueError("ROOT configuration failed: {}".format(
            completed.stderr.strip() or completed.stdout.strip()))
    return shlex.split(completed.stdout.strip())


def build_renderer(work_root):
    """Build the presentation-only renderer in the existing private cache."""
    runtime = runtime_module().resolve(require_root=True, root_only=True)
    environment = os.environ.copy()
    environment.update(runtime["environment"])
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    source = ROOT / RENDERER_SOURCE
    identity = {
        "schema": "hadronization_plot_renderer_build_v1",
        "source_sha256": sha_file(source), "compiler": runtime["environment"]["CXX"],
        "root": next(value.split("=", 1)[1] for value in runtime["diagnostics"]
                     if value.startswith("ROOT=")),
        "flags": ["-std=c++17", "-O2", "-Wall", "-Wextra", "-Wpedantic", "-Werror"],
    }
    build_id = sha_bytes(canonical(identity).encode("ascii"))
    binary_root = work_root.resolve(strict=False) / RENDERER_WORK
    reject_symlink_components(binary_root, "plot renderer work root")
    binary_root.mkdir(parents=True, exist_ok=True)
    binary = binary_root / ("render-" + build_id[:20])
    receipt = binary.with_suffix(".build.json")
    lock = binary.with_suffix(".build.lock")
    with build_lock(lock):
        current = cached_build(binary, receipt, identity)
        if current is not None:
            return environment, binary, current
        for path in (binary, receipt):
            if path.exists() or path.is_symlink():
                path.unlink()
        flags = command_tokens(environment["ROOT_CONFIG"], "--cflags", environment)
        libraries = command_tokens(environment["ROOT_CONFIG"], "--libs", environment)
        descriptor, temporary_name = tempfile.mkstemp(prefix="." + binary.name + ".",
                                                     suffix=".tmp", dir=str(binary_root))
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            completed = subprocess.run([environment["CXX"]] + identity["flags"] +
                                       [str(source)] + flags + libraries + ["-o", str(temporary)],
                                       env=environment, text=True, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE)
            if completed.returncode or completed.stdout.strip() or completed.stderr.strip():
                raise ValueError("plot renderer warning-free build failed: {}".format(
                    completed.stderr.strip() or completed.stdout.strip()))
            os.chmod(str(temporary), 0o700)
            os.replace(str(temporary), str(binary))
            fsync_file(binary)
            fsync_directory(binary_root)
        finally:
            if temporary.exists():
                temporary.unlink()
        atomic_json(receipt, {"schema": "hadronization_plot_renderer_build_receipt_v1",
                              "build_id": build_id, "build_identity": identity,
                              "binary_sha256": sha_file(binary)})
        current = cached_build(binary, receipt, identity)
        if current is None:
            raise ValueError("plot renderer cache publication did not validate")
        return environment, binary, current


def drawing_payload(plan):
    lines = [[DRAWING_SCHEMA,plan["request_id"]]]
    for p in plan["pages"]:
        lines.append(["PAGE",p["filename"],p["role"],p["page_index"],p["page_count"],p["text_pixels"],
                      p["information"],p["title"],p["width"],p["height"],p["header_bottom"],
                      p["scientific_header"],p["style_header"]])
        for a in p["panels"]:
            prefix = [p["filename"],a["id"]]
            lines.append(["PANEL"]+prefix+[a["status"],int(a["log_y"])]+a["x_range"]+a["y_range"]+a["geometry"]+
                         [a["title"],a["x_title"],a["y_title"],a["note"]]+a["margins"]+a["legend"]+
                         [int(a["log_x"]),a["uncertainty_display"],
                          int(a["category_dividers"])])
            for caption in a.get("annotations", []):
                lines.append(["ANNOTATION"]+prefix+[caption['x'],caption['y'],caption['size'],caption['text']])
            for s in a["series"]:
                lines.append(["SERIES"]+prefix+[s["key"],s["tune"],s["class_id"] or "-",s["color"],s["marker"],
                                                s["line_style"],s["label"],s["draw_mode"],s["legend_label"],s["emphasis"]])
                if s.get('display_y_scale', 1.) != 1.:
                    lines.append(['DISPLAY_SCALE']+prefix+[
                        s['key'], s['display_y_scale']])
                for q in s["points"]:
                    lines.append(["POINT"]+prefix+[s["key"],q["semantic_id"],
                        q["bin"],q["scientific_x"],q["display_x"],q["y"],
                        q["error"],q["bin_low"],q["bin_high"],
                        q["support_low"],q["support_high"],
                        q["class_id"] or "-",q["value_status"],
                        q["uncertainty_status"],q["state"],q["reasons"] or "-"])
            for g in a["guides"]:
                lines.append(["GUIDE"]+prefix+[g["id"],g["x_low"],g["x_high"],g["y_low"],g["y_high"],g["color"],g["line_style"],g["label"]])
            for t in a["ticks"]:
                lines.append(["TICK"]+prefix+[t["x"],t["label"]])
            if a["reuse"]:
                lines.append(["REUSE"]+prefix+[a["reuse"]["panel"],a["reuse"]["tune"]])
    lines.append(["END"])
    def token(value):
        if value is None: return "-"
        if type(value) is float:
            if not math.isfinite(value): raise ValueError("nonfinite drawing number")
            return value.hex()
        value = str(value)
        if any(c in value for c in "\t\r\n"): raise ValueError("drawing text contains a delimiter")
        return value
    return ("\n".join("\t".join(token(v) for v in line) for line in lines)+"\n").encode("ascii")


def normalized_drawing_record(payload):
    """Canonicalize numbers reconstructed by C++, never just echo input bytes."""
    numeric = {"PAGE":[10], "PANEL":list(range(5,13))+list(range(17,25)),
               "ANNOTATION":[3,4,5], "DISPLAY_SCALE":[4], "POINT":list(range(6,14)), "GUIDE":list(range(4,8)), "TICK":[3]}
    lines=[]
    for line in payload.decode("ascii").splitlines():
        fields=line.split("\t")
        for i in numeric.get(fields[0],[]):
            if fields[i]!="-":
                v=float.fromhex(fields[i])
                if not math.isfinite(v): raise ValueError("nonfinite consumed drawing record")
                fields[i]=v.hex()
        lines.append("\t".join(fields))
    return ("\n".join(lines)+"\n").encode("ascii")


def verify_canvas_archive(binary, environment, directory, record_payload,
                          work_dir):
    with tempfile.TemporaryDirectory(prefix="canvas-verify-",
                                     dir=str(work_dir)) as temporary:
        record = Path(temporary) / "drawing-record.tsv"
        write_payload(record, record_payload)
        completed = subprocess.run(
            [str(binary), "verify", str(directory), str(record)],
            env=environment, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE)
    if (completed.returncode or completed.stdout.strip() or
            completed.stderr.strip()):
        raise ValueError("ROOT canvas reopen verification failed: {}".format(
            completed.stderr.strip() or completed.stdout.strip()))


def verify_canvas_page_inventory(path, pages, record):
    """Check an existing canvas archive's keys and embedded drawing identities."""
    import ROOT as pyroot

    expected = {"drawing_record": "TObjString",
                **{Path(name).stem: "TCanvas" for name, _ in pages}}
    with pyroot.TFile.Open(str(path), "READ") as archive:
        if not archive or archive.IsZombie():
            raise ValueError("cannot reopen the figure canvas archive")
        keys = [(key.GetName(), key.GetClassName(), key.GetCycle())
                for key in archive.GetListOfKeys()]
        if (len(keys) != len(expected)
                or set(keys) != {(name, kind, 1) for name, kind in expected.items()}
                or str(archive.Get("drawing_record").GetString()).encode("ascii") != record):
            raise ValueError("canvas archive differs from the resolved drawings and record")


def canonical_root_archive(path, drawing_record):
    """Normalize ROOT container metadata, leaving every object byte intact.

    TFile writes a UUID and wall-clock TDatime into the file header, root
    directory, and TKey headers/index. The parser accepts only the small-file
    layout used here. The fresh-process canvas verifier runs afterwards.
    """
    data = path.read_bytes()
    if len(data) < 128 or data[:4] != b"root":
        raise ValueError("canvas archive is not a ROOT small file")
    version = int.from_bytes(data[4:8], "big")
    begin = int.from_bytes(data[8:12], "big")
    end = int.from_bytes(data[12:16], "big")
    if version >= 1_000_000 or begin < 64 or begin >= end or end != len(data):
        raise ValueError("canvas ROOT header layout differs")
    # Only edit typed fields. A timestamp can also occur inside a compressed canvas.
    def integer(pos, width=4):
        return int.from_bytes(data[pos:pos+width], "big")

    directory = begin + integer(28)
    if integer(directory, 2) != 5 or data[directory+32:directory+48] != data[47:63]:
        raise ValueError("canvas ROOT directory layout differs")
    dates = [directory+2, directory+6]
    key_count = 0
    offset = begin
    while offset < end:
        if offset + 14 > end:
            raise ValueError("canvas ROOT key header is truncated")
        size = int.from_bytes(data[offset:offset+4], "big", signed=True)
        if size <= 0 or offset + size > end:
            raise ValueError("canvas ROOT key map differs")
        key_version = int.from_bytes(data[offset+4:offset+6], "big")
        if key_version not in (4, 1004):
            raise ValueError("canvas ROOT key version differs")
        dates.append(offset+10)
        offset += size
        key_count += 1
    if offset != end or key_count < 3:
        raise ValueError("canvas ROOT key map is incomplete")
    # The directory index contains a count and copies of the TKey headers.
    index = integer(directory+26)
    stop = index + integer(directory+10)
    offset = index + integer(index+14, 2)
    count = integer(offset)
    offset += 4
    if not begin < index < stop <= end or count > key_count:
        raise ValueError("canvas ROOT key index differs")
    for _ in range(count):
        length = integer(offset+14, 2)
        if length < 18 or offset+length > stop:
            raise ValueError("canvas ROOT index entry differs")
        dates.append(offset+10)
        offset += length
    if offset != stop:
        raise ValueError("canvas ROOT key index is incomplete")
    canonical_date = (339869696).to_bytes(4, "big")  # 2000-01-01 UTC
    canonical_uuid = hashlib.sha256(drawing_record).digest()[:16]
    result = bytearray(data)
    result[47:63] = result[directory+32:directory+48] = canonical_uuid
    for pos in dates:
        result[pos:pos+4] = canonical_date
    temporary = path.with_name(path.name + ".canonicalizing")
    try:
        with temporary.open("xb") as stream:
            stream.write(result)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def verify_renderer_build(receipt, expected_source_sha):
    if (not isinstance(receipt, dict)
            or set(receipt) != {"schema", "build_id", "build_identity", "binary_sha256"}
            or receipt["schema"] != "hadronization_plot_renderer_build_receipt_v1"
            or any(not isinstance(receipt[name], str) or not re.fullmatch(r"[0-9a-f]{64}", receipt[name])
                   for name in ("build_id", "binary_sha256"))):
        raise ValueError("original renderer execution receipt differs")
    identity = receipt["build_identity"]
    if (not isinstance(identity, dict)
            or set(identity) != {"schema", "source_sha256", "compiler", "root", "flags"}
            or identity["schema"] != "hadronization_plot_renderer_build_v1"
            or any(not isinstance(identity[name], str) or not identity[name]
                   for name in ("compiler", "root"))
            or not isinstance(identity["flags"], list) or not identity["flags"]
            or any(not isinstance(flag, str) or not flag for flag in identity["flags"])):
        raise ValueError("original renderer build identity differs")
    if identity["source_sha256"] != expected_source_sha:
        raise ValueError("renderer build source SHA-256 differs from its accepted source pin")
    if receipt["build_id"] != sha_bytes(canonical(identity).encode("ascii")):
        raise ValueError("renderer build ID differs from its canonical build identity")
