"""Select and arrange species, percentile and tune views without changing saved data."""

import copy
import math

from .files import exact_keys
from .layout import _padded_range
from .records import partial_numerics, selected_panel_status


# Display order only: mesons first, then Lambda, Sigma, Xi and Omega baryons.
# Each ground state precedes its star/prime partners with the same charge.
# Particle and antiparticle share the same absolute-PDG display order.
# https://pdg.lbl.gov/2025/mcdata/mass_width_2025.mcd
SPECIES_DISPLAY_ORDER = (
    421, 423, 411, 413, 431, 433, 10421, 10411, 10431, 10423,
    10413, 10433, 20423, 20413, 20433, 425, 415, 435, 521, 523,
    511, 513, 531, 533, 541, 543, 10521, 10511, 10531, 10541,
    10523, 10513, 10533, 10543, 20523, 20513, 20533, 20543, 525, 515,
    535, 545, 4122, 14122, 4124, 4212, 4214, 4112, 4114, 4222,
    4224, 4232, 4322, 4324, 4132, 4312, 4314, 4422, 4424, 4412,
    4414, 4332, 4334, 4432, 4434, 4444, 5122, 5222, 5224, 5212,
    5214, 5112, 5114, 5232, 5322, 5324, 5132, 5312, 5314, 5242,
    5422, 5424, 5142, 5412, 5414, 5522, 5524, 5512, 5514, 5332,
    5334, 5342, 5432, 5434, 5442, 5444, 5532, 5534, 5542, 5544,
    5554,
)


def canonical_page_name(role_id, page_index=1, page_count=1):
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
    if not role_id or any(character not in allowed for character in role_id):
        raise ValueError("plot role cannot form a canonical page name: {}".format(role_id))
    suffix = "" if page_count == 1 else ".page.{:03d}".format(page_index)
    return role_id + suffix + ".pdf"


def _panel_key(row, by_pdg, presentation):
    role = row['role_id']
    if role == 'balancing.baryon_meson.activity':
        return '{}.{}.{}'.format('lower' if row['reference_tune'] else 'upper',
            presentation['trigger_sectors'][row['trigger_pdg']], row['trigger_pdg'])
    if role == 'multiplicity.composite':
        return 'lower.ratio' if row['reference_tune'] else 'upper.distribution'
    if row['family'] == 'correlations':
        layer = 'compare' if row['reference_tune'] else 'main'
        return 'correlation.{}.{}.{}'.format(
            layer, row['trigger_pdg'], row['component'])
    if row['family'] == 'balancing':
        return '{}.{}'.format('lower' if row['reference_tune'] else 'upper',
                              row['trigger_pdg'])
    return 'main'


def _series_identity(row):
    fields = ['quantity','component','trigger_pdg','associate_pdg','reference_pdg',
              'tune','reference_tune','profile','activity_id','axis']
    identity = {k:row[k] for k in fields}
    if row['family'] == 'balancing' and row['role_id'] != 'balancing.baryon_meson.activity':
        # Species are categorical x coordinates in the reference-style panels.
        identity['associate_pdg'] = ''
        identity['reference_pdg'] = ''
        identity['class_id'] = row['class_id']
    elif row['family'] != 'balancing':
        identity['class_id'] = row['class_id']
    return identity


def checked_p1_occupied_support(support, series):
    """Use S's authenticated observed extent, while refusing a cropped tail."""
    exact_keys(support, {"low", "high", "positive_low"},
               "P1 occupied support")
    low, high, positive_low = (support[name] for name in
                               ("low", "high", "positive_low"))
    if (any(type(value) not in (int, float) or not math.isfinite(value)
            for value in (low, high, positive_low)) or
            low != 0 or positive_low <= 0 or high <= low or
            high < positive_low):
        raise ValueError("P1 occupied support geometry differs")
    material = [point for item in series for point in item["points"]
                if point["state"] == "DRAW" and point["y"] is not None and
                (point["y"] != 0 or point["error"] not in (None, 0))]
    if any(point["support_high"] is not None and
           point["support_high"] > high for point in material):
        raise ValueError("P1 authenticated support crops materialized tail")
    if any(point["support_low"] is not None and
           point["support_low"] >= 0 and point["support_low"] < positive_low and
           point["support_high"] > positive_low and point["y"] != 0
           for point in material):
        raise ValueError("P1 positive inset misses occupied support")
    return [float(low), float(high)], [float(positive_low),
                                     float(max(high, positive_low + 1.))]


