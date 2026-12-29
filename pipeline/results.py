"""Portable access to pinned saved numerical results."""

import csv
import gzip
import json
import math
from pathlib import Path
import re
import sys
import uuid

from pipeline.files import ROOT, read_json, sha
from pipeline.locations import location
from pipeline.dataset import (PARENTS, accepted_receipt, accepted_revision,
                              artifact_path, check_digest, read_definition,
                              require_inventory, sample_path)


ACCEPTED_SHA256 = "7e60805899d645740cb339052685473a21af2c636676ad4bbc9cb373f045d08e"
PUBLISHED_SHA256 = "fac37c10ce4261c193d95c428cf1eaf0947ed7cac0140b01785f4ce23ae06410"
# The published archive fixes both membership and order.
PAPER_PAGES = tuple('balancing.' + name + '.pdf' for name in (
    'integrated', 'displayed', 'coverage', 'composition', 'baryon-evolution',
    'trigger-activity', 'trigger-ratio-charm', 'trigger-ratio-beauty',
    'trigger-selected-charm', 'trigger-selected-beauty', 'closure-evolution',
    'deficit-evolution', 'displayed-evolution', 'coverage-evolution', 'meson-evolution',
    'partner-fractions', 'channels-charm-mesons', 'channels-charm-baryons',
    'channels-beauty-mesons', 'channels-beauty-baryons',
))
# Additional live recipes remain opt-in until explicitly included here.
RENDER_PAGES = PAPER_PAGES + (
    'balancing.trigger-table-charm.pdf', 'balancing.trigger-table-beauty.pdf',
)
PACKAGE_SCHEMA = "hadronization_portable_collaboration_package_v2"
INDEPENDENT_PACKAGE_SCHEMA = "hadronization_independent_results_package_v1"
TRIGGER_COMPARISON = "balancing.trigger_comparison"
BARYON_MESON_COMPARISON = "balancing.baryon_meson.all_triggers"
NUMERICS = "numerical/numerics.root"
NUMERICAL_REPORT = "numerical/numerical-report.json"
FAMILY_MANIFEST = "numerical/family-products/manifest.json"
FAMILY_MEMBERS = {"families.root", "grouping-recipe.json", "paper-fine.root", "shared.root"}
RESULT_PIN_HELP = "trusted SHA-256 of a package manifest or a sample reduce receipt"


def guard_write_destinations(directory, *destinations):
    """Keep output and scratch outside a protected package or source tree."""
    directory = directory.resolve(strict=True)
    for destination in destinations:
        resolved = destination.resolve()
        # Also catch differently spelled ancestors on case-insensitive filesystems.
        if any(parent == directory or parent.is_dir() and parent.samefile(directory)
               for parent in (resolved, *resolved.parents)):
            raise ValueError(f"write destination {destination} is inside protected results package "
                             f"{directory}; use an external output or work directory")


