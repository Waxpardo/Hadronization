#!/usr/bin/env python3
"""Draw and verify numerical ROOT results without recomputing scientific quantities.

Charged primaries, pair yields and signed spectra use the selections and uncertainties
stored in the numerical input. All drawing helpers remain importable here for existing
callers. New code can import their focused modules directly."""

import argparse
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# The launcher executes this file by absolute path, including from outside the checkout.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipeline.plot.captions import (
    CORRELATION_CENTER_ONLY_DISCLOSURE, P1_WITHHELD_SE_DISCLOSURE, TARGET_CAMPAIGN,
    TARGET_CAMPAIGN_SHA256, activity_proxy_caption, add_publication_captions,
    apply_cold_page_style, body_text_pixels, correlation_y_title, exact_particle_ratio_title,
    g9_science_caption, generator_display_name, p1_ratio_uncertainty_note, p1_uncertainty_display,
    paper_width_cm, sample_caption, scientific_caption_lines, species_latex_label,
    target_analysis_caption, tune_display_name,
)
from pipeline.plot.comparisons import (
    COMPANION_PAGES, COMPANION_ROLES, add_baryon_meson_comparison, add_trigger_comparison,
    baryon_meson_comparison_page, sample_comparison_recipes, supports_sample_comparisons,
    trigger_comparison_page,
)
from pipeline.plot.drawing import drawing_plan
from pipeline.plot.files import (
    ROOT, atomic_json, canonical, deterministic_gzip, exact_keys, fsync_directory, fsync_file,
    json_file, page_stem, regular_file, reject_symlink_components, relative_artifact_name, sha_bytes,
    sha_file, verify_flat_fileset, verify_nested_fileset, write_payload,
)
from pipeline.plot.images import (
    IMAGE_LAYOUT, PNG_POLICY, canonical_export_pdf, canonical_root_pdf, export_page_images,
    image_pair_records, pdf_export_runtime, pdf_page_geometry, png_export_runtime, png_info,
    publication_pdf, rasterize_pdf, verify_page_images, verify_pdf_fonts, verify_png_export,
)
from pipeline.plot.inputs import (
    PLOT_CONFIG, checked_plot_config, cold_drawing_inputs, sample_plot_config,
)
from pipeline.plot.layout import (
    _padded_range, add_correlation_scale_labels, annotation_box, apply_display_limits,
    apply_tune_ratio_scale, boxes_overlap, join_paired_columns, join_ratio_pads,
    move_annotation_blocks_from_panel_labels, nested_inset_geometry,
    panel_label_left_inset_pixels, panel_label_pixels, panel_label_reserved_box,
    reserve_annotation_headroom, reserve_correlation_scale_headroom,
    reserve_panel_label_data_headroom, reserve_spectrum_tune_key,
    synchronize_complete_comparison_y_ranges, synchronize_paired_y_ranges, tlatex_visible_units,
    verify_common_comparison_y_ranges,
)
from pipeline.plot.records import (
    INDEPENDENT_NUMERICS, NATIVE_NUMERICS, TYPED_POINT_FIELDS, _render_numbers,
    checked_charm_recipe_binding, checked_paper_pair_profile, compact_paper_status_note,
    decimal_number, g9_signed_species, partial_numerics, selected_panel_status,
    synthetic_provenance, typed_panel_status, typed_point_rows,
)
from pipeline.plot.renderer import (
    CANVAS_NAME, DRAWING_SCHEMA, RECORD_NAME, RENDERER_SOURCE, RENDERER_WORK, build_lock,
    build_renderer, cached_build, canonical_root_archive, command_tokens, drawing_payload,
    load_module, normalized_drawing_record, runtime_module, verify_canvas_archive,
    verify_canvas_page_inventory, verify_renderer_build,
)
from pipeline.plot.review import review_packet_coverage, review_uncertainty_presentation
from pipeline.plot.spectra import g9_drawing_pages
from pipeline.plot.views import (
    SPECIES_DISPLAY_ORDER, _panel_key, _series_identity, activity_emphasis,
    activity_lines_without_markers, balancing_species_views, baryon_meson_views,
    canonical_page_name, categorical_display_x, checked_category_order,
    checked_p1_occupied_support, checked_tune_ratio_layout, correlation_display_scale,
    correlation_reference_partners, focused_extreme_pages, identified_correlation_rows,
    p1_reference_display_high, resolved_class_styles, selected_extreme_class_ids,
    species_display_order, tune_separated_activity_pages, tune_separated_baryon_meson_page,
)


FIGURE_SCHEMA = "hadronization_cold_plot_render_v2"
SUBSET_FIGURE_SCHEMA = "hadronization_cold_plot_subset_v1"
ROLE_SUBSET_VERSION = "1.0.0"
PAGE_SUBSET_VERSION = "1.1.0"
VERIFIER_ATTESTATIONS = "verifier-attestations"
RESULT_PIN_HELP = "trusted SHA-256 of a package manifest or a sample reduce receipt"