def p1_reference_display_high(series, reference_tune):
    """Return the last occupied unit-bin edge of the reference distribution.

    The numerical archive retains the full 4096-bin support.  The paper
    comparison uses the reference tune's populated range so isolated
    one-event bins in another tune cannot compress the common distribution
    and ratio panels into the left edge of a very wide linear axis.
    """
    reference = [point for item in series if item["tune"] == reference_tune
                 for point in item["points"]
                 if point["state"] == "DRAW" and point["y"] is not None and
                 point["y"] > 0 and point["support_high"] is not None]
    if not reference:
        raise ValueError("P1 reference tune has no positive occupied support")
    high = max(point["support_high"] for point in reference)
    if not math.isfinite(high) or high <= 0:
        raise ValueError("P1 reference display support differs")
    return high


def checked_category_order(declared, present_species, partial, role, trigger):
    if declared is None and not present_species and partial:
        declared = []
    if (not isinstance(declared, list) or
            len(declared) != len(set(declared)) or
            (not present_species.issubset(set(declared)) if partial else
             set(declared) != present_species)):
        raise ValueError('S numerical category order/key set differs: '+
                         role+' '+trigger)
    return list(declared)


def species_display_order(species):
    """Reorder authenticated categories without selecting or combining them."""
    rank = {pdg: index for index, pdg in enumerate(SPECIES_DISPLAY_ORDER)}
    if any(abs(int(pdg)) not in rank for pdg in species):
        raise ValueError('species lacks a baryon-content display order')
    return sorted(species, key=lambda pdg: (rank[abs(int(pdg))], int(pdg) < 0))


def checked_tune_ratio_layout(tunes, reference_tune, rows, role,
                              partial=False, independent=False):
    """Bind lower-pad topology to authenticated tune/reference rows."""
    if (not tunes or len(tunes) != len(set(tunes)) or
            (reference_tune not in tunes and not (independent and reference_tune is None))):
        raise ValueError("plot tune/reference layout differs")
    ratio_capable = role == "multiplicity.composite" or \
        role.startswith(("balancing.", "correlations.", "spectra."))
    ratio_rows = [row for row in rows if row["reference_tune"]]
    if any(row["reference_tune"] != reference_tune for row in ratio_rows):
        raise ValueError("plot ratio reference identity differs")
    observed = {row["tune"] for row in ratio_rows}
    expected = set(tunes) - {reference_tune} if ratio_capable and reference_tune else set()
    if observed != expected and not (partial and observed.issubset(expected)):
        raise ValueError("plot tune-ratio coverage differs")
    if role.startswith("correlations.") and expected and not partial and not independent:
        absolute = {(row["trigger_pdg"], row["component"], row["tune"])
                    for row in rows if not row["reference_tune"]}
        comparisons = {(row["trigger_pdg"], row["component"], row["tune"])
                       for row in ratio_rows}
        required = {(trigger, component, tune)
                    for trigger, component, _ in absolute
                    for tune in expected}
        if comparisons != required:
            raise ValueError("correlation OS/SS/net comparison key set differs")
    return bool(expected)


def categorical_display_x(base, role, class_id, tune, tunes, class_order,
                          dodge, ratio=False):
    """All tune/class markers coincide with their numerical category center."""
    if role.startswith('balancing.activity.') and class_id not in class_order:
        raise ValueError('activity class display identity differs')
    return base


