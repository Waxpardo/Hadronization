"""Portable access to pinned saved numerical results."""

import csv
import gzip
import json
import math
from pathlib import Path
import re
import sys

from pipeline.dataset import ROOT, artifact_path, read_definition, read_json, sample_path, sha, stage_status


PUBLISHED = ROOT / "data/results"
PUBLISHED_SHA256 = "7e60805899d645740cb339052685473a21af2c636676ad4bbc9cb373f045d08e"
PACKAGE_SCHEMA = "hadronization_portable_collaboration_package_v2"
INDEPENDENT_PACKAGE_SCHEMA = "hadronization_independent_results_package_v1"
TRIGGER_COMPARISON = "balancing.trigger_comparison"
BARYON_MESON_COMPARISON = "balancing.baryon_meson.all_triggers"


class SavedResults:
    """A results directory and its independently supplied package manifest pin."""

    def __init__(self, source="published", manifest_sha=None):
        if source == "published":
            if manifest_sha not in (None, PUBLISHED_SHA256):
                raise ValueError("manifest SHA-256 differs from the published pin")
            directory, manifest_sha = PUBLISHED, PUBLISHED_SHA256
        else:
            directory = Path(source)
        if not manifest_sha or not re.fullmatch(r"[0-9a-f]{64}", manifest_sha):
            raise ValueError("pass the independently recorded --result-manifest-sha256")
        self.directory = sample_path(directory)
        self.manifest_sha = manifest_sha
        locator = artifact_path(self.directory, "manifest.json")
        if sha(locator) != self.manifest_sha:
            raise ValueError(f"saved-result manifest differs from its pin: {locator}")
        self.manifest = read_json(locator)
        if (self.manifest["schema"] != PACKAGE_SCHEMA or
                self.manifest["state"] != "EXACT_PORTABLE_FILESET"):
            raise ValueError("source is not a complete portable results package")

    def file(self, name):
        record = self.manifest["files"].get(name)
        if not record:
            raise ValueError(f"result package does not declare {name}")
        path = artifact_path(self.directory, name)
        if (not path.is_file() or path.stat().st_size != record["bytes"] or
                sha(path) != record["sha256"]):
            raise ValueError(f"result package file differs from its pin: {name}")
        return path

    def numerical(self):
        root = self.file("numerical/numerics.root")
        report = read_json(self.file("numerical/report.json"))["root"]
        root_sha = self.manifest["files"]["numerical/numerics.root"]["sha256"]
        if report["root_sha256"] != root_sha:
            raise ValueError("numerical report differs from the result manifest")
        return root, root_sha, report["value_sha256"]

    def read(self):
        try:
            from pipeline.reduce.archive_v4 import read
            return read(*self.numerical())
        except ModuleNotFoundError as error:
            if error.name != "ROOT":
                raise
            raise ValueError("numerical ROOT read needs PyROOT in this Python environment") from error

    def roles(self):
        drawing = self.file("figures/drawing-record.tsv.gz")
        roles = {}
        with gzip.open(drawing, "rt", encoding="utf-8") as stream:
            for line in stream:
                if line.startswith("PAGE\t"):
                    _, filename, role, _ = line.split("\t", 3)
                    roles.setdefault(role, []).append(filename)
        return roles

    def verify_bytes(self):
        actual = set()
        for path in self.directory.rglob("*"):
            if path.is_symlink():
                raise ValueError(f"symbolic result package path: {path}")
            if path.is_file():
                actual.add(path.relative_to(self.directory).as_posix())
        names = set(self.manifest["files"])
        if actual != names | {"manifest.json"}:
            raise ValueError("result package file set differs from its pinned manifest")
        for name in sorted(names):
            self.file(name)
        return len(names)

    def plot_inputs(self, roles, verification=False):
        root, root_sha, value_sha = self.numerical()
        figures = read_json(self.file("figures/manifest.json"))
        args = {
            "numerics_root": root, "expected_root_sha256": root_sha,
            "expected_value_sha256": value_sha,
            "plot_config": self.file(self.manifest["plot_config"]["path"]),
        }
        for role, key in ((TRIGGER_COMPARISON, "trigger_comparison"),
                          (BARYON_MESON_COMPARISON, "baryon_meson_comparison")):
            if roles and role not in roles:
                continue
            binding = figures.get(key)
            if binding is None:
                continue
            args["_companion_statistics_sha256"] = figures["source_sha256"][
                "pipeline/reduce/statistics.hpp"]
            if not verification:
                name = "figures/" + binding["path"]
                path = self.file(name)
                if self.manifest["files"][name]["sha256"] != binding["sha256"]:
                    raise ValueError(f"companion pin differs: {name}")
                args[key + "_root"] = path
                args["expected_" + key + "_sha256"] = binding["sha256"]
            if role == BARYON_MESON_COMPARISON:
                args["_companion_derivation_sha256"] = figures["source_sha256"][
                    "pipeline/reduce/baryon_meson_comparison.py"]
                path = self.file("numerical/family-products/manifest.json")
                for name in read_json(path)["files"]:
                    self.file("numerical/family-products/" + name)
                args["family_products"] = path.parent
                args["family_manifest_sha256"] = binding["family_manifest_sha256"]
        return args