def balance_api():
    from pipeline.plot import balance as workflow
    return workflow


def render_artifacts(pages):
    paths = list((pages / 'pdfs').glob('*.pdf')) + list((pages / 'pngs').glob('*.png'))
    pdfs = {p.stem for p in paths if p.suffix == '.pdf'}
    pngs = {p.stem for p in paths if p.suffix == '.png'}
    if not pdfs or pdfs != pngs:
        raise ValueError('PDF/PNG stem correspondence differs')
    paths += [pages / CANVAS_NAME, pages / RECORD_NAME]
    if (pages / 'balance.json.gz').exists():
        api = balance_api()
        paths.append(pages / api.INPUT)
        paths.extend(pages / 'tables' / (key+'.csv') for key in api.TABLES)
    for name in ('trigger-comparison.root', 'baryon-meson-comparison.root',
                 'baryon-meson-comparison.csv'):
        companion = pages / name
        if companion.exists():
            paths.append(companion)
    verify_nested_fileset(pages, sorted(
        [p.relative_to(pages).as_posix() for p in paths] +
        (['manifest.json'] if (pages / 'manifest.json').exists() else [])), 'cold plots')
    return sorted(paths)


def promote_render_pages(pages, output):
    """Publish both image directories and companions before the verified manifest."""
    paths = render_artifacts(pages)
    output.mkdir(mode=0o700)
    try:
        for name in IMAGE_LAYOUT.values():
            (output / name).mkdir(mode=0o700)
        if (pages / 'tables').exists():
            (output / 'tables').mkdir(mode=0o700)
        for path in paths:
            regular_file(path, "staged render page")
            target = output / path.relative_to(pages)
            os.link(str(path), str(target))
            fsync_file(target)
        if (output / 'tables').exists():
            fsync_directory(output / 'tables')
        for name in IMAGE_LAYOUT.values():
            fsync_directory(output / name)
        fsync_directory(output)
        if os.environ.get("HADRONIZATION_RENDER_FAIL_BEFORE_MANIFEST") == "1":
            raise ValueError("injected interruption before render manifest commit")
        os.link(str(pages / "manifest.json"), str(output / "manifest.json"))
        fsync_directory(output)
        fsync_directory(output.parent)
    except Exception:
        if output.exists():
            shutil.rmtree(str(output))
            fsync_directory(output.parent)
        raise


def cold_numerics(args):
    """Read the numerical ROOT once, with trusted physical and logical digests."""
    path = ROOT / "pipeline/reduce/archive.py"
    if not path.is_file():
        raise ValueError("numerical ROOT reader is missing from this source tree")
    from pipeline.reduce import archive
    if Path(archive.__file__).resolve() != path.resolve():
        raise ValueError("numerical ROOT reader resolves outside this source tree")
    if not hasattr(archive, "read"):
        raise ValueError("numerical ROOT reader lacks read(source, work, hashes)")
    reject_symlink_components(args.work_dir, "plot work directory")
    args.work_dir.mkdir(parents=True, exist_ok=True)
    return archive.read(args.numerics_root, args.work_dir,
                        args.expected_root_sha256,
                        args.expected_value_sha256)


def drawing_presentation_scope(config, plan):
    exclusions = {}
    for _, reason in plan["exclusions"]:
        exclusions[reason] = exclusions.get(reason, 0) + 1
    return {
        "correlation_view": config["layout"]["correlation_view"],
        "correlation_display_scales": config["layout"].get("correlation_display_scales", {}),
        "paper_trigger_pdgs": config["presets"]["paper_default"]["trigger_pdgs"],
        "baryon_meson_trigger_pdgs": config["presets"]["paper_default"]["baryon_meson_trigger_pdgs"],
        "exclusion_counts": exclusions,
    }


def drawing_source_files(payload_schema, companions, *, plot_tree=None):
    """Use the current inventory for rendering, or the authorized Git layout on recovery."""
    # V1 kept all drawing helpers in run.py. V2 requires the entire split, even
    # when only some modules survive in the tree. Both use the same manifest schema.
    names = {"pipeline/plot/run.py", RENDERER_SOURCE, "pipeline/reduce/archive.py",
             "pipeline/reduce/typed_nodes.py", "pipeline/reduce/projection.py"}
    modules = ("captions", "comparisons", "drawing", "files", "images", "inputs",
               "layout", "records", "renderer", "spectra", "views")
    split = {f"pipeline/plot/{module}.py" for module in modules}
    if plot_tree is None or not split.isdisjoint(plot_tree):
        names.update(split)
        names.add("pipeline/generate/runtime.py")
    if payload_schema in NATIVE_NUMERICS:
        names.add("pipeline/reduce/archive_v4.py")
    if "trigger_comparison" in companions:
        names.update(("pipeline/reduce/trigger_comparison.py", "pipeline/reduce/statistics.hpp"))
    if "baryon_meson_comparison" in companions:
        names.update(("pipeline/reduce/baryon_meson_comparison.py", "pipeline/reduce/family_products.py",
                      "pipeline/reduce/statistics.hpp", "config/heavy-hadron-classification.json"))
        if payload_schema == INDEPENDENT_NUMERICS:
            names.add("pipeline/reduce/family_product_stream.hpp")
    return sorted(names)