def resolved_class_styles(classes, patterns):
    """Resolve typed class IDs to unique authenticated ROOT dash styles."""
    integrated = [str(item['id']) for item in classes if item['integrated']]
    if len(integrated) != 1:
        raise ValueError("typed class registry must contain one integrated class")
    ordered = sorted((str(item['id']) for item in classes
                      if not item['integrated']), key=int)
    if len(patterns) < len(ordered) + 1:
        raise ValueError("class pattern registry is too short")
    mapping = {integrated[0]: patterns[0]['root_style']}
    mapping.update({class_id: patterns[index + 1]['root_style']
                    for index, class_id in enumerate(ordered)})
    if mapping[integrated[0]] != 1 or len(set(mapping.values())) != len(mapping):
        raise ValueError("class style registry is not unique/inclusive-solid")
    return mapping


def selected_extreme_class_ids(classes):
    """Select exact saved intervals; never approximate a missing class."""
    requested = ((0., 1.), (40., 50.), (80., 90.))
    regular = {tuple(item['percentile_interval']): str(item['id'])
               for item in classes if not item['integrated']}
    return [regular[interval] for interval in requested if interval in regular]


def identified_correlation_rows(rows):
    """Select one conjugate pair for both signs and their native subtraction."""
    return [row for row in rows
            if row['quantity'] in ('dphi_per_trigger',
                                   'dphi_density_per_trigger')
            and row['component'] in ('OS', 'SS', 'OS_MINUS_SS')
            and row['associate_pdg'] == str(-int(row['trigger_pdg']))]


def correlation_display_scale(role, identity, config):
    """Select a fixed display multiplier for an absolute correlation curve."""
    if not role.startswith('correlations.') or identity['reference_tune']:
        return 1.
    return float(config['layout'].get('correlation_display_scales', {}).get(
        identity['trigger_pdg'], 1.))


def baryon_meson_views(rows, presentation, paper):
    """Group saved ratios by baryon family; never construct ratio values."""
    canonical = [row for row in rows if
                 (int(row['trigger_pdg']), int(row['associate_pdg'])) in
                 ((paper['trigger_pdgs'][0], -4122), (521, 5122))]
    result = [(None, canonical, paper['baryon_meson_trigger_pdgs'])]
    families = sorted({(presentation['trigger_sectors'][row['trigger_pdg']],
                        abs(int(row['associate_pdg']))) for row in rows})
    for sector, baryon in families:
        triggers = [pdg for pdg in paper['trigger_pdgs']
                    if presentation['trigger_sectors'][str(pdg)] == sector]
        selected = [row for row in rows if
                    int(row['trigger_pdg']) in triggers and
                    abs(int(row['associate_pdg'])) == baryon]
        # Older numerical packages may contain only the meson-trigger view.
        # A two-trigger comparison needs both saved channels.
        if {int(row['trigger_pdg']) for row in selected} != set(triggers):
            continue
        filename = ('supplemental.balancing.baryon_meson.activity.'+
                    sector+'.'+str(baryon)+'.by_trigger.pdf')
        result.append((filename, selected, triggers))
    return result


def activity_emphasis(role, class_id, classes):
    if (role.startswith('balancing.activity.') and class_id and
            class_id in selected_extreme_class_ids(classes)):
        return 'EXTREME'
    return 'NORMAL'


def correlation_reference_partners(pairs, trigger):
    partners={}
    for sign,component in ((-1,'OS'),(1,'SS')):
        matches=[pair for pair in pairs
                 if str(pair['trigger_pdg'])==str(trigger) and
                 pair['sign']==sign and
                 abs(pair['associate_pdg'])==
                 abs(pair['reference_meson_pdg'])]
        if len(matches)!=1:
            raise ValueError('typed signed correlation reference '
                             'pair absent/ambiguous: '+str(trigger)+'/'+
                             component)
        partners[component]=matches[0]['associate_pdg']
    return partners