class SavedResults:
    """A results directory and its independently supplied package manifest pin."""

    package_backed = True

    def __init__(self, source="published", manifest_sha=None):
        if source == "published":
            if manifest_sha not in (None, PUBLISHED_SHA256):
                raise ValueError("manifest SHA-256 differs from the published pin")
            directory, manifest_sha = location("results", ROOT), PUBLISHED_SHA256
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
        files = self.manifest.get("files")
        if self.manifest.get("schema") != PACKAGE_SCHEMA or not isinstance(files, dict):
            raise ValueError("collaboration package schema differs")
        if self.manifest.get("state") != "EXACT_PORTABLE_FILESET":
            raise ValueError("collaboration package state differs")
        for key, name in (("numerical_manifest_sha256", "numerical/package-manifest.json"),
                          ("figure_manifest_sha256", "figures/manifest.json")):
            if name not in files or self.manifest.get(key) != files[name]["sha256"]:
                raise ValueError(f"collaboration package {key} differs from {name}")

    def figure_manifest(self):
        figures = read_json(self.file("figures/manifest.json"))
        if self.manifest["schema"] == PACKAGE_SCHEMA and (
                "presentation_state" not in figures or
                self.manifest.get("presentation_state") != figures["presentation_state"]):
            raise ValueError("collaboration package presentation_state differs from figures")
        return figures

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
        figures = self.figure_manifest()
        if self.manifest_sha == PUBLISHED_SHA256:
            if (figures.get("balance", {}).get("pages") != list(PAPER_PAGES)
                    or sum(map(len, roles.values())) != 71):
                raise ValueError("published paper page domain differs")
        if "balance" in figures:
            # Other pinned packages describe their own page domain.
            bind = figures["balance"]
            names = [p for group in roles.values() for p in group] + bind["pages"]
            pairs = {(r["pdf"], r["png"]) for r in figures["image_pairs"]}
            expected = {("pdfs/"+p, "pngs/"+Path(p).stem+".png") for p in names}
            if (not bind["pages"] or bind["role"] != "balancing.full_flavour"
                    or bind["role"] in roles or len(set(names)) != len(names)
                    or len(pairs) != len(names) or pairs != expected
                    or len(figures["image_pairs"]) != len(names)
                    or any(Path(p).name != p or not p.endswith(".pdf") for p in names)):
                raise ValueError("archive page domain differs from its paired figures")
            roles[bind["role"]] = list(bind["pages"])
        return roles

    def figure_roles(self, *, legacy=False, live=False):
        """List shipped images by default, or current recipes for a new render."""
        roles = self.roles()
        if live:
            from pipeline.plot.balance import ROLE, PAGES, select_pages
            if ROLE in roles:
                roots = {p for role, names in roles.items() if role != ROLE for p in names}
                pages = list(select_pages(PAGES))
                if any(p in roots or Path(p).stem in roles for p in pages):
                    raise ValueError("balance recipe conflicts with a saved page or role")
                roles[ROLE] = pages
        if legacy:
            return roles
        for pdf in roles.pop("balancing.full_flavour", []):
            roles[Path(pdf).stem] = [pdf]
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
            if name == "figures/manifest.json" and self.manifest["schema"] == PACKAGE_SCHEMA:
                self.figure_manifest()
            else:
                self.file(name)
        return len(names)

    def guard_write_destinations(self, *destinations):
        """Protect an authenticated portable input from command output and scratch."""
        if self.package_backed:
            guard_write_destinations(self.directory, *destinations)

    def plot_inputs(self, roles, verification=False):
        root, root_sha, value_sha = self.numerical()
        figures = self.figure_manifest()
        args = {
            "numerics_root": root, "expected_root_sha256": root_sha,
            "expected_value_sha256": value_sha,
            "plot_config": self.file(self.manifest["plot_config"]["path"]),
        }
        if "balance" in figures:
            from pipeline.plot.balance import ROLE, INPUT
            if not roles or ROLE in roles:
                record = figures["balance"]
                path = self.file("figures/" + INPUT)
                if (record["sha256"] != self.manifest["files"]["figures/" + INPUT]["sha256"]
                        or record["root_sha256"] != root_sha
                        or record["numerical_package_manifest_sha256"] != self.manifest["numerical_manifest_sha256"]):
                    raise ValueError("saved full-flavour parent differs")
                args.update(balance=path, expected_balance_sha256=record["sha256"])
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