def _figure_identity(args):
    if getattr(args, "page", None):
        return SUBSET_FIGURE_SCHEMA, PAGE_SUBSET_VERSION, "VERIFIED_SELECTED_FIGURES"
    if getattr(args, "role", None):
        return SUBSET_FIGURE_SCHEMA, ROLE_SUBSET_VERSION, "VERIFIED_SELECTED_FIGURES"
    return FIGURE_SCHEMA, "2.0.0", "COMPLETE"


def cold_render_manifest(args, payload, config, config_sha, build, plan,
                         pages, record, pdf_export, png_export):
    files = []
    for path in render_artifacts(pages):
        regular_file(path, "cold plot artifact")
        files.append({"name": path.relative_to(pages).as_posix(), "bytes": path.stat().st_size,
                      "sha256": sha_file(path)})
    schema, version, state = _figure_identity(args)
    result = {
        "schema": schema, "version": version, "state": state,
        "image_layout": IMAGE_LAYOUT,
        "campaign_state": payload["campaign_state"],
        "presentation_state": (
            "TEST_ONLY_SYNTHETIC" if synthetic_provenance(payload) else
            "TEST_ONLY_PARTIAL" if payload["campaign_state"] == "PARTIAL_SAMPLE"
            else "INDEPENDENT_SAMPLE_COMPLETE" if payload["schema"] == INDEPENDENT_NUMERICS
            else "FULL_ACCEPTED_CAMPAIGN"),
        "numerics_root": {
            "logical_name": "numerics.root",
            "payload_schema": payload["schema"],
            "sha256": args.expected_root_sha256,
            "bytes": args.numerics_root.stat().st_size,
            "value_sha256": args.expected_value_sha256,
            "science_content_sha256": payload["science_content_sha256"]},
        "plot_config_sha256": config_sha,
        "presentation_scope": drawing_presentation_scope(config, plan),
        "target_campaign": ({"logical_name":"data/campaign.json",
                            "sha256":TARGET_CAMPAIGN_SHA256,
                            "bytes":TARGET_CAMPAIGN.stat().st_size}
                            if synthetic_provenance(payload) or
                            payload['request_echo']['sources']['campaign_id']==
                            'HF_RUN3_V1' else None),
        "renderer_build": build,
        "pdf_export": pdf_export,
        "png_export": png_export,
        "image_pairs": image_pair_records(pages),
        "drawing_record_sha256": sha_bytes(record),
        "roles": [item["role_id"] for item in
                  payload["request_echo"]["scope"]["roles"]],
        "files": files,
        "filesystem_set": sorted([item["name"] for item in files] +
                                 ["manifest.json"]),
    }
    if payload["schema"] == INDEPENDENT_NUMERICS:
        result["roles"] = list(dict.fromkeys(page["role"] for page in plan["pages"]))
        result["resolved_pages"] = [page["filename"] for page in plan["pages"]]
        result["comparison_exclusions"] = payload["comparison_exclusions"]
        result["unavailable_views"] = plan["unavailable_views"]
        if getattr(args, "_result_source_sha256", None):
            result["result_source_sha256"] = args._result_source_sha256
    if getattr(args, "role", None):
        result.update(roles=args.role,
                      resolved_pages=[page["filename"] for page in plan["pages"]])
    comparison = getattr(args, '_comparison', None)
    if comparison is not None:
        result['trigger_comparison'] = {
            'path': 'trigger-comparison.root',
            'sha256': sha_file(pages / 'trigger-comparison.root'),
            'value_sha256': sha_bytes(canonical(comparison).encode('ascii')),
            'recipe_sha256': comparison['recipe_sha256']}
    baryon_meson = getattr(args, '_baryon_meson', None)
    if baryon_meson is not None:
        result['baryon_meson_comparison'] = {
            'path': 'baryon-meson-comparison.root',
            'sha256': sha_file(pages / 'baryon-meson-comparison.root'),
            'value_sha256': sha_bytes(canonical(baryon_meson).encode('ascii')),
            'csv_path': 'baryon-meson-comparison.csv',
            'csv_sha256': sha_file(pages / 'baryon-meson-comparison.csv'),
            'recipe_sha256': baryon_meson['recipe_sha256'],
            'family_manifest_sha256': baryon_meson['family_manifest_sha256']}
    balance = getattr(args, '_balance', None)
    if balance is not None:
        result["balance"] = balance
        if not getattr(args, 'role', None):
            result["roles"].append(balance['role'])
        else:
            result["resolved_pages"].extend(balance['pages'])
    result["source_sha256"] = {name: sha_file(ROOT / name)
                               for name in drawing_source_files(payload["schema"], result)}
    return result