def balancing_species_views(pages, context, config):
    """Select saved species points for compact and separate single-trigger plots.

    Every value, error and status is copied from one numerical point. Only
    categorical coordinates and page geometry change here.
    """
    recipe = config['layout'].get('balancing_species_views')
    if recipe is None:
        return pages
    if (getattr(context, 'cold', False) and recipe['grouping_recipe_sha256']
            not in context.parent_artifact_digests):
        raise ValueError('species views require their pinned numerical grouping recipe')
    result = []
    for source in pages:
        role = source['role']
        if not role.startswith(('balancing.integrated.', 'balancing.activity.')):
            result.append(source)
            continue
        orders = {trigger: species_display_order(pdgs)
                  for trigger, pdgs in context.category_orders[role].items()}

        def selected_page(selections, filename, single=False):
            page = copy.deepcopy(source)
            page.update(filename=filename, page_index=1, page_count=1)
            if single:
                # Keep the complete species axis together. The physical PDF
                # width grows with its bin count rather than shrinking labels.
                bins = max(map(len, selections.values()))
                page['width'] = max(page['width'], 100 * bins)
            page['panels'] = [panel for panel in page['panels']
                              if panel['id'].rsplit('.',1)[-1] in selections]
            for panel in page['panels']:
                trigger = panel['id'].rsplit('.',1)[-1]
                selected = selections[trigger]
                original = orders[trigger]
                positions = {float(original.index(pdg)+1): float(i+1)
                             for i,pdg in enumerate(selected)}
                captions = {float(i+1): tick['label'] for i,tick in
                            enumerate(next(p for p in source['panels']
                                if p['id'].rsplit('.',1)[-1]==trigger and p['ticks'])['ticks'])}
                for series in panel['series']:
                    kept = []
                    for point in series['points']:
                        old = point['scientific_x']
                        if old not in positions:
                            continue
                        shift = positions[old]-old
                        point['scientific_x'] = positions[old]
                        point['display_x'] += shift
                        point['x'] += shift
                        kept.append(point)
                    series['points'] = kept
                panel['x_range'] = [.5,len(selected)+.5]
                if panel['ticks']:
                    panel['ticks'] = [{'x':new,'label':captions[old]}
                                      for old,new in positions.items()]
                for guide in panel['guides']:
                    guide['x_low'],guide['x_high'] = panel['x_range']
                valid = [p for s in panel['series'] for p in s['points']
                         if p['state'] in ('DRAW','LOG_NONPOSITIVE') and p['y'] is not None]
                values = [v for p in valid for v in
                          (p['y'],p['y']-(p['error'] or 0),p['y']+(p['error'] or 0))]
                upper = panel['id'].startswith('upper.')
                panel['log_y'] = upper and bool(values) and min(values)>0
                for p in valid:p['state']='DRAW'
                panel['y_range'] = _padded_range(values + ([] if upper else [1.]),
                    config['layout']['axis_padding_fraction'],panel['log_y'])
                selected_panel_status(panel, context, valid)
                panel['guides'] = [g for g in panel['guides'] if g['id'] != 'signed_zero']
                if values and min(values) < 0:
                    panel['guides'].append(dict(id='signed_zero',
                        x_low=panel['x_range'][0], x_high=panel['x_range'][1],
                        y_low=0., y_high=0., color='#777777', line_style=7, label=''))
                if single:
                    panel['geometry'][0],panel['geometry'][2] = 0.,1.
                    scale = min(1., 1900. / page['width'])
                    panel['margins'][0],panel['margins'][1] = .14*scale,.04*scale
            return page

        overview = {trigger:[pdg for pdg in order
                    if abs(int(pdg)) in recipe['overview_abs_pdgs']]
                    for trigger,order in orders.items()}
        if any(not values for values in overview.values()):
            raise ValueError('ground-state overview is absent from numerics')
        result.append(selected_page(overview,source['filename']))
        for trigger,order in orders.items():
            selected = [pdg for pdg in order
                        if abs(int(pdg)) in recipe['expanded_abs_pdgs']]
            if not selected:
                raise ValueError('expanded species view is absent from numerics')
            filename = 'supplemental.'+role+'.trigger-'+trigger+'.pdf'
            result.append(selected_page({trigger:selected},filename,True))
    return result