class IndependentResults(SavedResults):
    """Common numerical access for independent samples and portable packages."""

    def numerical(self):
        root = self.file(NUMERICS)
        root_sha = self.artifacts[NUMERICS]
        report = self.numerical_report()
        return root, root_sha, report["value_sha256"]

    def numerical_report(self):
        report = read_json(self.file(NUMERICAL_REPORT))
        closure = report["admission_closure"]
        recorded = closure["receipts"]
        if (report["schema"] != "hadronization_independent_numerical_report_v1"
                or closure["schema"] != "hadronization_independent_sample_admission_v1"
                or closure["qualification"] != "INDEPENDENT_SAMPLE_DOMAIN_CLOSED"
                or report["numerics_root_sha256"] != self.artifacts[NUMERICS]
                or report["definition_sha256"] != self.definition_sha
                or closure["definition_sha256"] != self.definition_sha
                or report["campaign_uuid"] != self.campaign_uuid
                or closure["campaign_uuid"] != self.campaign_uuid
                or set(recorded) != {"generate", "analyze", "query", "merge"}
                or FAMILY_MANIFEST in self.artifacts
                and report["family_products_sha256"] != self.artifacts[FAMILY_MANIFEST]):
            raise ValueError("saved numerical report differs from the accepted sample or products")
        for name, digest in recorded.items():
            check_digest(digest, f"recorded {name} receipt")
        for name in ("value_sha256", "family_products_sha256"):
            check_digest(report[name], name)
        return report

    def family_inputs(self):
        if FAMILY_MANIFEST not in self.artifacts:
            return {}
        path = self.file(FAMILY_MANIFEST)
        manifest = read_json(path)
        closure = self.numerical_report()["admission_closure"]
        if (set(manifest["files"]) != FAMILY_MEMBERS
                or manifest["runtime_map_sha256"] != closure["grouping_recipe_sha256"]
                or manifest["source_sha256"] != closure["collection_index_sha256"]
                or manifest["content_sha256"] != closure["collection_scientific_identity_sha256"]):
            raise ValueError("saved family grouping differs from the numerical report")
        for name, fact in manifest["files"].items():
            member = f"numerical/family-products/{name}"
            if (self.artifacts.get(member) != fact["sha256"]
                    or self.file(member).stat().st_size != fact["bytes"]):
                raise ValueError(f"saved family product differs from its manifest: {name}")
        return {"family_products": path.parent, "family_manifest_sha256": self.artifacts[FAMILY_MANIFEST]}

    def has_family(self):
        return FAMILY_MANIFEST in self.artifacts and all(
            f"numerical/family-products/{name}" in self.artifacts for name in FAMILY_MEMBERS)

    def available_roles(self, value=None, style=None):
        from pipeline.plot import run

        payload = self.read() if value is None else value
        config, _ = run.checked_plot_config(style or self.plot_style() or run.sample_plot_config(payload))
        context, adapter = run.cold_drawing_inputs(payload, config)
        _, pages = run.independent_drawing_scope(
            payload, context, adapter, config, has_family=self.has_family())
        roles = {}
        for name, role in pages:
            roles.setdefault(role, []).append(name)
        return roles

    def role_listing(self, value=None, style=None):
        return {"available_figure_roles": self.available_roles(value, style),
                "shipped_figure_roles": self.shipped_roles()}

    def plot_inputs(self, roles, verification=False):
        root, root_sha, value_sha = self.numerical()
        args = dict(numerics_root=root, expected_root_sha256=root_sha,
                    expected_value_sha256=value_sha, _sample_independent=True,
                    _has_saved_family=self.has_family(),
                    _saved_family_inputs=self.family_inputs,
                    _result_source_sha256=self.manifest_sha)
        style = self.plot_style()
        if style is not None:
            args["plot_config"] = style
        return args