def independent_drawing_scope(payload, context, adapter, config, roles=None, *, has_family):
    """Resolve the page domain without rendering or reading any drawing output."""
    plan = drawing_plan(context, adapter, config)
    pages = [(page["filename"], page["role"]) for page in plan["pages"]]
    if supports_sample_comparisons(payload):
        for role, recipe in COMPANION_ROLES.items():
            if recipe != "baryon_meson_comparison" or has_family:
                pages.append((COMPANION_PAGES[role], role))
    if roles:
        if len(roles) != len(set(roles)):
            raise ValueError("duplicate figure role; select each role only once")
        available = {role for _, role in pages}
        unknown = set(roles) - available
        if "balancing.baryon_meson.all_triggers" in unknown and not has_family:
            raise ValueError("baryon/meson comparison requires saved family products")
        if unknown.intersection(COMPANION_ROLES):
            raise ValueError("comparison figures require the inclusive four-trigger numerical scope")
        if unknown:
            raise ValueError("unavailable independent figure role(s): " + ", ".join(sorted(unknown))
                             + "; use plot list")
        plan["pages"] = [page for page in plan["pages"] if page["role"] in roles]
        pages = [(name, role) for name, role in pages if role in roles]
    return plan, pages


def _resolve_pages(requested, catalogue):
    """Resolve exact PDF/PNG filenames and stems to canonical PDF names and roles."""
    if not isinstance(requested, list) or not requested:
        raise ValueError("empty or malformed page selection")
    selected = set()
    for token in requested:
        name = page_stem(token) + ".pdf"
        if name in selected:
            raise ValueError("duplicate figure page: " + name)
        selected.add(name)
    pages = {}
    for name, role in catalogue:
        if name in selected:
            if name in pages:
                raise ValueError("ambiguous figure page: " + name)
            pages[name] = role
    unknown = selected - pages.keys()
    if unknown:
        raise ValueError("unknown figure page(s): " + ", ".join(sorted(unknown)) + "; use plot list")
    return pages


def _select_pages(args, catalogue):
    # Catalogue order fixes the drawing and receipt independently of CLI argument order.
    args._page_roles = _resolve_pages(args.page, catalogue)
    args.role = list(dict.fromkeys(args._page_roles.values()))


def _select_saved_pages(args, saved):
    """Resolve paper pages against the recipes that will draw them."""
    roles = saved.figure_roles(live=True, legacy=True)
    balance = balance_api().ROLE
    if args.role:
        requested = set(args.role)
        if len(args.role) != len(requested):
            raise ValueError("duplicate figure role; select each role only once")
        if requested <= roles.keys():
            return
        # A single balance role denotes an exact page, including in mixed selections.
        singles = {Path(p).stem: [p] for p in roles.get(balance, [])}
        expanded = {**roles, **singles}
        unknown = requested - expanded.keys()
        if unknown:
            raise ValueError("unknown saved figure role(s): " + ", ".join(sorted(unknown))
                             + "; use plot list")
        args.page = [name for role in args.role for name in expanded[role]]
    _select_pages(args, ((name, role) for role, names in roles.items() for name in names))
    args._balance_pages = [name for name, role in args._page_roles.items() if role == balance]


def _filter_pages(plan, requested):
    """Require a one-to-one match of selected page names and their archived roles."""
    pages = [p for p in plan["pages"] if p["filename"] in requested]
    if (len(pages) != len(requested) or
            {p["filename"]: p["role"] for p in pages} != requested):
        raise ValueError("requested page and role differ from the resolved drawing plan")
    plan["pages"] = pages


def selected_drawing_plan(args, payload, context, adapter, config, *, verify=False):
    requested = getattr(args, "role", None) or []
    if getattr(args, "_sample_independent", False):
        plan, pages = independent_drawing_scope(
            payload, context, adapter, config, requested, has_family=args._has_saved_family)
        if getattr(args, "page", None):
            _select_pages(args, pages)
            pages = list(args._page_roles.items())
            plan["pages"] = [p for p in plan["pages"] if p["filename"] in args._page_roles]
        roles = {role for _, role in pages}
        if "balancing.trigger_comparison" in roles:
            add_trigger_comparison(args, payload, context, adapter, config, plan, verify=verify)
        if "balancing.baryon_meson.all_triggers" in roles:
            for name, value in args._saved_family_inputs().items():
                setattr(args, name, value)
            add_baryon_meson_comparison(args, payload, context, adapter, config, plan, verify=verify)
        if [(page["filename"], page["role"]) for page in plan["pages"]] != pages:
            raise ValueError("independent drawing differs from its resolved page domain")
        return plan
    plan = drawing_plan(context, adapter, config)
    if requested:
        if len(requested) != len(set(requested)):
            raise ValueError("duplicate figure role; select each role only once")
        known = {page["role"] for page in plan["pages"]} | set(COMPANION_ROLES)
        if getattr(args, 'balance', None):
            known.add(balance_api().ROLE)
        if set(requested) - known:
            raise ValueError("unknown figure role(s): " + ", ".join(sorted(set(requested) - known))
                             + "; use plot list")
        plan["pages"] = [page for page in plan["pages"] if page["role"] in requested]
    if not requested or "balancing.trigger_comparison" in requested:
        add_trigger_comparison(args, payload, context, adapter, config, plan, verify=verify)
    if not requested or "balancing.baryon_meson.all_triggers" in requested:
        add_baryon_meson_comparison(args, payload, context, adapter, config, plan, verify=verify)
    if requested:
        unavailable = set(requested) - {page["role"] for page in plan["pages"]}
        if getattr(args, 'balance', None):
            unavailable.discard(balance_api().ROLE)
        if unavailable:
            raise ValueError("requested figure requires its saved comparison companion: "
                             + ", ".join(sorted(unavailable)))
    if getattr(args, "page", None):
        _filter_pages(plan, {name: role for name, role in args._page_roles.items()
                             if name not in args._balance_pages})
    return plan