class SampleResults(SavedResults):
    """Read independently admitted numerical products before plotting or packaging."""

    def __init__(self, source, manifest_sha=None):
        self.directory = sample_path(Path(source))
        self.definition, pin = read_definition(self.directory)
        locator = artifact_path(self.directory, 'receipts/reduce.json')
        if stage_status(self.directory,pin,through='reduce')['reduce']['state'] != 'valid':
            raise ValueError('sample needs its complete verified reduce stage')
        self.manifest_sha = sha(locator)
        if manifest_sha is not None and manifest_sha != self.manifest_sha:
            raise ValueError('sample reduce receipt SHA-256 differs from the supplied pin')
        self.artifacts = read_json(locator)['artifacts']

    def file(self, name):
        path = artifact_path(self.directory,name)
        if name not in self.artifacts or sha(path) != self.artifacts[name]:
            raise ValueError(f'sample numerical artifact differs from the reduce receipt: {name}')
        return path

    def numerical(self):
        root = self.file('numerical/numerics.root')
        report = read_json(self.file('numerical/numerical-report.json'))
        return root,self.artifacts['numerical/numerics.root'],report['value_sha256']

    def verify_bytes(self):
        for name in self.artifacts:
            self.file(name)
        return len(self.artifacts)

    def roles(self, value=None):
        from pipeline.plot import run

        payload = self.read() if value is None else value
        config, _ = run.checked_plot_config(run.sample_plot_config(payload))
        context, adapter = run.cold_drawing_inputs(payload,config)
        roles = {}
        for page in run.drawing_plan(context,adapter,config)['pages']:
            roles.setdefault(page['role'],[]).append(page['filename'])
        recipes = run.sample_comparison_recipes(payload)
        if 'trigger_comparison' in recipes:
            roles[TRIGGER_COMPARISON] = ['supplemental.balancing.trigger_comparison.pdf']
        if 'baryon_meson_comparison' in recipes:
            roles[BARYON_MESON_COMPARISON] = ['supplemental.balancing.baryon-meson.all-triggers.pdf']
        return roles

    def plot_inputs(self, roles, verification=False):
        root,root_sha,value_sha=self.numerical()
        args=dict(numerics_root=root,expected_root_sha256=root_sha,expected_value_sha256=value_sha,
                  _sample_independent=True)
        if not roles or BARYON_MESON_COMPARISON in roles:
            name='numerical/family-products/manifest.json'
            args.update(family_products=self.file(name).parent,family_manifest_sha256=self.artifacts[name])
        return args


class IndependentPackageResults(SavedResults):
    def __init__(self, source, manifest_sha):
        self.directory = sample_path(Path(source))
        self.manifest_sha = manifest_sha
        locator = artifact_path(self.directory,'manifest.json')
        if not manifest_sha or sha(locator) != manifest_sha:
            raise ValueError('portable independent results need their trusted manifest SHA-256')
        self.manifest = read_json(locator)
        if (self.manifest['schema'] != INDEPENDENT_PACKAGE_SCHEMA or
                self.manifest['state'] != 'EXACT_PORTABLE_FILESET'):
            raise ValueError('independent results package schema differs')

    def numerical(self):
        root = self.file('numerical/numerics.root')
        report = read_json(self.file('numerical/numerical-report.json'))
        root_sha = self.manifest['files']['numerical/numerics.root']['sha256']
        if (report['numerics_root_sha256'] != root_sha or
                report['definition_sha256'] != self.manifest['definition_sha256'] or
                report['campaign_uuid'] != self.manifest['campaign_uuid']):
            raise ValueError('independent package numerical binding differs')
        return root,root_sha,report['value_sha256']


def open_results(source='published', manifest_sha=None):
    if source != 'published' and (Path(source)/'definition.json').is_file():
        return SampleResults(source,manifest_sha)
    if source != 'published' and manifest_sha:
        locator = artifact_path(sample_path(Path(source)),'manifest.json')
        if sha(locator) == manifest_sha and read_json(locator).get('schema') == INDEPENDENT_PACKAGE_SCHEMA:
            return IndependentPackageResults(source,manifest_sha)
    return SavedResults(source,manifest_sha)


