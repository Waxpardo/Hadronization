"""Read authenticated numerical fields, keys, statuses and sample provenance."""

import math
import re


INDEPENDENT_NUMERICS = 'hadronization_independent_projection_result_v1'
NATIVE_NUMERICS = {'hadronization_projection_result_v4', INDEPENDENT_NUMERICS}


TYPED_POINT_FIELDS = (
    "semantic_id", "role_id", "family", "quantity", "tune",
    "reference_tune", "profile", "activity_id", "class_id",
    "trigger_pdg", "associate_pdg", "reference_pdg", "component", "axis",
    "bin_index", "bin_low", "bin_high", "flow", "units", "value",
    "value_status", "finite_mc_error", "uncertainty_status", "reasons")


def typed_point_rows(projection):
    """Flatten validated v2 points without changing their scientific values."""
    payload = (projection.to_dict() if hasattr(projection, "to_dict")
               else projection)

    def decimal(token):
        if token is None:
            return ""
        value = float.fromhex(token)
        if not math.isfinite(value):
            raise ValueError("typed projection contains a nonfinite number")
        if value == 0.0:
            value = 0.0
        return format(value, ".17g")

    rows = []
    for point in payload["points"]:
        key = point["key"]
        curve = key["curve"]
        role = curve["role_id"]
        if role.startswith("balancing."):
            family = "balancing"
        elif role.startswith("correlations."):
            family = "correlations"
        elif role == "multiplicity.composite":
            family = "multiplicity"
        elif role.startswith(("kinematics.", "spectra.")):
            family = "kinematics"
        elif role.startswith("accounting."):
            family = "sample_counts"
        else:
            raise ValueError("typed projection carries an unknown paper role")
        bins = key["bins"]
        if len(bins) > 1:
            raise ValueError("typed point has more than one plotted axis bin")
        axis_bin = bins[0] if bins else None
        row = {
            "semantic_id": point["semantic_id"],
            "role_id": role,
            "family": family,
            "quantity": curve["quantity"],
            "tune": curve["tune_id"],
            "reference_tune": curve["reference_tune_id"] or "",
            "profile": curve["profile_id"] or "",
            "activity_id": curve["activity_id"] or "",
            "class_id": "" if curve["class_id"] is None else str(curve["class_id"]),
            "trigger_pdg": "" if curve["trigger_pdg"] is None else str(curve["trigger_pdg"]),
            "associate_pdg": "" if curve["associate_pdg"] is None else str(curve["associate_pdg"]),
            "reference_pdg": "" if curve["reference_pdg"] is None else str(curve["reference_pdg"]),
            "component": "" if curve["component"] == "NONE" else curve["component"],
            "axis": curve["axis_id"] or "",
            "bin_index": "" if axis_bin is None else str(axis_bin["index"]),
            "bin_low": "" if axis_bin is None else decimal(axis_bin["low"]),
            "bin_high": "" if axis_bin is None else decimal(axis_bin["high"]),
            "flow": "" if axis_bin is None else axis_bin["flow"],
            "units": point["units"],
            "value": decimal(point["center"]),
            "value_status": point["center_status"],
            "finite_mc_error": decimal(point["standard_error"]),
            "uncertainty_status": point["uncertainty_status"],
            "reasons": ",".join(point["reasons"]),
        }
        rows.append({field: row[field] for field in TYPED_POINT_FIELDS})
    return rows


