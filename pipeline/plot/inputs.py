"""Validate plot settings and adapt a verified numerical result to drawing inputs."""

import math
import re
from types import SimpleNamespace

from .captions import sample_caption, target_analysis_caption
from .files import ROOT, canonical, exact_keys, json_file, reject_symlink_components, sha_file
from .records import (
    INDEPENDENT_NUMERICS, NATIVE_NUMERICS, checked_charm_recipe_binding,
    checked_paper_pair_profile, g9_signed_species, partial_numerics, synthetic_provenance,
    typed_point_rows,
)


PLOT_CONFIG = ROOT / "config/plot.json"


def checked_plot_config(path):
    reject_symlink_components(path, "plot presentation config")
    path = path.resolve()
    payload = json_file(path, "plot presentation config")
    exact_keys(payload, {"schema", "version", "families", "presets", "layout",
                         "style_identities"}, "plot presentation config")
    if (payload["schema"] != "hadronization_plot_presentation_v3" or
            payload["version"] != "3.2.0"):
        raise ValueError("plot presentation schema/version differs")
    families = payload["families"]
    required = {"D", "B", "LambdaC", "LambdaB", "Ds", "Bs", "Bc",
                "Sigma", "Xi", "XiPrime", "Omega"}
    if (not isinstance(families, dict) or set(families) != required or
            any(not isinstance(name, str) or not name for name in families)):
        raise ValueError("plot family registry differs")
    seen = set()
    for name, pdgs in families.items():
        if (not isinstance(pdgs, list) or not pdgs or
                any(type(pdg) is not int or pdg == 0 for pdg in pdgs) or
                len(pdgs) != len(set(pdgs)) or
                any(-pdg not in pdgs for pdg in pdgs)):
            raise ValueError("plot family {} is not charge-complete".format(name))
        overlap = seen.intersection(pdgs)
        if overlap:
            raise ValueError("plot family registry duplicates signed PDGs: {}".format(
                sorted(overlap)))
        seen.update(pdgs)
    presets = payload["presets"]
    exact_keys(presets, {"paper_default", "all_central", "all_registered"},
               "plot presets")
    paper = presets["paper_default"]
    exact_keys(paper, {"families", "trigger_pdgs",
                       "baryon_meson_trigger_pdgs"},
               "paper_default preset")
    charm_meson = paper["trigger_pdgs"][0] if (
        isinstance(paper["trigger_pdgs"], list) and
        paper["trigger_pdgs"]) else None
    if (paper["families"] != ["D", "LambdaC", "B", "LambdaB"] or
            charm_meson not in (421, 411) or
            paper["trigger_pdgs"] != [charm_meson, 4122, 521, 5122] or
            paper["baryon_meson_trigger_pdgs"] != [charm_meson, 521]):
        raise ValueError("paper_default family selection differs")
    if (presets["all_central"] != {"selector": "all_central"} or
            presets["all_registered"] != {"selector": "all_registered"}):
        raise ValueError("complete plot presets differ")
    layout = payload["layout"]
    layout_fields = {"axis_padding_fraction", "facet_dimension",
                        "grid_columns_maximum", "maximum_panels_per_page",
                        "shared_legend_reservation", "text_pixel_size",
                        "physical_width_cm", "minimum_body_text_pt",
                        "categorical_tune_dodge", "p1_inset_geometry",
                        "correlation_view", "activity_category_dividers"}
    if 'tune_ratio_y_scale' in layout:
        layout_fields.add('tune_ratio_y_scale')
        if layout['tune_ratio_y_scale'] not in ('linear', 'log'):
            raise ValueError('tune ratio y scale differs')
    if 'correlation_display_scales' in layout:
        layout_fields.add('correlation_display_scales')
        scales = layout['correlation_display_scales']
        if (not isinstance(scales, dict) or
                any(key not in {str(pdg) for pdg in paper['trigger_pdgs']}
                    or type(value) not in (int, float)
                    or not math.isfinite(value) or value <= 0
                    for key, value in scales.items())):
            raise ValueError('correlation display scale differs')
    if 'balancing_species_views' in layout:
        layout_fields.add('balancing_species_views')
        views = layout['balancing_species_views']
        exact_keys(views, {'overview_abs_pdgs', 'expanded_abs_pdgs',
                          'grouping_recipe_sha256'}, 'species views')
        if (views['overview_abs_pdgs'] != [421,411,431,521,511,531,541,4122,5122,
                                               4112,4212,4222,5112,5212,5222]
                or not isinstance(views['grouping_recipe_sha256'], str)
                or not re.fullmatch(r'[0-9a-f]{64}', views['grouping_recipe_sha256'])
                or not isinstance(views['expanded_abs_pdgs'], list)
                or not views['expanded_abs_pdgs']
                or any(type(pdg) is not int or pdg <= 0
                       for pdg in views['expanded_abs_pdgs'])
                or len(set(views['expanded_abs_pdgs'])) != len(views['expanded_abs_pdgs'])):
            raise ValueError('balancing species-view contract differs')
    exact_keys(layout, layout_fields, "plot layout")
    if (type(layout["maximum_panels_per_page"]) is not int or
            layout["maximum_panels_per_page"] < 1 or
            type(layout["grid_columns_maximum"]) is not int or
            layout["grid_columns_maximum"] < 1 or
            layout["facet_dimension"] != "associate_family" or
            layout["shared_legend_reservation"] != "page_top" or
            type(layout["axis_padding_fraction"]) not in (int, float) or
            not 0.0 <= layout["axis_padding_fraction"] <= 1.0 or
            type(layout["text_pixel_size"]) is not int or
            layout["text_pixel_size"] < 1 or
            layout["physical_width_cm"] != 18.0 or
            layout["minimum_body_text_pt"] != 8.0 or
            layout["p1_inset_geometry"] != [.163, .005, .702, .59] or
            type(layout["activity_category_dividers"]) is not bool or
            layout["correlation_view"] not in
                ("monash_pair_sign", "monash_balance", "all_tune_ratio") or
            layout["categorical_tune_dodge"] != {
                "upper": {"MONASH": -.08, "JUNCTIONS": 0.0,
                          "CLOSEPACKING": .08},
                "lower": {"JUNCTIONS": -.04, "CLOSEPACKING": .04}}):
        raise ValueError("plot layout contract differs")
    styles = payload["style_identities"]
    exact_keys(styles, {"class_line_style_rule", "class_line_patterns",
                        "species_encoding", "tunes", "unity_reference"},
               "plot style identities")
    expected_tunes = [
        {"id": "MONASH", "color": "#000000", "marker": "filled_circle",
         "line": "solid"},
        {"id": "JUNCTIONS", "color": "#0072B2", "marker": "filled_square",
         "line": "solid"},
        {"id": "CLOSEPACKING", "color": "#D55E00",
         "marker": "filled_up_triangle", "line": "solid"},
    ]
    if (styles["tunes"] != expected_tunes or
            styles["species_encoding"] != "facet_only" or
            styles["class_line_style_rule"] !=
            "integrated=1;nonintegrated=2+typed_class_ordinal" or
            styles["unity_reference"] != {
                "color": "neutral_gray", "line": "dotted",
                "role": "reference_only"}):
        raise ValueError("plot style identity differs")
    expected_patterns = [
        (1, "solid"), (2, "80 8"), (3, "40 12"),
        (4, "24 8 12 8 4 8"), (5, "24 8 4 8 4 8"), (6, "12 8"),
        (7, "4 8"), (8, "40 8 12 8"), (9, "12 8 4 8"),
        (10, "4 16"), (11, "8 16"),
        (12, "4 20")]
    patterns = styles["class_line_patterns"]
    if (not isinstance(patterns, list) or
            [(item.get("root_style"), item.get("dash_pattern"))
             for item in patterns] != expected_patterns or
            patterns[0] != {"root_style": 1, "dash_pattern": "solid",
                            "role": "inclusive"} or
            any(set(item) != {"root_style", "dash_pattern"}
                for item in patterns[1:])):
        raise ValueError("class line-pattern registry differs")
    return payload, sha_file(path)