def resolve_cold_inputs(args, *, verify=False):
    explicit_style = args.plot_config is not None
    if getattr(args, "page", None):
        if not getattr(args, "results", None):
            raise ValueError("--page requires --results")
        if getattr(args, "role", None):
            raise ValueError("select either --page or --role")
    args._balance_pages = None
    work_destinations = [args.work_dir, args.work_dir / RENDERER_WORK]
    if verify:
        work_destinations.append(args.work_dir / VERIFIER_ATTESTATIONS)
    if getattr(args, "results", None):
        fields = ("numerics_root", "expected_root_sha256", "expected_value_sha256",
                  "trigger_comparison_root", "expected_trigger_comparison_sha256",
                  "baryon_meson_comparison_root", "expected_baryon_meson_comparison_sha256",
                  "family_products", "family_manifest_sha256", "balance", "expected_balance_sha256")
        if any(getattr(args, field, None) is not None for field in fields):
            raise ValueError("use --results or explicit numerical and companion pins")
        saved = saved_results(args)
        destinations = work_destinations if verify else [*work_destinations, args.output, args.output.parent]
        saved.guard_write_destinations(*destinations)
        # Independent samples have no archived page catalogue. Resolve those pages
        # once the numerical result has been checked, before loading companions.
        if (args.page or args.role) and not hasattr(saved, "available_roles"):
            _select_saved_pages(args, saved)
        requested = getattr(args, "role", None)
        inputs = saved.plot_inputs(requested, verify)
        if verify and saved.package_backed and args.output.resolve() == saved.directory / "figures":
            pin = sha_file(saved.file("figures/manifest.json"))
            if args.expected_manifest_sha256 not in (None, pin):
                raise ValueError("trusted cold render manifest SHA256 differs")
            args.expected_manifest_sha256 = pin
            if inputs.get("_sample_independent"):
                inputs["_result_source_sha256"] = saved.manifest["upstream_receipts"]["reduce"]
        for name, value in inputs.items():
            if name != "plot_config" or args.plot_config is None:
                setattr(args, name, value)
    elif getattr(args, "result_manifest_sha256", None):
        raise ValueError("--result-manifest-sha256 requires --results")
    balance = getattr(args, 'balance', None)
    if bool(balance) != bool(getattr(args, 'expected_balance_sha256', None)):
        raise ValueError("pair --balance with --expected-balance-sha256")
    if explicit_style and getattr(args, "role", None) and args.role == [balance_api().ROLE]:
        raise ValueError("--plot-config is unsupported for full-flavour figures alone")
    if balance:
        reject_symlink_components(balance, "balance")
        regular_file(balance, "full-flavour balance")
        if sha_file(balance) != args.expected_balance_sha256:
            raise ValueError("balance differs from its trusted pin")
        if getattr(args, 'role', None) and balance_api().ROLE not in args.role:
            raise ValueError("balance input supplied without its selected figure role")
    for destination in work_destinations:
        reject_symlink_components(destination, "plot work directory")
    # Recursive mkdir must use the checked destination without discarded prefixes.
    args.work_dir = args.work_dir.resolve()
    if not all(getattr(args, field, None) for field in (
            "numerics_root", "expected_root_sha256", "expected_value_sha256")):
        raise ValueError("pass --results published or a numerical ROOT and its two pins")


def saved_results(args):
    from pipeline.results import open_results
    return open_results(args.results, args.result_manifest_sha256)


def _configured_numerics(args):
    """Default to the admitted D0/D+ recipe unless a supplied or archived style wins."""
    print("Reading and validating the numerical ROOT file and covariance. "
          "This can take several minutes even for one page.", file=sys.stderr, flush=True)
    payload = cold_numerics(args)
    if args.plot_config is None:
        args.plot_config = sample_plot_config(payload)
    config, config_sha = checked_plot_config(args.plot_config)
    return payload, config, config_sha


