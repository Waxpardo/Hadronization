"""Assemble and verify one exact portable numerical/figure file set."""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from pipeline.files import read_json, sha
from pipeline.query.publication import publish_directory
from pipeline.results import (ACCEPTED_SHA256, PACKAGE_SCHEMA as SCHEMA, PAPER_PAGES, RENDER_PAGES,
                              PUBLISHED_SHA256, SavedResults, guard_write_destinations)
from pipeline.plot.run import (FIGURE_SCHEMA, IMAGE_LAYOUT, RENDERER_WORK,
                               VERIFIER_ATTESTATIONS, image_pair_records,
                               relative_artifact_name, render_artifacts,
                               reject_symlink_components, verify_nested_fileset,
                               verify_png_export)

ROOT = Path(__file__).resolve().parents[1]


def read_pinned(path, expected):
    if sha(path) != expected:
        raise ValueError("package input manifest differs from independent pin")
    return read_json(path)


def fact(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError("package artifact is not a regular file: " + str(path))
    return {"bytes": path.stat().st_size, "sha256": sha(path)}


def config_locator(path):
    name = path.name
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.json", name):
        raise ValueError("selected plot config has an unsafe package name")
    return "config/" + name


def file_map(numerical, figures, numerical_manifest, figures_manifest,
             plot_config=None, plot_config_name=None, *, archived=False):
    plot_config = Path(plot_config) if plot_config is not None else ROOT / "config/plot.json"
    for path in (numerical, figures, plot_config):
        reject_symlink_components(path, "package input")
    plot_config_name = plot_config_name or config_locator(plot_config)
    if plot_config_name != config_locator(plot_config):
        raise ValueError("selected plot config locator differs")
    if numerical_manifest.get("schema") != "hadronization_public_v4_portable_package_v1":
        raise ValueError("numerical package schema differs")
    if (figures_manifest.get("schema") != FIGURE_SCHEMA or
            figures_manifest.get("version") != "2.0.0" or
            figures_manifest.get("state") != "COMPLETE" or
            figures_manifest.get("image_layout") != IMAGE_LAYOUT):
        raise ValueError("figure package schema differs")
    if figures_manifest["numerics_root"]["sha256"] != numerical_manifest["root_sha256"]:
        raise ValueError("figures do not bind the numerical ROOT")
    report = json.loads((numerical / "report.json").read_text(encoding="utf-8"))
    if (figures_manifest["numerics_root"]["value_sha256"] !=
            report["root"]["value_sha256"]):
        raise ValueError("figures do not bind the numerical value digest")
    if fact(plot_config)["sha256"] != figures_manifest["plot_config_sha256"]:
        raise ValueError("selected plot configuration differs from figure manifest")
    source_hashes = figures_manifest.get("source_sha256")
    if archived:
        from pipeline.plot.historical import FIGURE_SHA
        historical = read_pinned(ROOT/'data/accepted/figures/manifest.json', FIGURE_SHA)
        if historical['source_sha256'] != source_hashes:
            raise ValueError("historical renderer source identity differs")
    elif (not isinstance(source_hashes, dict) or not source_hashes or
            any(relative_artifact_name(name) != name or
                not (ROOT / name).is_file() or sha(ROOT / name) != digest
                for name, digest in source_hashes.items())):
        raise ValueError("figure source differs from current package source")
    if "balance" in figures_manifest:
        from pipeline.plot.balance import verify_members
        verify_members(figures, figures_manifest["balance"], numerical_manifest["root_sha256"],
                       sha(numerical/"package-manifest.json"), archived=archived,
                       collection_sha=report["collection_index_sha256"])
        required = PAPER_PAGES if archived else RENDER_PAGES
        if (figures_manifest["balance"]["pages"] != list(required)
                or not set(required).issubset({Path(r["pdf"]).name for r in figures_manifest["image_pairs"]})):
            raise ValueError("incomplete full-flavour figure set")
    elif (figures/"balance.json.gz").exists():
        raise ValueError("unbound full-flavour input")
    verify_png_export(figures_manifest.get("png_export"))
    image_files = figures_manifest.get("files")
    if (not isinstance(image_files, list) or any(
            not isinstance(item, dict) or set(item) != {"name", "bytes", "sha256"}
            for item in image_files)):
        raise ValueError("figure artifact records differ")
    figure_names = [relative_artifact_name(item["name"]) for item in image_files]
    if (len(figure_names) != len(set(figure_names)) or
            figures_manifest.get("filesystem_set") != sorted(figure_names + ["manifest.json"])):
        raise ValueError("figure artifact locators differ")
    verify_nested_fileset(figures, figures_manifest["filesystem_set"], "figures")
    if ({p.relative_to(figures).as_posix() for p in render_artifacts(figures)} != set(figure_names) or
            image_pair_records(figures) != figures_manifest.get("image_pairs")):
        raise ValueError("figure PDF/PNG pairs differ")
    names = {"numerical/package-manifest.json": numerical / "package-manifest.json",
             "figures/manifest.json": figures / "manifest.json",
             plot_config_name: plot_config}
    for name in numerical_manifest["files"]:
        relative_artifact_name(name)
        path = numerical / name
        if fact(path) != numerical_manifest["files"][name]:
            raise ValueError("numerical package source differs: " + name)
        names["numerical/" + name] = path
    for item in image_files:
        path = figures / item["name"]
        if fact(path) != {"bytes": item["bytes"], "sha256": item["sha256"]}:
            raise ValueError("figure package source differs: " + item["name"])
        names["figures/" + item["name"]] = path
    for relative, path in names.items():
        if (Path(relative).is_absolute() or ".." in Path(relative).parts or
                Path(relative).as_posix() != relative):
            raise ValueError("unsafe package locator")
        fact(path)
    return names


def check_archive(saved):
    """Match the original drawing record to the saved ROOT keys and image pairs."""
    from pipeline.results import inspect_root
    accepted = read_pinned(ROOT/'data/accepted/manifest.json', ACCEPTED_SHA256)
    for name, item in accepted['files'].items():
        if name != 'figures/manifest.json' and saved.manifest['files'][name] != item:
            raise ValueError('accepted member differs: '+name)
    roles = saved.roles()
    roles.pop('balancing.full_flavour', None)
    pages = {Path(pdf).stem for group in roles.values() for pdf in group}
    keys = inspect_root(saved.file('figures/canvases.root'))
    if len(pages) != 71 or pages != {k for k, v in keys.items() if v == 'TCanvas'}:
        raise ValueError('historical canvas keys differ from the drawing record')


def verify(package, manifest_sha, work_dir):
    reject_symlink_components(package, "collaboration package")
    package = package.resolve(strict=True)
    if any(path.is_symlink() for path in package.rglob("*")):
        raise ValueError("collaboration package contains a symlink")
    saved = SavedResults(package, manifest_sha)
    manifest = saved.manifest
    # Historical packages skip the live renderer and use no plot scratch.
    archived = manifest_sha in (ACCEPTED_SHA256, PUBLISHED_SHA256)
    if not archived:
        saved.guard_write_destinations(work_dir, work_dir / RENDERER_WORK,
                                      work_dir / VERIFIER_ATTESTATIONS)
    try:
        verify_nested_fileset(package, list(manifest["files"]) + ["manifest.json"],
                              "collaboration package")
    except ValueError as error:
        raise ValueError("collaboration package exact fileset differs: " + str(error)) from error
    for name, expected in manifest["files"].items():
        if fact(package / name) != expected:
            raise ValueError("collaboration package artifact differs: " + name)
    numerical = package / "numerical"
    figures = package / "figures"
    numeric_manifest = read_pinned(numerical / "package-manifest.json",
                                   manifest["files"]["numerical/package-manifest.json"]["sha256"])
    figure_manifest = saved.figure_manifest()
    config = manifest.get("plot_config")
    if (not isinstance(config, dict) or set(config) != {"path", "sha256"} or
            not isinstance(config["path"], str) or
            config["path"] not in manifest["files"] or
            config["path"] != config_locator(Path(config["path"])) or
            config["sha256"] != manifest["files"][config["path"]]["sha256"]):
        raise ValueError("collaboration selected plot config locator/pin differs")
    selected_config = package / config["path"]
    expected_names = file_map(numerical, figures, numeric_manifest, figure_manifest,
                              selected_config, config["path"], archived=archived)
    if set(expected_names) != set(manifest["files"]):
        raise ValueError("collaboration manifest is not complete")
    commands = [
        [str(ROOT / "hadronization"), "reduce", "verify", "--mode", "portable",
         "--package-dir", str(numerical), "--package-manifest-sha",
         manifest["files"]["numerical/package-manifest.json"]["sha256"]],
        [str(ROOT / "hadronization"), "plot", "verify-render-cold",
         "--numerics-root", str(numerical / "numerics.root"),
         "--expected-root-sha256", figure_manifest["numerics_root"]["sha256"],
         "--expected-value-sha256", figure_manifest["numerics_root"]["value_sha256"],
         "--expected-manifest-sha256", manifest["files"]["figures/manifest.json"]["sha256"],
         "--plot-config", str(selected_config),
         "--work-dir", str(work_dir), "--output", str(figures)]
    ]
    baryon_meson = figure_manifest.get("baryon_meson_comparison")
    if baryon_meson is not None:
        if (not isinstance(baryon_meson, dict) or
                baryon_meson.get("path") != "baryon-meson-comparison.root" or
                baryon_meson.get("csv_path") != "baryon-meson-comparison.csv"):
            raise ValueError("baryon/meson comparison figure binding differs")
        commands[1].extend([
            "--baryon-meson-comparison-root",
            str(figures / baryon_meson["path"]),
            "--expected-baryon-meson-comparison-sha256",
            baryon_meson["sha256"],
            "--family-products", str(numerical / "family-products"),
            "--family-manifest-sha256",
            baryon_meson["family_manifest_sha256"]])
    if archived:
        check_archive(saved)
        commands.pop()  # The live renderer requires its own original build.
    for command in commands:
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise ValueError("portable authority rejected package: " + result.stderr[-1000:])
    status = ("ARCHIVED_NUMERICS_AND_FIGURE_INVENTORY_VERIFIED" if archived else
              "PORTABLE_SCIENCE_AND_FIGURES_VERIFIED")
    return {"schema": SCHEMA, "status": status,
            "renderer": "HISTORICAL_PIN_ONLY" if archived else "CURRENT_SOURCE_VERIFIED",
            "external_execution": "NOT_CHECKED_EXTERNAL",
            "file_count": len(manifest["files"]), "manifest_sha256": manifest_sha}


def build(numerical, numerical_sha, figures, figures_sha, output, plot_config=None):
    reject_symlink_components(output, "collaboration output")
    output = output.resolve()
    for source in (numerical, figures):
        guard_write_destinations(source, output)
    if output.exists():
        raise ValueError("collaboration package path already exists")
    numeric_manifest = read_pinned(numerical / "package-manifest.json", numerical_sha)
    figure_manifest = read_pinned(figures / "manifest.json", figures_sha)
    plot_config = Path(plot_config) if plot_config is not None else ROOT / "config/plot.json"
    locator = config_locator(plot_config)
    paths = file_map(numerical, figures, numeric_manifest, figure_manifest,
                     plot_config, locator)
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="." + output.name + ".stage-", dir=output.parent))
    publication_started = False
    try:
        for name, source in paths.items():
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        files = {name: fact(stage / name) for name in sorted(paths)}
        (stage / "manifest.json").write_text(json.dumps({
            "schema": SCHEMA, "state": "EXACT_PORTABLE_FILESET",
            "numerical_manifest_sha256": numerical_sha,
            "figure_manifest_sha256": figures_sha,
            "plot_config": {"path": locator,
                            "sha256": files[locator]["sha256"]},
            "presentation_state": figure_manifest["presentation_state"],
            "files": files}, sort_keys=True, separators=(",", ":")) + "\n")
        publication_started = True
        publish_directory(stage, output)
    finally:
        if not publication_started and stage.exists():
            shutil.rmtree(stage)
    return sha(output / "manifest.json")


def main():
    parser = argparse.ArgumentParser(prog="hadronization package", description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    make = subs.add_parser("build")
    make.add_argument("--numerical", type=Path, required=True)
    make.add_argument("--numerical-manifest-sha256", required=True)
    make.add_argument("--figures", type=Path, required=True)
    make.add_argument("--figure-manifest-sha256", required=True)
    make.add_argument("--plot-config", type=Path,
                      help="exact config supplied to plot render-cold; defaults to config/plot.json")
    make.add_argument("--output", type=Path, required=True)
    check = subs.add_parser("verify")
    check.add_argument("--package", type=Path, required=True)
    check.add_argument("--manifest-sha256", required=True)
    check.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "build":
            digest = build(args.numerical, args.numerical_manifest_sha256,
                           args.figures, args.figure_manifest_sha256, args.output,
                           args.plot_config)
            print("COLLABORATION_PACKAGE={} SHA256={}".format(args.output, digest))
        else:
            print(json.dumps(verify(args.package, args.manifest_sha256, args.work_dir),
                             sort_keys=True))
    except (OSError, ImportError, ValueError, KeyError, TypeError) as error:
        print("ERROR: " + str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