def cold_drawing_inputs(payload, config):
    """Adapt one S-validated numerical DTO to presentation fields only.

    The supplied metadata is part of the archived science payload.  This
    function never opens a campaign file, invokes a projector, or infers an
    unarchived category, support boundary, or particle identity.
    """
    resolved = payload["resolved"]
    if payload['schema'] not in NATIVE_NUMERICS | {'hadronization_projection_result_v3_g9_science'}:
        raise ValueError('S numerical ROOT lacks typed G9 science record')
    partial = partial_numerics(payload)
    independent = payload['schema'] == INDEPENDENT_NUMERICS
    if payload['schema'] in NATIVE_NUMERICS:
        checked_charm_recipe_binding(payload['request_echo']['scope'], config)
    g9_science = resolved['g9_science']
    order_records = resolved.get("category_order")
    support_records = resolved.get("observed_support")
    if not isinstance(order_records, list) or not isinstance(support_records, list):
        raise ValueError("S numerical ROOT lacks typed category/support records")
    category_orders = {}
    labels = {}
    for record in order_records:
        pdgs, captions = record["associate_pdgs"], record["labels"]
        if len(pdgs) != len(captions) or len(set(pdgs)) != len(pdgs):
            raise ValueError("numerical category order/label bijection differs")
        role = record["role_id"]
        trigger = str(record["trigger_pdg"])
        if trigger in category_orders.setdefault(role, {}):
            raise ValueError("duplicate numerical category order")
        category_orders[role][trigger] = [str(pdg) for pdg in pdgs]
        for pdg, caption in zip(pdgs, captions):
            if not isinstance(caption, str) or not caption:
                raise ValueError("empty numerical category label")
            previous = labels.setdefault(str(pdg), caption)
            if previous != caption:
                raise ValueError("contradictory numerical species label")
    request = payload["request_echo"]
    nch = next((axis for axis in request["axes"] if axis["id"] == "nch"), None)
    if nch is None:
        raise ValueError("P1 numerical axis is absent")
    support = [item for item in support_records
               if item["role_id"] == "multiplicity.composite" and
               item["axis_id"] == "nch" and item["status"] == "OBSERVED"]
    if not support:
        if not partial:
            raise ValueError("complete numerical P1 occupied support absent")
        occupied = None
    else:
        last = max(item["last_nonzero"] for item in support)
        if last is None or last + 1 >= len(nch["edges"]):
            raise ValueError("P1 occupied support bin index differs")
        positive_edges = [float.fromhex(edge) for edge in nch["edges"]
                          if float.fromhex(edge) > 0]
        if not positive_edges:
            raise ValueError("P1 axis has no positive inset domain")
        occupied = {"low": 0.,
                    "high": float.fromhex(nch["edges"][last + 1]),
                    "positive_low": positive_edges[0]}
    g9_pages = sorted({(g9_signed_species(point["key"]["curve"]),
                        point["key"]["curve"]["axis_id"])
                       for point in payload["points"]
                       if point["key"]["curve"]["role_id"] ==
                       "spectra.signed_heavy"})
    metadata = {"p1_occupied_support": occupied,
                "category_orders": category_orders,
                "species_labels": labels,
                "g9_pages": [{"pdg": pdg, "axis_id": axis}
                             for pdg, axis in g9_pages]}
    scope = request["scope"]
    tunes = scope["ordered_tunes"]
    reference_tune = scope["reference_tune"]
    if reference_tune not in tunes and not (independent and reference_tune is None):
        raise ValueError("numerical reference tune is absent")
    profiles = payload["resolved"]["profiles"]
    # A/S fix the scientific profile in the archived request. Presentation
    # config cannot select or silently replace that profile.
    if len(profiles) != 1 or len(request["profiles"]) != 1 or \
            profiles[0]["id"] != request["profiles"][0]["id"]:
        raise ValueError("numerical profile selection is absent/ambiguous")
    profile = profiles[0]
    selected_profile = profile["id"]
    pair_selection_caption = checked_paper_pair_profile(
        payload, config, profile)
    rows = [row for row in typed_point_rows(payload)
            if row["profile"] in ("", selected_profile)]
    if len({row["semantic_id"] for row in rows}) != len(rows):
        raise ValueError("numerical point identity collision")
    classes = [{"id": item["id"],
                "integrated": item["kind"] == "INTEGRATED",
                "percentile_interval": [float.fromhex(value)
                                        for value in item["percentile_interval"]]
                if item["percentile_interval"] is not None else [0., 100.]}
               for item in request["classes"]]
    activity_ids = {row["activity_id"] for row in rows
                    if row["activity_id"]}
    if len(activity_ids) != 1:
        raise ValueError("numerical activity ID is absent/ambiguous")
    activity_id = next(iter(activity_ids))
    activity = request["activity"]
    boundary_activity_id = (activity['semantic_id']
                            if payload['schema'] in NATIVE_NUMERICS
                            else activity_id)
    boundaries = []
    requested_class_ids = [str(item["id"]) for item in classes]
    if len(set(requested_class_ids)) != len(requested_class_ids):
        raise ValueError("numerical class IDs are duplicated")
    for tune in tunes:
        entries = [item for item in payload["resolved"]["class_boundaries"]
                   if item["tune_id"] == tune and
                   item["activity_id"] == boundary_activity_id]
        by_class = {str(item["class_id"]): item for item in entries}
        if len(by_class) != len(entries):
            raise ValueError("duplicate numerical class boundary")
        if entries and set(by_class) != set(requested_class_ids):
            raise ValueError("numerical class boundary key set differs")
        if not entries and not partial:
            raise ValueError("complete numerical class boundaries absent")
        boundaries.append({"tune": tune, "activity_id": activity_id,
                           "classes": [{"id": class_id,
                                        "low": by_class[class_id]["actual_integer_low"],
                                        "high": by_class[class_id]["actual_integer_high"],
                                        "empty": by_class[class_id]["empty"]}
                                       for class_id in requested_class_ids
                                       if class_id in by_class]})
    pairs = [{"trigger_pdg": item["trigger_pdg"],
              "associate_pdg": item["associate_pdg"],
              "reference_meson_pdg": item["reference_meson_pdg"],
              "sector": item["sector"].lower(),
              "sign": -1 if item["sign"] == "OS" else 1}
             for item in scope["ordered_associate_pairs"]]
    provenance = payload["provenance"]
    synthetic = synthetic_provenance(payload)
    generator = {"name": provenance["generator_name"],
                 "version": provenance["generator_version"]}
    collision = {"beam": provenance["collision_system"],
                 "sqrt_s_gev": float.fromhex(provenance["energy_gev"])}
    selection = {"profiles": profiles,
                 "activities": [{"id": activity_id,
                                 "semantic_id": activity["semantic_id"],
                                 "eta_window": float.fromhex(activity["eta_window"])}],
                 "pair_acceptance": {"eta": {
                     "operator": "abs<=",
                     "value": float.fromhex(profile["trigger_eta"]["high"])}}}
    labels = metadata["species_labels"]
    # A missing display name is shown as its authenticated signed PDG number;
    # the renderer never invents a particle name from a local registry.
    for item in pairs:
        for key in ("trigger_pdg", "associate_pdg", "reference_meson_pdg"):
            pdg = item[key]
            labels.setdefault(str(pdg), "PDG " + str(pdg))
    for point in payload["points"]:
        curve = point["key"]["curve"]
        pdg = (g9_signed_species(curve)
               if curve["role_id"] == "spectra.signed_heavy"
               else curve["trigger_pdg"])
        if pdg is not None:
            labels.setdefault(str(pdg), "PDG " + str(pdg))
    if (not isinstance(labels, dict) or
            any(not isinstance(key, str) or not isinstance(value, str) or
                not value for key, value in labels.items())):
        raise ValueError("numerical species labels differ")
    presentation = {
        "scientific_provenance": {"generator": generator,
                                  "collision_system": collision},
        "selection_definitions": selection,
        "activity_boundaries": boundaries,
        "trigger_sectors": {str(item["trigger_pdg"]): item["sector"]
                            for item in pairs},
        "pairs": pairs,
        "correlations": [item for item in pairs
                         if item["sign"] == -1 and
                         abs(item["associate_pdg"]) ==
                         abs(item["reference_meson_pdg"])],
        "species_labels": labels,
    }
    campaign_state = payload["campaign_state"]
    permitted_states = ({"INDEPENDENT_SAMPLE_COMPLETE"} if independent else
                        {"FULL_ACCEPTED_CAMPAIGN", "PARTIAL_SAMPLE"})
    if campaign_state not in permitted_states:
        raise ValueError("numerical campaign state differs")
    event_count = sum(item["count"] for item in
                      request["sources"]["expected_events_by_tune"])
    materialization_by_key = {canonical(item['point_key']): item
                              for item in payload['materialization']}
    materialization_by_semantic_id = {
        point['semantic_id']: materialization_by_key[canonical(point['key'])]
        for point in payload['points']}
    context = SimpleNamespace(
        cold=True, typed=True, request_id=payload["request_sha256"],
        numerics_schema=payload['schema'],
        independent=independent,
        tunes=tunes, reference_tune=reference_tune,
        profile_id=selected_profile, profile_definition=profile,
        profile_caption=metadata.get("profile_caption", selected_profile),
        pair_selection_caption=pair_selection_caption,
        activity_id=activity_id, public_rows=rows,
        activity_selection=activity,
        materialization_by_semantic_id=materialization_by_semantic_id,
        parent_artifact_digests=payload['provenance']['parent_artifact_digests'],
        classes=classes,
        block_ids=request["statistics"]["block_ids"],
        events=event_count,
        activity_threshold=float.fromhex(activity["pt"]["low"]),
        p1_occupied_support=metadata["p1_occupied_support"],
        category_orders=metadata["category_orders"],
        g9_pages=metadata["g9_pages"],
        g9_science=g9_science,
        axes=request["axes"],
        campaign_state=campaign_state,
        synthetic=synthetic,
        target_analysis_caption=target_analysis_caption(payload),
        sample_caption=sample_caption(payload),
        package_state=payload["package_state"],
        sampled_tunes=[item["tune_id"] for item in
                       request["sources"]["expected_events_by_tune"]])
    def role_family(role_id):
        if role_id.startswith("balancing."): return "balancing"
        if role_id.startswith("correlations."): return "correlations"
        if role_id.startswith(("kinematics.", "spectra.")): return "kinematics"
        if role_id.startswith("accounting."): return "sample_counts"
        if role_id == "multiplicity.composite": return "multiplicity"
        raise ValueError("unknown numerical plot role: "+role_id)
    roles = [{"id": item["role_id"],
              "family": role_family(item["role_id"])}
             for item in scope["roles"]
             if not item["role_id"].startswith("accounting.")]
    return context, {"request_id": payload["request_sha256"],
                     "roles": roles, "presentation": presentation}


def sample_plot_config(payload):
    triggers = payload['request_echo']['scope']['ordered_triggers']
    return ROOT/'config/plot-dplus.json' if triggers[0] == 411 else PLOT_CONFIG