def render_cold(args):
    """Render persisted coordinates/errors/statuses; never run projection."""
    resolve_cold_inputs(args)
    reject_symlink_components(args.numerics_root, "numerics ROOT")
    reject_symlink_components(args.output, "cold plot output")
    output = args.output.resolve(strict=False)
    if output.exists():
        raise ValueError("no-overwrite cold plot output collision")
    if getattr(args, 'balance', None) and args.role == [balance_api().ROLE]:
        return balance_api().build(args.balance, args.expected_balance_sha256, output,
                                   args.expected_root_sha256, pages=args._balance_pages)
    payload, config, config_sha = _configured_numerics(args)
    pdf_export = pdf_export_runtime()
    png_export = png_export_runtime(pdf_export)
    context, adapter = cold_drawing_inputs(payload, config)
    output.parent.mkdir(parents=True, exist_ok=True)
    print("Preparing the ROOT renderer.", file=sys.stderr, flush=True)
    environment, binary, build = build_renderer(args.work_dir)
    stage = Path(tempfile.mkdtemp(prefix="." + output.name + ".cold-stage-",
                                  dir=str(output.parent)))
    try:
        args._companion_workspace = stage
        plan = selected_drawing_plan(args, payload, context, adapter, config)
        print(f"Drawing {len(plan['pages'])} ROOT page(s).", file=sys.stderr, flush=True)
        record_expected = drawing_payload(plan)
        pages = stage / "pages"
        plan_path = stage / "drawing-plan.tsv"
        record_path = stage / "drawing-record.tsv"
        write_payload(plan_path, record_expected)
        completed = subprocess.run([str(binary), str(plan_path), str(pages),
                                    str(record_path)], env=environment,
                                   capture_output=True, text=True)
        if completed.returncode or completed.stdout.strip() or completed.stderr.strip():
            raise ValueError("cold ROOT drawing failed: " +
                             (completed.stderr or completed.stdout))
        record = record_path.read_bytes()
        if normalized_drawing_record(record) != record_expected:
            raise ValueError("cold ROOT drawing record differs")
        canonical_root_archive(pages / CANVAS_NAME, record)
        verify_canvas_archive(binary, environment, pages, record, args.work_dir)
        export_page_images(pages, [page["filename"] for page in plan["pages"]])
        write_payload(pages / RECORD_NAME, deterministic_gzip(record))
        if getattr(args, '_comparison', None) is not None:
            shutil.copyfile(args._comparison_path, pages / 'trigger-comparison.root')
        if getattr(args, '_baryon_meson', None) is not None:
            from pipeline.reduce import baryon_meson_comparison as comparison_api
            shutil.copyfile(args._baryon_meson_path,
                            pages / 'baryon-meson-comparison.root')
            (pages / 'baryon-meson-comparison.csv').write_bytes(
                comparison_api.csv_bytes(args._baryon_meson))
        if getattr(args, 'balance', None):
            args._balance = balance_api().render(pages, args.balance, args.expected_balance_sha256,
                                                 args.expected_root_sha256, pages=args._balance_pages)
        manifest = cold_render_manifest(args, payload, config, config_sha,
                                        build, plan, pages, record, pdf_export, png_export)
        atomic_json(pages / "manifest.json", manifest)
        verify_cold_files(args, payload, config_sha, build, plan,
                          pages, binary, environment)
        promote_render_pages(pages, output)
        verify_nested_fileset(output, manifest["filesystem_set"], "cold plots")
    finally:
        shutil.rmtree(stage)
    print("COLD_RENDERED OUTPUT={} ROOT_SHA256={} PAGES={}".format(
        output, args.expected_root_sha256,
        sum(name.endswith(".pdf") for name in manifest["filesystem_set"])))
    return payload


def _verify_saved_balance(args, output, api):
    if getattr(args, "balance", None):
        saved = args.balance.read_bytes()
        if args.balance.suffix == ".gz":
            saved = gzip.decompress(saved)
        if saved != gzip.decompress((output / api.INPUT).read_bytes()):
            raise ValueError("balance differs from the saved input")