def focused_extreme_pages(pages, context, padding):
    """Add supplemental P5/P7 views by filtering saved class series only."""
    if len(context.tunes) < 2:
        return []
    selected = selected_extreme_class_ids(context.classes)
    if len(selected) != 3:
        # Other valid class recipes remain renderable. They cannot stand in
        # for any of these exact three requested display intervals.
        return []
    by_id = {str(item['id']): item for item in context.classes}
    descriptions = ['{}-{}%'.format(*(
        format(float(value), '.15g') for value in
        by_id[class_id]['percentile_interval']))
                    for class_id in selected]
    result = []
    for source in pages:
        if source['role'] not in ('balancing.activity.charm',
                                  'balancing.activity.beauty'):
            continue
        upper = [panel for panel in source['panels']
                 if panel['id'].startswith('upper.')]
        if not upper or any(
                not all(any(series['class_id'] == class_id and
                            bool(series['points'])
                            for series in panel['series'])
                        for class_id in selected)
                for panel in upper):
            if not partial_numerics(context):
                raise ValueError('complete activity endpoint drawing absent')
            continue
        page = copy.deepcopy(source)
        page['filename'] = (source.get('filename','').replace('.trigger-', '.extremes.trigger-')
            if '.trigger-' in source.get('filename','') else
            'supplemental.'+source['role']+'.extremes.pdf')
        page['title'] = ('Selected activity intervals: '+', '.join(descriptions))
        for panel in page['panels']:
            panel['series'] = [series for series in panel['series']
                               if series['class_id'] in selected]
            valid = [point for series in panel['series']
                     for point in series['points']
                     if point['state'] == 'DRAW' and point['y'] is not None]
            signed = any(point['y']-(point['error'] or 0) <= 0
                         for point in valid)
            panel['log_y'] = panel['log_y'] and not signed
            values = [value for point in valid
                      for value in (point['y'],
                                    point['y']-(point['error'] or 0),
                                    point['y']+(point['error'] or 0))]
            if panel['id'].startswith('lower.'):
                values.append(1.)
            panel['y_range'] = _padded_range(values, padding,
                                              panel['log_y'])
            selected_panel_status(panel, context, valid)
            panel['guides'] = [guide for guide in panel['guides']
                               if guide['id'] != 'signed_zero']
            if signed:
                panel['guides'].append({'id':'signed_zero',
                    'x_low':panel['x_range'][0],
                    'x_high':panel['x_range'][1],
                    'y_low':0.,'y_high':0.,'color':'#777777',
                    'line_style':7,'label':''})
        result.append(page)
    return result