class SampleResults(IndependentResults):
    """Authenticate the saved reduction without traversing raw storage."""

    package_backed = False

    def __init__(self, source, manifest_sha=None):
        self.directory = sample_path(Path(source))
        locator = artifact_path(self.directory, "receipts/reduce.json")
        self.trust = "supplied_reduce_receipt_pin" if manifest_sha is not None else "local_reduce_receipt"
        self.manifest_sha = sha(locator) if manifest_sha is None else manifest_sha
        self.definition, self.definition_sha = read_definition(self.directory)
        self.campaign_uuid = self.definition["campaign_uuid"]
        self.receipt = accepted_receipt(self.directory, self.definition_sha, "reduce", self.manifest_sha)
        self.artifacts = self.receipt["artifacts"]
        _, self.revision = accepted_revision(self.directory, self.definition_sha, "reduce", self.receipt)

    def file(self, name):
        path = artifact_path(self.directory,name)
        if name not in self.artifacts or not path.is_file() or sha(path) != self.artifacts[name]:
            raise ValueError(f'sample numerical artifact differs from the reduce receipt: {name}')
        return path

    def numerical_report(self):
        report = super().numerical_report()
        closure = report["admission_closure"]
        if (closure["revision_sha256"] != self.receipt["revision_sha256"]
                or closure["source_commit"] != self.revision["source_commit"]
                or any(closure["receipts"][parent] != digest
                       for parent, digest in self.receipt["parents"].items())):
            raise ValueError("saved numerical report differs from the reduce revision or recorded parents")
        return report

    def verify_bytes(self):
        self.numerical()
        self.family_inputs()
        revision_name = self.receipt.get("revision_artifact", "stage-attempts/reduce/revision.json")
        require_inventory(self.receipt, {NUMERICS, NUMERICAL_REPORT, FAMILY_MANIFEST, revision_name,
            *(f"numerical/family-products/{name}" for name in FAMILY_MEMBERS)})
        return len(self.artifacts)

    def plot_style(self):
        return None

    def shipped_roles(self):
        return {}


class IndependentPackageResults(IndependentResults):
    def __init__(self, source, manifest_sha):
        self.directory = sample_path(Path(source))
        self.manifest_sha = manifest_sha
        locator = artifact_path(self.directory,'manifest.json')
        check_digest(manifest_sha, "independent package manifest")
        if sha(locator) != manifest_sha:
            raise ValueError('portable independent results need their trusted manifest SHA-256')
        self.manifest = read_json(locator)
        if (self.manifest['schema'] != INDEPENDENT_PACKAGE_SCHEMA or
                self.manifest['state'] != 'EXACT_PORTABLE_FILESET'):
            raise ValueError('independent results package schema differs')
        self.definition_sha = self.manifest["definition_sha256"]
        self.campaign_uuid = self.manifest["campaign_uuid"]
        check_digest(self.definition_sha, "package definition")
        identity = uuid.UUID(self.campaign_uuid)
        if str(identity) != self.campaign_uuid or identity.version != 4:
            raise ValueError("independent package campaign UUID differs")
        parents = self.manifest["upstream_receipts"]
        if set(parents) != set(PARENTS["package"]):
            raise ValueError("independent package needs the reduce and plot receipt pins")
        for parent, digest in parents.items():
            check_digest(digest, f"packaged {parent} receipt")
        files = self.manifest["files"]
        self.artifacts = {}
        for name, fact in files.items():
            path = Path(name)
            if (path.is_absolute() or ".." in path.parts or path.as_posix() != name
                    or name in {".", "manifest.json"} or set(fact) != {"sha256", "bytes"}
                    or type(fact["bytes"]) is not int or fact["bytes"] <= 0):
                raise ValueError(f"invalid independent package member: {name}")
            check_digest(fact["sha256"], name)
            self.artifacts[name] = fact["sha256"]
        if self.manifest["plot_config"] != {"path": "presentation/plot.json"}:
            raise ValueError("independent package style locator differs")
        mandatory = {NUMERICS, NUMERICAL_REPORT, "presentation/plot.json", "plot-style.json",
                     "figures/manifest.json", "figures/drawing-record.tsv.gz", "figures/canvases.root"}
        if not mandatory <= files.keys() or files["presentation/plot.json"] != files["plot-style.json"]:
            raise ValueError("independent package is missing mandatory saved products or its accepted style")
        family = {name for name in files if name.startswith("numerical/family-products/")}
        if family and family != {FAMILY_MANIFEST,
                                 *(f"numerical/family-products/{name}" for name in FAMILY_MEMBERS)}:
            raise ValueError("independent package has an incomplete declared family product set")

    def plot_style(self):
        return self.file("presentation/plot.json")

    def shipped_roles(self):
        return super().roles()

    def verify_bytes(self):
        count = super().verify_bytes()
        self.numerical_report()
        self.family_inputs()
        figures = self.figure_manifest()
        files = self.manifest["files"]
        expected_figures = {"figures/manifest.json"}
        for fact in figures["files"]:
            name = "figures/" + fact["name"]
            if name in expected_figures or files.get(name) != {
                    "bytes": fact["bytes"], "sha256": fact["sha256"]}:
                raise ValueError(f"independent package drawing binding differs: {name}")
            expected_figures.add(name)
        shipped = self.shipped_roles()
        pages = {page for names in shipped.values() for page in names}
        images = {f"figures/{kind}/{Path(page).stem}.{extension}"
                  for page in pages for kind, extension in (("pdfs", "pdf"), ("pngs", "png"))}
        if (expected_figures != {name for name in files if name.startswith("figures/")}
                or not pages or pages != set(figures["resolved_pages"])
                or set(shipped) != set(figures["roles"])
                or len(pages) != len(figures["resolved_pages"])
                or sum(map(len, shipped.values())) != len(pages)
                or images != {name for name in expected_figures
                              if name.startswith(("figures/pdfs/", "figures/pngs/"))}
                or figures["plot_config_sha256"] != self.artifacts["presentation/plot.json"]
                or figures["numerics_root"]["sha256"] != self.artifacts[NUMERICS]
                or "baryon_meson_comparison" in figures and FAMILY_MANIFEST not in files):
            raise ValueError("independent package saved figures differ from their prerequisites")
        return count