def export_selection(value, roles=(), tunes=(), quantities=(), triggers=(), associates=()):
    """Export saved point keys and their signed, jointly keyed covariance factors."""
    available = {point["key"]["curve"]["role_id"] for point in value["points"]}
    if set(roles) - available:
        raise ValueError("unknown numerical role(s): " + ", ".join(sorted(set(roles) - available)))
    points = []
    for point in value["points"]:
        curve = point["key"]["curve"]
        if any(chosen and curve.get(field) not in chosen for chosen, field in (
                (roles, "role_id"), (tunes, "tune_id"), (quantities, "quantity"),
                (triggers, "trigger_pdg"), (associates, "associate_pdg"))):
            continue
        points.append({field: point[field] for field in (
            "semantic_id", "key", "units", "center", "center_status",
            "standard_error", "variance", "uncertainty_status", "reasons")})
    if not points:
        raise ValueError("no saved numerical points match the requested filters")
    indexes = {json.dumps(point["key"], sort_keys=True): point for point in points}
    factors = []
    for group in value["covariance"]:
        slots = [(slot, indexes.get(json.dumps(key, sort_keys=True)))
                 for slot, key in enumerate(group["ordered_point_keys"])]
        slots = [(slot, point) for slot, point in slots if point is not None]
        for slot, point in slots:
            factors.append({
                "group_id": group["id"], "slot": slot, "semantic_id": point["semantic_id"],
                "valid": group["valid_mask"][slot],
                "families": [export_family(family, slot, group["valid_mask"][slot])
                             for family in group["independent_families"]],
            })
    return {
        "schema": "hadronization_saved_points_v1",
        "value_encoding": "binary64 hexadecimal or null",
        "science_content_sha256": value["science_content_sha256"],
        "points": points, "covariance": factors,
    }


def export_family(family, slot, point_valid):
    usable = family["usable_mask"][slot]
    factors = [None] * len(family["block_ids"])
    if 'signed_factors' in family:
        return {
            "tune": family["tune_id"], "source_family_sha256": family["source_family_digest"],
            "usable": usable, "block_ids": family["block_ids"], "total_events": family["total_events"],
            "group_events": family["group_events"],
            "leaves": [row[slot] for row in family["complements"]],
            "factors": [row[slot] for row in family["signed_factors"]],
        }
    if point_valid and usable:
        mean = float.fromhex(family["leave_mean"][slot])
        scale = math.sqrt(float.fromhex(family["covariance_prefactor"]))
        factors = [(scale * (float.fromhex(row[slot]) - mean)).hex()
                   for row in family["complements"]]
    return {
        "tune": family["tune_id"],
        "source_family_sha256": family["source_family_digest"],
        "usable": usable, "block_ids": family["block_ids"], "factors": factors,
    }


def add_source(parser, default="published"):
    parser.add_argument("--results", default=default, metavar="SOURCE",
                        help="published (default), an independent sample, or a portable package")
    parser.add_argument("--result-manifest-sha256",
                        help="trusted manifest pin for a package outside the release checkout")


def add_parser(sub):
    results = sub.add_parser("results", help="inspect and export saved numerical results")
    commands = results.add_subparsers(dest="results_command", required=True)
    for name in ("list", "verify", "export"):
        parser = commands.add_parser(name)
        add_source(parser)
        if name == "export":
            parser.add_argument("--role", action="append", default=[])
            parser.add_argument("--tune", action="append", default=[])
            parser.add_argument("--quantity", action="append", default=[])
            parser.add_argument("--trigger", action="append", type=int, default=[])
            parser.add_argument("--associate", action="append", type=int, default=[])
            parser.add_argument("--output", type=Path, required=True)


def command(args):
    try:
        saved = open_results(args.results, args.result_manifest_sha256)
        if args.results_command == "list":
            counts = {}
            def append(row):
                role = counts.setdefault(row["role_id"], {"points": 0, "tunes": set(), "quantities": set()})
                role["points"] += 1
                role["tunes"].add(row["tune_id"])
                role["quantities"].add(row["quantity"])
            if isinstance(saved, (SampleResults,IndependentPackageResults)):
                payload = saved.read()
                for item in payload["points"]:
                    append(item["key"]["curve"])
                roles = saved.roles(payload) if isinstance(saved,SampleResults) else saved.roles()
            else:
                with saved.file("numerical/exports/points.csv").open(newline="",encoding="utf-8") as stream:
                    for row in csv.DictReader(stream):
                        append(row)
                roles = saved.roles()
            value = {"numerical_roles": {
                key: {field: sorted(item) if isinstance(item, set) else item
                      for field, item in role.items()} for key, role in counts.items()},
                "figure_roles": roles}
        elif args.results_command == "verify":
            value = {"manifest_sha256": saved.manifest_sha,
                     "verified_files": saved.verify_bytes()}
            if isinstance(saved, (SampleResults,IndependentPackageResults)):
                payload = saved.read()
                value["verified_numerical_points"] = len(payload["points"])
                value["science_content_sha256"] = payload["science_content_sha256"]
        else:
            if args.output.exists() or args.output.is_symlink():
                raise ValueError(f"export output already exists: {args.output}")
            value = export_selection(saved.read(), args.role, [item.upper() for item in args.tune],
                                     args.quantity, args.trigger, args.associate)
            value["result_manifest_sha256"] = saved.manifest_sha
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False)
                stream.write("\n")
            value = {"output": str(args.output), "points": len(value["points"])}
        print(json.dumps(value, indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