def tune_separated_activity_pages(pages, tunes):
    """Replace each all-class activity page by three tune rows plus one ratio row."""
    result = []
    for source in pages:
        if source['role'] not in ('balancing.activity.charm',
                                  'balancing.activity.beauty'):
            result.append(source)
            continue
        upper = sorted((panel for panel in source['panels']
                        if panel['id'].startswith('upper.')),
                       key=lambda panel: panel['geometry'][0])
        lower = sorted((panel for panel in source['panels']
                        if panel['id'].startswith('lower.')),
                       key=lambda panel: panel['geometry'][0])
        if len(upper) not in (1,2) or len(lower) != len(upper) or len(tunes) != 3:
            raise ValueError('three-tune activity page topology differs')
        page = copy.deepcopy(source)
        page['height'] = 2850
        page['panels'] = []
        class_ids = {
            series.get('class_id')
            for panel in upper for series in panel['series']
            if series.get('class_id')
        }
        # Match the science stack to the actual height of the class key.  The
        # two-class extreme pages need only one key row; retaining the
        # eleven-class reservation left a large unused band above the plots.
        class_rows = max(1, (len(class_ids) + 3) // 4)
        class_legend_bottom = .925 - .034 * class_rows
        ratio_bottom, ratio_top = .08, .22
        science_top = class_legend_bottom - .015
        row_height = (science_top - ratio_top) / len(tunes)
        for tune_index, tune in enumerate(tunes):
            row_top = science_top - tune_index * row_height
            row_bottom = row_top - row_height
            for original in upper:
                panel = copy.deepcopy(original)
                trigger = original['id'].split('.', 1)[1]
                panel['id'] = 'upper.{}.{}'.format(tune, trigger)
                panel['geometry'] = [original['geometry'][0], row_bottom,
                                     original['geometry'][2], row_top]
                panel['title'] = original['title'] if tune_index == 0 else ''
                panel['series'] = [series for series in panel['series']
                                   if series['tune'] == tune]
                panel['margins'][2] = 0.
                panel['margins'][3] = .15 if tune_index == 0 else 0.
                page['panels'].append(panel)
        for original in lower:
            panel = copy.deepcopy(original)
            trigger = original['id'].split('.', 1)[1]
            panel['id'] = 'lower.shared.'+trigger
            panel['geometry'] = [original['geometry'][0], ratio_bottom,
                                 original['geometry'][2], ratio_top]
            panel['title'] = ''
            panel['y_title'] = 'TUNE/Monash'
            panel['margins'][3] = 0.
            page['panels'].append(panel)
        result.append(page)
    return result


def tune_separated_baryon_meson_page(pages, tunes):
    """Add the requested three-row tune view while retaining the overlay page."""
    sources = [page for page in pages
               if page['filename'] ==
               canonical_page_name('balancing.baryon_meson.activity')]
    if len(sources) != 1 or len(tunes) != 3:
        raise ValueError('baryon/meson tune-separated source differs')
    source = sources[0]
    upper = sorted((panel for panel in source['panels']
                    if panel['id'].startswith('upper.')),
                   key=lambda panel: panel['geometry'][0])
    lower = sorted((panel for panel in source['panels']
                    if panel['id'].startswith('lower.')),
                   key=lambda panel: panel['geometry'][0])
    if len(upper) != 2 or len(lower) != 2:
        raise ValueError('baryon/meson source pair topology differs')
    page = copy.deepcopy(source)
    page['filename'] = 'supplemental.balancing.baryon_meson.activity.by_tune.pdf'
    page['height'] = 2850
    page['panels'] = []
    ratio_bottom, ratio_top, science_top = .08, .22, .89
    row_height = (science_top - ratio_top) / len(tunes)
    for tune_index, tune in enumerate(tunes):
        row_top = science_top - tune_index * row_height
        row_bottom = row_top - row_height
        for original in upper:
            panel = copy.deepcopy(original)
            suffix = original['id'][len('upper.'):]
            panel['id'] = 'upper.{}.{}'.format(tune, suffix)
            panel['geometry'] = [original['geometry'][0], row_bottom,
                                 original['geometry'][2], row_top]
            panel['title'] = original['title'] if tune_index == 0 else ''
            panel['series'] = [series for series in panel['series']
                               if series['tune'] == tune]
            for series in panel['series']:
                series['legend_label'] = ''
            panel['margins'][2] = 0.
            panel['margins'][3] = .15 if tune_index == 0 else 0.
            page['panels'].append(panel)
    for original in lower:
        panel = copy.deepcopy(original)
        suffix = original['id'][len('lower.'):]
        panel['id'] = 'lower.shared.'+suffix
        panel['geometry'] = [original['geometry'][0], ratio_bottom,
                             original['geometry'][2], ratio_top]
        panel['title'] = ''
        panel['x_title'] = 'Multiplicity Percentile Interval (%)'
        panel['y_title'] = 'TUNE/Monash'
        panel['margins'][3] = 0.
        page['panels'].append(panel)
    return page


def activity_lines_without_markers(pages):
    """Use line patterns for classes and colour for tunes on activity pages."""
    for page in pages:
        if page['role'].startswith('balancing.activity.'):
            for panel in page['panels']:
                for series in panel['series']:
                    series['marker'] = 'none'