def verify_cold_files(args, payload, config_sha, build, plan, output,
                      binary, environment):
    expected_manifest = getattr(args, "expected_manifest_sha256", None)
    if expected_manifest is not None and (
            re.fullmatch(r"[0-9a-f]{64}", expected_manifest) is None or
            sha_file(output / "manifest.json") != expected_manifest):
        raise ValueError("trusted cold render manifest SHA256 differs")
    manifest = json_file(output / "manifest.json", "cold plot manifest")
    identity = _figure_identity(args)
    if (tuple(manifest.get(name) for name in ("schema", "version", "state")) != identity
            or manifest.get('image_layout') != IMAGE_LAYOUT):
        raise ValueError('dual-format cold plot schema/layout differs')
    verify_nested_fileset(output, manifest["filesystem_set"], "cold plots")
    expected_pages = {page["filename"] for page in plan["pages"]}
    actual_pages = {path.name for path in (output / 'pdfs').glob("*.pdf")}
    actual_pngs = {path.stem + '.pdf' for path in (output / 'pngs').glob('*.png')}
    if len(expected_pages) != len(plan['pages']):
        raise ValueError("duplicate ROOT page")
    if 'balance' in manifest:
        api = balance_api()
        binding = manifest['balance']
        selected = getattr(args, "_balance_pages", None)
        if (binding["pages"] != list(api.select_pages(selected)) or
                expected_pages.intersection(binding["pages"]) or
                binding['science_content_sha256'] != payload['science_content_sha256'] or
                (getattr(args, 'role', None) and api.ROLE not in args.role)):
            raise ValueError("inconsistent full-flavour page scope")
        api.verify_members(output, binding, args.expected_root_sha256,
                           collection_sha=payload.get("artifact_binding", {}).get("collection_index_sha256"))
        _verify_saved_balance(args, output, api)
        args._balance = binding
        expected_pages.update(binding["pages"])
    elif getattr(args, 'balance', None) or (output/'balance.json.gz').exists():
        raise ValueError("full-flavour binding missing")
    if expected_pages != actual_pages or expected_pages != actual_pngs:
        raise ValueError("cold page role/fileset differs")
    record = gzip.decompress((output / RECORD_NAME).read_bytes())
    if (manifest["drawing_record_sha256"] != sha_bytes(record) or
            normalized_drawing_record(record) != drawing_payload(plan)):
        raise ValueError("cold drawing record/science binding differs")
    original_build = manifest.get("renderer_build")
    verify_renderer_build(original_build, manifest["source_sha256"][RENDERER_SOURCE])
    if original_build["build_identity"] != build["build_identity"] or original_build["build_id"] != build["build_id"]:
        raise ValueError("original renderer execution receipt differs")
    config, _ = checked_plot_config(args.plot_config)
    pdf_export=manifest.get("pdf_export")
    if (not isinstance(pdf_export,dict) or set(pdf_export)!={'policy','ghostscript_version'} or
            pdf_export.get('policy')!='vector_pdf_embedded_fonts_v1' or
            re.fullmatch(r'[0-9]+\.[0-9]+(?:\.[0-9]+)?',str(pdf_export.get('ghostscript_version'))) is None):
        raise ValueError('PDF export receipt differs')
    png_export = manifest.get('png_export')
    verify_png_export(png_export)
    verify_page_images(output, args.work_dir)
    expected = cold_render_manifest(args, payload, config, config_sha,
                                    original_build, plan, output, record, pdf_export, png_export)
    if manifest != expected:
        raise ValueError("cold plot manifest/byte identity differs")
    verify_canvas_archive(binary, environment, output, record, args.work_dir)
    return manifest


def record_verifier_attestation(args, manifest, build, output):
    """Keep this execution separate from the immutable render receipt."""
    receipt = {
        "schema":"hadronization_plot_verifier_attestation_v1",
        "render_manifest_sha256":sha_file(output / "manifest.json"),
        "render_binary_sha256":manifest["renderer_build"]["binary_sha256"],
        "verifier_build_id":build["build_id"],
        "verifier_binary_sha256":build["binary_sha256"],
        "verified_fileset":manifest["filesystem_set"],
    }
    attestation_dir = args.work_dir / VERIFIER_ATTESTATIONS
    reject_symlink_components(attestation_dir, "plot verifier attestations")
    attestation_dir.mkdir(parents=True, exist_ok=True)
    path = attestation_dir / (receipt["render_manifest_sha256"][:20] + "-" +
                              receipt["verifier_binary_sha256"][:20] +
                              ".json")
    if path.exists():
        if json_file(path, "plot verifier attestation") != receipt:
            raise ValueError("verifier attestation collision")
    else:
        atomic_json(path, receipt)
    return {"path":str(path), **receipt}


def verify_review_packet(args):
    reject_symlink_components(args.output, "cold plot output")
    payload, config, config_sha = _configured_numerics(args)
    context, adapter = cold_drawing_inputs(payload, config)
    plan = drawing_plan(context, adapter, config)
    environment, binary, build = build_renderer(args.work_dir)
    output = args.output.resolve()
    manifest = verify_cold_files(args, payload, config_sha, build, plan,
                                 output, binary, environment)
    coverage = review_packet_coverage(plan, context, config)
    print(canonical({**coverage, "verifier_attestation":
                     record_verifier_attestation(args, manifest, build,
                                                 output)}))