def open_results(source='published', manifest_sha=None):
    if source != 'published' and (Path(source)/'definition.json').is_file():
        return SampleResults(source,manifest_sha)
    if source != 'published' and manifest_sha:
        locator = artifact_path(sample_path(Path(source)),'manifest.json')
        if sha(locator) == manifest_sha and read_json(locator).get('schema') == INDEPENDENT_PACKAGE_SCHEMA:
            return IndependentPackageResults(source,manifest_sha)
    return SavedResults(source,manifest_sha)


def export_selection(value, roles=(), tunes=(), quantities=(), triggers=(), associates=(), *, allow_empty=False):
    """Export saved point keys and their signed, jointly keyed covariance factors."""
    from pipeline.reduce.balance import published
    from pipeline.reduce.balance.analysis import _published_blocks
    from pipeline.reduce.balance.estimator import pair_support, with_support

    paper = value["science_content_sha256"] == published.PUBLISHED_SCIENCE_SHA256
    exposures = {}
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
        row = {field: point[field] for field in (
            "semantic_id", "key", "units", "center", "center_status",
            "standard_error", "variance", "uncertainty_status", "reasons")}
        if (paper and curve["role_id"] in published.ROLES
                and curve["quantity"] == "os_minus_ss_per_trigger"):
            key = curve["tune_id"], curve["class_id"], curve["trigger_pdg"]
            row["support_status"] = pair_support(_published_blocks(point, key, exposures))
            row = with_support(row)
        points.append(row)
    if not points and not allow_empty:
        raise ValueError("no saved numerical points match the requested filters")
    indexes = {json.dumps(point["key"], sort_keys=True): point for point in points}
    factors = []
    for group in value["covariance"]:
        slots = [(slot, indexes.get(json.dumps(key, sort_keys=True)))
                 for slot, key in enumerate(group["ordered_point_keys"])]
        slots = [(slot, point) for slot, point in slots if point is not None]
        for slot, point in slots:
            supported = point.get("support_status") != "ZERO_SUPPORT"
            valid = group["valid_mask"][slot] and supported
            factors.append({
                "group_id": group["id"], "slot": slot, "semantic_id": point["semantic_id"],
                "valid": valid,
                "families": [export_family(family, slot, valid, supported=supported)
                             for family in group["independent_families"]],
            })
    return {
        "schema": "hadronization_saved_points_v1",
        "value_encoding": "binary64 hexadecimal or null",
        "science_content_sha256": value["science_content_sha256"],
        "points": points, "covariance": factors,
    }