def decimal_number(token):
    """The public CSV is decimal; only the private drawing protocol is hex."""
    if token == "":
        return None
    if not isinstance(token, str) or not re.fullmatch(
            r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", token):
        raise ValueError("invalid public decimal token: {!r}".format(token))
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("nonfinite public decimal")
    return value


def _render_numbers(row):
    allowed = {
        "balancing": {"ordered_pair_yield", "os_minus_ss_per_trigger",
                      "baryon_meson_reference_ratio", "ratio_to_reference_tune",
                      "baryon_meson_ratio_to_reference_tune"},
        "correlations": {"dphi_per_trigger", "dphi_density_per_trigger",
                         "ratio_to_reference_tune"},
        "kinematics": {"normalized_distribution", "ratio_to_reference_tune",
                       "normalized_spectrum", "spectrum_ratio_to_reference_tune"},
        "multiplicity": {"normalized_distribution", "ratio_to_reference_tune"},
        "sample_counts": {"exact_t1_count"},
    }
    if row["quantity"] not in allowed.get(row["family"], set()):
        raise ValueError("quantity absent from public emitter contract")
    values = {k: decimal_number(row[k]) for k in
              ("value", "finite_mc_error", "bin_low", "bin_high")}
    has_value = row["value_status"] in {
        "AVAILABLE", "AVAILABLE_ZERO_DISPERSION", "UNSTABLE_DENOMINATOR"}
    has_error = row["uncertainty_status"] in {"AVAILABLE", "AVAILABLE_ZERO_DISPERSION"}
    if has_value != (values["value"] is not None):
        raise ValueError("public value/status relation differs")
    if has_error != (values["finite_mc_error"] is not None) or (has_error and not has_value):
        raise ValueError("public uncertainty/status relation differs")
    if has_error and values["finite_mc_error"] < 0:
        raise ValueError("public uncertainty is negative")
    if row["reference_tune"] and row["tune"] == row["reference_tune"]:
        raise ValueError("fake reference-tune ratio")
    if row["family"] == "balancing":
        if any(row[k] for k in ("bin_index", "bin_low", "bin_high", "axis")):
            raise ValueError("balancing has invented bin support")
    elif row["family"] != "sample_counts":
        if (row.get("flow") in ("", "REGULAR") and
                not re.fullmatch(r"[0-9]+", row["bin_index"])):
            raise ValueError("public histogram bin index differs")
        low, high = values["bin_low"], values["bin_high"]
        if low is None or high is None:
            if (row["family"] != "kinematics" or
                    row.get("flow") in ("", "REGULAR")):
                raise ValueError("public histogram support is absent")
        elif low >= high:
            raise ValueError("public histogram support is reversed")
    if row["family"] == "correlations" and row["component"] not in {"OS", "SS", "OS_MINUS_SS"}:
        raise ValueError("public correlation component differs")
    return values


def checked_charm_recipe_binding(scope, config):
    """A/S own the charm recipe; a P alternate may only select matching science."""
    triggers = config['presets']['paper_default']['trigger_pdgs']
    if scope['ordered_triggers'] != triggers:
        raise ValueError('plot charm preset differs from S ordered triggers')
    charm = triggers[0]
    pairs = scope['ordered_associate_pairs']
    for trigger in (charm, 4122):
        selected = [pair for pair in pairs if
                    pair['trigger_pdg'] == trigger and
                    pair['sector'] == 'CHARM']
        if (not selected or any(pair['reference_meson_pdg'] != -charm
                                for pair in selected)):
            raise ValueError('plot charm preset differs from S reference meson')
        reference = {(pair['sign'], pair['associate_pdg']) for pair in
                     selected if abs(pair['associate_pdg']) == charm}
        if reference != {('OS', -charm), ('SS', charm)}:
            raise ValueError('plot charm preset differs from S signed pairs')
    for role in scope['roles']:
        if role['role_id'] != 'balancing.baryon_meson.activity':
            continue
        if any(key['reference_pdg'] != -charm for key in
               role['required_curve_keys'] if key['trigger_pdg'] == charm):
            raise ValueError('plot charm preset differs from S P8 reference')


def checked_paper_pair_profile(payload, config, profile):
    """Bind every pair figure to one archived inclusive or rectangular profile."""
    if payload['schema'] not in NATIVE_NUMERICS:
        return ''
    if profile['relative_pt'] != 'NONE':
        raise ValueError('S paper requires a no-diagonal pair profile')
    cuts = [profile[field] for field in ('trigger_pt', 'associate_pt')]
    for cut in cuts:
        if (cut['domain'] != 'PHYSICAL' or cut['units'] != 'GeV' or
                cut['high'] is not None or cut['high_operator'] is not None):
            raise ValueError('S pair profile carries an unsupported pT cut')
    inclusive = all(cut['low'] is None and cut['low_operator'] is None
                    for cut in cuts)
    if inclusive:
        if profile['id'] != 'inclusive' or profile['minimum_hierarchy'] != 'NONE':
            raise ValueError('S inclusive pair profile differs')
        caption = 'No final-hadron #it{p}_{T} floor'
    else:
        if (profile['id'] == 'inclusive' or
                profile['minimum_hierarchy'] not in (
                    'TRIGGER_MIN_GE_ASSOCIATE_MIN',
                    'TRIGGER_MIN_GT_ASSOCIATE_MIN') or
                any(cut['low'] is None or cut['low_operator'] != 'GE'
                    for cut in cuts)):
            raise ValueError('S pair profile carries an unsupported pT cut')
        minima = [float.fromhex(cut['low']) for cut in cuts]
        strict = profile['minimum_hierarchy'] == 'TRIGGER_MIN_GT_ASSOCIATE_MIN'
        if (not all(math.isfinite(value) and value >= 0. for value in minima)
                or minima[0] < minima[1] or strict and minima[0] == minima[1]):
            raise ValueError('S pair profile minima differ from hierarchy')
        caption = ('p_{T}^{trig} #geq '+format(minima[0], '.15g')+
                   ', p_{T}^{assoc} #geq '+format(minima[1], '.15g')+' GeV/c')
    for role in payload['request_echo']['scope']['roles']:
        if role['role_id'].startswith(('balancing.', 'correlations.')) and any(
                key['profile_id'] != profile['id'] for key in
                role['required_curve_keys']):
            raise ValueError('S paper role uses a different pair profile')
    return caption+'; #it{N}_{trig}: eligible singles'


def selected_panel_status(panel, context, valid):
    """Keep subset status tied to the saved numerical materialization."""
    points = [p for series in panel['series'] for p in series['points']]
    if valid:
        panel['status'] = 'AVAILABLE'
        missing = sum(p['state'] != 'DRAW' for p in points)
        panel['note'] = '{} missing (#times)'.format(missing) if missing else ''
    else:
        panel['status'], note = typed_panel_status(context, points)
        panel['note'] = compact_paper_status_note(panel['status'], note)
    if panel['id'].startswith('lower.'):
        # The narrow comparison pad keeps point flags but no prose rail.
        panel['note'] = ''


def typed_panel_status(context, rows):
    """Summarize saved materialization and estimator statuses for a blank pad."""
    if not rows:
        return 'NOT_MATERIALIZED', ''
    records = [context.materialization_by_semantic_id[row['semantic_id']]
               for row in rows]
    statuses = {item['status'] for item in records}
    if statuses == {'PRESENT'}:
        status = ('PRESENT_UNDEFINED'
                  if {row['value_status'] for row in rows} == {'UNDEFINED'}
                  else 'PRESENT_NO_DRAWABLE_CENTER')
    elif statuses == {'NOT_MATERIALIZED'}:
        status = 'NOT_MATERIALIZED'
    elif statuses == {'UNSUPPORTED_QUERY'}:
        status = 'UNSUPPORTED_QUERY'
    else:
        status = 'PARTIAL_MATERIALIZATION'
    typed_statuses = sorted({row['value_status'] for row in rows} |
                            {row['uncertainty_status'] for row in rows})
    # Retain the exact source-qualified codes on every point and in ROOT.
    # A facet only needs their distinct typed cause, not one repeated code
    # per source, which otherwise runs across adjacent pads.
    reasons = sorted({reason.split(':', 1)[0] for row in rows
                      for reason in row['reasons'].split(',') if reason} |
                     {reason.split(':', 1)[0] for item in records
                      for reason in item['reason_codes']})
    return status, '; '.join(typed_statuses + reasons)


def compact_paper_status_note(status, note):
    """Fit a typed cause in narrow paper facets; point codes remain exact."""
    codes = [code for code in note.split('; ') if code]
    if status == 'PRESENT_UNDEFINED':
        codes = [code for code in codes
                 if code not in ('UNDEFINED', 'UNDEFINED_CENTER')]
    captions = {'WITHHELD_UNCERTAINTY': 'SE withheld',
                'DENOMINATOR_NUMERICALLY_UNRESOLVED':
                    'denominator unresolved'}
    readable = [captions.get(code, code.replace('_', ' ').lower())
                for code in codes]
    if len(readable) > 2:
        readable = readable[:2] + [str(len(readable)-2)+' more codes in ROOT']
    return ', '.join(readable)


def partial_numerics(value):
    """Keep v3 package incompleteness distinct from v4 campaign sampling."""
    if isinstance(value, dict):
        schema = value['schema']
        package_state = value['package_state']
        campaign_state = value['campaign_state']
    else:
        schema = value.numerics_schema
        package_state = value.package_state
        campaign_state = value.campaign_state
    if schema == 'hadronization_projection_result_v3_g9_science':
        return package_state == 'VALIDATED_PARTIAL'
    if schema in NATIVE_NUMERICS:
        if package_state != 'VALIDATED_COMPLETE':
            raise ValueError('v4 numerical package state differs')
        return campaign_state == 'PARTIAL_SAMPLE'
    raise ValueError('unsupported S numerical schema')


def synthetic_provenance(payload):
    return any(isinstance(item, str) and
               item.startswith('TEST_ONLY_SYNTHETIC')
               for item in payload['provenance']['data_limitations'])


def g9_signed_species(curve):
    """The S G9 curve keys store the plotted signed species as associate."""
    if (curve['role_id'] != 'spectra.signed_heavy' or
            curve['trigger_pdg'] is not None or
            curve['associate_pdg'] is None):
        raise ValueError('G9 signed-species curve key differs')
    return curve['associate_pdg']