def verify_render_cold(args):
    reject_symlink_components(args.output, "cold plot output")
    locator = args.output / "manifest.json"
    manifest = json_file(locator, "cold plot manifest")
    if args.expected_manifest_sha256 and sha_file(locator) != args.expected_manifest_sha256:
        raise ValueError("trusted cold render manifest SHA256 differs")
    standalone = manifest.get("schema") == "hadronization_full_flavour_figures_v1"
    explicit_roles = args.role
    if not args.role and not getattr(args, "page", None):
        if manifest.get("schema") == SUBSET_FIGURE_SCHEMA:
            if manifest["version"] == PAGE_SUBSET_VERSION:
                args.page = manifest["resolved_pages"]
                if not args.page:
                    raise ValueError("empty figure page selection")
            else:
                args.role = manifest["roles"]
        elif standalone:
            args.role = [balance_api().ROLE]
    resolve_cold_inputs(args, verify=True)
    if standalone:
        api = balance_api()
        pages = list(api.select_pages()) if explicit_roles and not args.page else args._balance_pages
        if args.role != [api.ROLE] or (pages is not None and manifest["balance"]["pages"] != pages):
            raise ValueError("incorrect balance role or page selection")
        api.verify(args.output, args.expected_manifest_sha256, args.expected_root_sha256)
        _verify_saved_balance(args, args.output, api)
        print("Full-flavour figures verified")
        return
    payload, config, config_sha = _configured_numerics(args)
    context, adapter = cold_drawing_inputs(payload, config)
    plan = selected_drawing_plan(args, payload, context, adapter, config, verify=True)
    environment, binary, build = build_renderer(args.work_dir)
    manifest = verify_cold_files(args, payload, config_sha, build, plan,
                                 args.output.resolve(), binary, environment)
    attestation = record_verifier_attestation(
        args, manifest, build, args.output.resolve())
    print("COLD_RENDER_VERIFIED OUTPUT={} FILES={}".format(
        args.output.resolve(), len(manifest["filesystem_set"])))
    print(canonical(attestation))


def cold_inputs(parser, *, comparison=True):
    parser.add_argument("--numerics-root", type=Path, required=not comparison)
    parser.add_argument("--expected-root-sha256", required=not comparison)
    parser.add_argument("--expected-value-sha256", required=not comparison)
    if comparison:
        parser.add_argument("--results", metavar="SOURCE",
                            help="published, an independent sample, or a pinned portable package")
        parser.add_argument("--result-manifest-sha256", help=RESULT_PIN_HELP)
        selection = parser.add_mutually_exclusive_group()
        selection.add_argument("--role", "--figure", action="append",
                               help="select a figure role (repeat to add more); see plot list")
        selection.add_argument("--page", action="append",
                               help="exact PDF/PNG filename or stem from plot list (repeatable, requires --results)")
        parser.add_argument('--balance', type=Path, help='full-flavour numerical companion (JSON or gzip)')
        parser.add_argument('--expected-balance-sha256', help='trusted balance digest')
        parser.add_argument('--trigger-comparison-root', type=Path,
                            help='optional numerical ROOT from reduce compare-triggers')
        parser.add_argument('--expected-trigger-comparison-sha256',
                            help='independent physical pin for the trigger comparison')
        parser.add_argument('--baryon-meson-comparison-root', type=Path,
                            help='optional ROOT from reduce compare-baryon-meson')
        parser.add_argument('--expected-baryon-meson-comparison-sha256',
                            help='independent physical pin for the baryon/meson comparison')
        parser.add_argument('--family-products', type=Path,
                            help='verified retained fine/shared numerical products')
        parser.add_argument('--family-manifest-sha256',
                            help='independent physical pin for family-products/manifest.json')
    parser.add_argument("--expected-manifest-sha256",
        help="optional independent manifest pin for verification")
    parser.add_argument("--plot-config", type=Path,
                        help="ROOT presentation settings (unsupported for full-flavour figures alone)")
    parser.add_argument("--work-dir", type=Path, required=True,
                        help="renderer and archive build scratch")
    parser.add_argument("--output", type=Path, required=True,
                        help="figure package root: pdfs/, pngs/ and ROOT/CSV companions")


def parser():
    top = argparse.ArgumentParser(
        prog="hadronization plot",
        description="Draw and verify numerical ROOT results without projection")
    sub = top.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list", help="list available saved figure roles and files")
    listing.add_argument("--results", default="published")
    listing.add_argument("--result-manifest-sha256", help=RESULT_PIN_HELP)
    listing.add_argument("--plot-config", type=Path,
                         help="figure style for independent numerical role discovery")
    cold_render_parser = sub.add_parser(
        "render-cold", help="draw verified numerics.root")
    cold_inputs(cold_render_parser)
    cold_verify_parser = sub.add_parser(
        "verify-render-cold", help="reopen every ROOT canvas and verify bytes")
    cold_inputs(cold_verify_parser)
    review_parser = sub.add_parser(
        "verify-review-packet",
        help="check synthetic figure and signed-spectrum display coverage")
    cold_inputs(review_parser, comparison=False)
    return top


def main():
    args = parser().parse_args()
    try:
        if args.command == "render-cold":
            render_cold(args)
        elif args.command == "verify-render-cold":
            verify_render_cold(args)
        elif args.command == "list":
            saved = saved_results(args)
            roles = (saved.role_listing(style=args.plot_config) if hasattr(saved, "role_listing")
                     else saved.figure_roles(live=True))
            print(json.dumps(roles, indent=2, sort_keys=True))
        else:
            verify_review_packet(args)
        return 0
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.CalledProcessError) as error:
        print("ERROR: {}".format(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