def export_family(family, slot, point_valid, *, supported=True):
    usable = supported and family["usable_mask"][slot]
    factors = [None] * len(family["block_ids"])
    if 'signed_factors' in family:
        return {
            "tune": family["tune_id"], "source_family_sha256": family["source_family_digest"],
            "usable": usable, "block_ids": family["block_ids"], "total_events": family["total_events"],
            "group_events": family["group_events"],
            "leaves": [row[slot] for row in family["complements"]],
            "factors": [row[slot] for row in family["signed_factors"]] if supported else factors,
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


def inspect_root(path, tree=None, limit=0):
    """List ROOT objects without deserialising the point archive or drawing a GUI."""
    import ROOT as root
    root.gROOT.SetBatch(True)
    f = root.TFile.Open(str(path), 'READ')
    if not f or f.IsZombie():
        raise ValueError(f'unreadable ROOT file: {path}')
    try:
        if not tree:
            return {key.GetName(): key.GetClassName() for key in f.GetListOfKeys()}
        t = f.Get(tree)
        if not t or not t.InheritsFrom('TTree'):
            raise ValueError(f'unknown tree {tree!r}, omit --tree to list keys')
        fields = [b.GetName() for b in t.GetListOfBranches()]
        rows = []
        for i in range(min(limit, t.GetEntries())):
            t.GetEntry(i)
            record = {}
            for field in fields:
                value = getattr(t, field)
                if field+'_present' in fields and not getattr(t, field+'_present'):
                    value = None
                record[field] = value if value is None or isinstance(value, (int, float, str)) else str(value)[:160]
            rows.append(record)
        return dict(tree=tree, entries=t.GetEntries(), branches=fields, preview=rows)
    finally:
        f.Close()


def export_points(saved, args):
    from pipeline.reduce.balance import observables as points
    args.tune = [t.upper() for t in args.tune]
    has_balance = points.INPUT in getattr(saved, 'manifest', {}).get('files', {})
    ordinary = [r for r in args.role if r not in points.ROLES]
    companion = has_balance and (not args.role or set(args.role).intersection(points.ROLES))
    if not has_balance and len(ordinary) != len(args.role):
        raise ValueError('source lacks the requested full-flavour quantities')
    only_signed = has_balance and args.quantity and set(args.quantity) <= points.QUANTITIES
    if ordinary or not (args.role or only_signed):
        value = export_selection(saved.read(), ordinary, args.tune, args.quantity,
                                 args.trigger, args.associate, allow_empty=bool(companion))
    else:
        science = read_json(saved.file('figures/manifest.json'))['balance']['science_content_sha256']
        value = dict(schema='hadronization_saved_points_v1', points=[], covariance=[],
                     value_encoding='binary64 hexadecimal or null', science_content_sha256=science)
    if companion:
        value['points'].extend(points.selected(saved, args))
        value['balance_sha256'] = saved.manifest['files'][points.INPUT]['sha256']
    if not value['points']:
        raise ValueError('no saved numerical points match the requested filters')
    return value


def add_source(parser, default="published"):
    parser.add_argument("--results", default=default, metavar="SOURCE",
                        help="published (default), an independent sample, or a portable package")
    parser.add_argument("--result-manifest-sha256", "--sha256",
                        help=RESULT_PIN_HELP)


def add_parser(sub):
    results = sub.add_parser("results", help="inspect and export saved numerical results")
    commands = results.add_subparsers(dest="results_command", required=True)
    for name in ("list", "inspect", "verify", "export"):
        parser = commands.add_parser(name)
        add_source(parser)
        if name == "list":
            parser.add_argument("--legacy-roles", action="store_true",
                                help="group the signed paper pages together")
        if name == "inspect":
            source = parser.add_mutually_exclusive_group()
            source.add_argument("--file", default=NUMERICS, help="ROOT member path within the selected package")
            source.add_argument("--root-file", type=Path, help="inspect a local ROOT file directly")
            parser.add_argument("--tree", help="list branches and entry count of a tree")
            parser.add_argument("--rows", type=int, default=0, help="preview up to 20 entries")
        if name == "export":
            parser.add_argument("--role", action="append", default=[])
            parser.add_argument("--tune", action="append", default=[])
            parser.add_argument("--quantity", action="append", default=[])
            parser.add_argument("--trigger", action="append", type=int, default=[])
            parser.add_argument("--associate", action="append", type=int, default=[])
            parser.add_argument("--output", type=Path, required=True)


def command(args):
    try:
        direct = args.results_command == "inspect" and args.root_file is not None
        saved = None if direct else open_results(args.results, args.result_manifest_sha256)
        if args.results_command == "inspect":
            if direct and (args.results != "published" or args.result_manifest_sha256):
                raise ValueError('use --root-file alone for local inspection')
            if not 0 <= args.rows <= 20 or (args.rows and not args.tree):
                raise ValueError('use --tree NAME with --rows between 0 and 20')
            value = inspect_root(args.root_file if direct else saved.file(args.file), args.tree, args.rows)
        elif args.results_command == "list":
            counts = {}
            def append(row):
                role = counts.setdefault(row["role_id"], {"points": 0, "tunes": set(), "quantities": set()})
                role["points"] += 1
                role["tunes"].add(row["tune_id"])
                role["quantities"].add(row["quantity"])
            if isinstance(saved, IndependentResults):
                payload = saved.read()
                for item in payload["points"]:
                    append(item["key"]["curve"])
                roles = saved.role_listing(payload)
            else:
                with saved.file("numerical/exports/points.csv").open(newline="",encoding="utf-8") as stream:
                    for row in csv.DictReader(stream):
                        append(row)
                from pipeline.reduce.balance import observables as points
                if points.INPUT in saved.manifest['files']:
                    for (tune, _, _), role, quantity, _, _ in points.records(saved):
                        append(dict(tune_id=tune, role_id=role, quantity=quantity))
                roles = {"figure_roles": saved.figure_roles(legacy=args.legacy_roles),
                         "root_files": sorted(n for n in saved.manifest['files'] if n.endswith('.root'))}
            value = {"numerical_roles": {
                key: {field: sorted(item) if isinstance(item, set) else item
                      for field, item in role.items()} for key, role in counts.items()},
                **roles}
        elif args.results_command == "verify":
            value = {"manifest_sha256": saved.manifest_sha,
                     "verified_files": saved.verify_bytes()}
            if isinstance(saved, (SampleResults,IndependentPackageResults)):
                payload = saved.read()
                value["verified_numerical_points"] = len(payload["points"])
                value["science_content_sha256"] = payload["science_content_sha256"]
                value["verification_scope"] = ("saved_numerical_products" if isinstance(saved, SampleResults)
                                                else "portable_file_set_and_saved_numerical_products")
                value["trust"] = getattr(saved, "trust", "supplied_package_manifest_pin")
        else:
            saved.guard_write_destinations(args.output)
            if args.output.exists() or args.output.is_symlink():
                raise ValueError(f"export output already exists: {args.output}")
            value = export_points(saved, args)
            value["result_manifest_sha256"] = saved.manifest_sha
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False)
                stream.write("\n")
            value = {"output": str(args.output), "points": len(value["points"])}
        print(json.dumps(value, indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, ImportError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
