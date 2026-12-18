"""Authenticate saved companion results and draw the two cross-trigger comparisons."""

import math

from .captions import scientific_caption_lines, species_latex_label, tune_display_name
from .files import ROOT, canonical, json_file, sha_bytes, sha_file
from .layout import _padded_range, move_annotation_blocks_from_panel_labels


COMPANION_ROLES = {
    "balancing.trigger_comparison": "trigger_comparison",
    "balancing.baryon_meson.all_triggers": "baryon_meson_comparison",
}
COMPANION_PAGES = {
    "balancing.trigger_comparison": "supplemental.balancing.trigger_comparison.pdf",
    "balancing.baryon_meson.all_triggers": "supplemental.balancing.baryon-meson.all-triggers.pdf",
}


def add_trigger_comparison(args, payload, context, adapter, config, plan, *, verify=False):
    """Read and verify a separate numerical input before drawing its values."""
    path = getattr(args, 'trigger_comparison_root', None)
    digest = getattr(args, 'expected_trigger_comparison_sha256', None)
    if verify and path is None:
        if args.expected_manifest_sha256 and sha_file(args.output / 'manifest.json') != args.expected_manifest_sha256:
            raise ValueError('trusted cold render manifest SHA256 differs')
        binding = json_file(args.output / 'manifest.json').get('trigger_comparison')
        if binding is not None:
            if binding.get('path') != 'trigger-comparison.root':
                raise ValueError('trigger comparison package locator differs')
            path, digest = args.output / binding['path'], binding['sha256']
    if (path is None) != (digest is None):
        raise ValueError('trigger comparison requires a ROOT file and independent SHA-256')
    from pipeline.reduce import trigger_comparison as comparison_api
    if path is None:
        if not getattr(args,'_sample_independent',False) or verify:
            return
        recipe = sample_comparison_recipes(payload).get('trigger_comparison')
        if recipe is None:
            return
        value = comparison_api.derive(payload,recipe,args.expected_root_sha256,args.expected_value_sha256)
        path = args._companion_workspace / 'trigger-comparison.root'
        comparison_api.write(value,path)
    else:
        value = comparison_api.read(path, digest)
        comparison_api.verify(value, payload, args.expected_root_sha256, args.expected_value_sha256,
                              historical_statistics_sha=getattr(
                                  args, '_companion_statistics_sha256', None))
    args._comparison, args._comparison_path = value, path
    plan['pages'].append(trigger_comparison_page(value, context, adapter, config))


def add_baryon_meson_comparison(args, payload, context, adapter, config, plan,
                                *, verify=False):
    """Authenticate the fine-species companion and add its saved-value page."""
    path = getattr(args, 'baryon_meson_comparison_root', None)
    digest = getattr(args, 'expected_baryon_meson_comparison_sha256', None)
    products = getattr(args, 'family_products', None)
    manifest_sha = getattr(args, 'family_manifest_sha256', None)
    binding = None
    if verify and path is None:
        if (args.expected_manifest_sha256 and
                sha_file(args.output / 'manifest.json') != args.expected_manifest_sha256):
            raise ValueError('trusted cold render manifest SHA256 differs')
        binding = json_file(args.output / 'manifest.json').get(
            'baryon_meson_comparison')
        if binding is not None:
            if (binding.get('path') != 'baryon-meson-comparison.root' or
                    binding.get('csv_path') != 'baryon-meson-comparison.csv'):
                raise ValueError('baryon/meson comparison package locator differs')
            path, digest = args.output / binding['path'], binding['sha256']
            manifest_sha = manifest_sha or binding.get('family_manifest_sha256')
    supplied = (path, digest, products, manifest_sha)
    derive_sample = (path is None and products is not None
                     and getattr(args,'_sample_independent',False) and not verify)
    if not derive_sample and any(item is not None for item in supplied) and any(item is None for item in supplied):
        raise ValueError('baryon/meson comparison requires ROOT, family products, and independent pins')
    if path is None and not derive_sample:
        return
    from pipeline.reduce import baryon_meson_comparison as comparison_api
    derivation_sha = getattr(args, '_companion_derivation_sha256', None)
    if derive_sample:
        recipe = sample_comparison_recipes(payload).get('baryon_meson_comparison')
        if recipe is None:
            return
        value = comparison_api.derive(payload,args.expected_root_sha256,args.expected_value_sha256,
                                      products,manifest_sha,recipe)
        path = args._companion_workspace / 'baryon-meson-comparison.root'
        comparison_api.write(value,path)
    else:
        value = comparison_api.read(path, digest, historical_derivation_sha=derivation_sha)
        comparison_api.verify(value, payload, args.expected_root_sha256,
                              args.expected_value_sha256, products, manifest_sha,
                              historical_derivation_sha=derivation_sha,
                              historical_statistics_sha=getattr(
                                  args, '_companion_statistics_sha256', None))
    if binding is not None:
        expected_csv = comparison_api.csv_bytes(value)
        csv_path = args.output / binding['csv_path']
        if (not csv_path.is_file() or csv_path.is_symlink() or
                sha_bytes(expected_csv) != binding.get('csv_sha256') or
                csv_path.read_bytes() != expected_csv):
            raise ValueError('baryon/meson compact export differs')
    args._baryon_meson, args._baryon_meson_path = value, path
    plan['pages'].append(baryon_meson_comparison_page(
        value, context, adapter, config))


def baryon_meson_comparison_page(value, context, adapter, config):
    """Lay out stored all-trigger baryon/meson ratios."""
    role = 'balancing.baryon_meson.all_triggers'
    styles = {item['id']: item for item in config['style_identities']['tunes']}
    labels = adapter['presentation']['species_labels']
    def label(pdg):
        if str(pdg) not in labels:
            raise ValueError('baryon/meson trigger label is absent')
        return species_latex_label(pdg, labels[str(pdg)])
    ordered_tunes = [item['id'] for item in config['style_identities']['tunes']
                     if item['id'] in value['tunes']]
    independent = getattr(context,'independent',False)
    if (not ordered_tunes or set(ordered_tunes) != set(value['tunes']) or
            not independent and ordered_tunes != ['MONASH', 'JUNCTIONS', 'CLOSEPACKING']):
        raise ValueError('baryon/meson comparison tune order differs')
    offsets = {tune:.12*(index-(len(ordered_tunes)-1)/2) for index,tune in enumerate(ordered_tunes)}
    series = []
    for tune in ordered_tunes:
        points = []
        for slot, trigger in enumerate(value['recipe']['ordered_trigger_pdgs'], 1):
            matches = [point for point in value['points'] if
                       point['tune'] == tune and point['trigger_pdg'] == trigger and
                       point['observable'] == 'R_BM']
            if len(matches) != 1:
                raise ValueError('baryon/meson plotted point domain differs')
            point = matches[0]
            x = float(slot) + offsets[tune]
            points.append(dict(semantic_id='baryon-meson:{}:{}'.format(tune, trigger),
                bin=slot-1, scientific_x=float(slot), display_x=x, x=x,
                y=None if point['center'] is None else float.fromhex(point['center']),
                error=None if point['error'] is None else float.fromhex(point['error']),
                bin_low=slot-.5, bin_high=slot+.5,
                support_low=slot-.5, support_high=slot+.5,
                class_id='0', value_status=point['value_status'],
                uncertainty_status=point['uncertainty_status'],
                state='DRAW' if point['center'] is not None else 'MISSING_VALUE',
                reasons=','.join(point['reasons'])))
        style = styles[tune]
        series.append(dict(key='baryon-meson.'+tune, tune=tune, class_id='0',
            color=style['color'], marker=style['marker'], line_style=1,
            label=tune_display_name(tune), legend_label=tune_display_name(tune), emphasis='NORMAL',
            draw_mode='categories', points=points))
    page = dict(filename=COMPANION_PAGES[role],
        role=role, page_index=1, page_count=1, width=1100, height=620,
        text_pixels=26, information='', title='', header_bottom=.99,
        scientific_header='', style_header='class_patterns_sha256='+sha_bytes(
            canonical(config['style_identities']['class_line_patterns']).encode('ascii')),
        panels=[])
    lines = scientific_caption_lines(page, context)
    caption_top = .93 if independent else .72
    annotations = [dict(x=.17, y=caption_top-i*.055, size=22., text=text)
                   for i, text in enumerate(lines)]
    bounds = []
    if independent:
        for item in series:
            for point in item["points"]:
                center, error = point["y"], point["error"]
                if center is not None and math.isfinite(center):
                    bounds.append(center)
                    if error is not None:
                        bounds.extend(endpoint for endpoint in (center - error, center + error)
                                      if math.isfinite(endpoint))
    y_range = _padded_range([0., 1., *bounds], .08) if bounds else [0., 1.16]
    panel = dict(id='baryon-meson.all-triggers', status='AVAILABLE',
        log_y=False, log_x=False, geometry=[0., 0., 1., .99],
        margins=[.14, .035, .22, max(.22, .12 + .055 * len(lines)) if independent else .035],
        x_range=[.5, 4.5], y_range=y_range,
        title='', x_title='Trigger Species',
        y_title='#it{Y}_{#font[42]{Baryon}}/#it{Y}_{#font[42]{Meson}}',
        note='', series=series, annotations=annotations, reuse=None,
        uncertainty_display='STANDARD', category_dividers=False,
        legend=[.64, .79, .955, .95] if independent else [.64, .61, .955, .80],
        guides=[dict(id='unity', x_low=.5, x_high=4.5, y_low=1., y_high=1.,
                     color='#777777', line_style=10, label='')],
        ticks=[dict(x=float(slot), label=label(trigger)) for slot, trigger in
               enumerate(value['recipe']['ordered_trigger_pdgs'], 1)])
    page['panels'].append(panel)
    return page


def trigger_comparison_page(value, context, adapter, config):
    """Lay out stored trigger ratios without recomputing a scientific value."""
    role = 'balancing.trigger_comparison'
    styles = {item['id']: item for item in config['style_identities']['tunes']}
    if set(value['tunes']) - set(styles):
        raise ValueError('trigger comparison tune lacks a display style')
    labels = adapter['presentation']['species_labels']
    def label(pdg):
        if str(pdg) not in labels:
            raise ValueError('trigger comparison species label is absent')
        return species_latex_label(pdg, labels[str(pdg)])
    page = dict(filename=COMPANION_PAGES[role],
        role=role, page_index=1, page_count=1, width=1900, height=1050,
        text_pixels=34, information='', title='', header_bottom=.98,
        scientific_header='', style_header='class_patterns_sha256='+sha_bytes(
            canonical(config['style_identities']['class_line_patterns']).encode('ascii')), panels=[])
    bounds = [1.]
    for q in value['points']:
        if q['center'] is not None:
            center = float.fromhex(q['center'])
            error = float.fromhex(q['error']) if q['error'] is not None else 0.
            bounds.extend([center-error, center+error])
    yr = _padded_range(bounds, .15, False)
    yr = [min(.4, yr[0]), max(1.6, yr[1])]
    for column, sector in enumerate(value['recipe']['sectors']):
        n = len(sector['associate_pairs'])
        series = []
        for tune in [item['id'] for item in config['style_identities']['tunes']
                     if item['id'] in value['tunes']]:
            if tune not in styles:
                raise ValueError('trigger comparison tune lacks a display style')
            points = []
            for q in value['points']:
                if q['sector'] != sector['id'] or q['tune'] != tune:
                    continue
                x = float(q['slot'])
                points.append(dict(semantic_id=q['semantic_id'], bin=q['slot']-1,
                    scientific_x=x, display_x=x, x=x,
                    y=None if q['center'] is None else float.fromhex(q['center']),
                    error=None if q['error'] is None else float.fromhex(q['error']),
                    bin_low=x-.5, bin_high=x+.5, support_low=x-.5, support_high=x+.5,
                    class_id='0', value_status=q['value_status'], uncertainty_status=q['uncertainty_status'],
                    state='DRAW' if q['center'] is not None else 'MISSING_VALUE', reasons=','.join(q['reasons'])))
            series.append(dict(key=sector['id']+'.'+tune, tune=tune, class_id='0',
                color=styles[tune]['color'], marker=styles[tune]['marker'], line_style=1,
                label=tune_display_name(tune),
                legend_label=tune_display_name(tune) if column else '', emphasis='NORMAL',
                draw_mode='categories', points=points))
        captions = []
        if column == 0:
            lines = scientific_caption_lines(page, context)
            captions = [dict(x=.23, y=.835-i*.042, size=32., text=text)
                        for i, text in enumerate(lines)]
        panel = dict(id='comparison.'+sector['id'], status='AVAILABLE', log_y=False, log_x=False,
            geometry=[0.,0.,.54,.98] if column == 0 else [.54,0.,1.,.98],
            margins=[.18,0.,.27,.10] if column == 0 else [0.,.035,.27,.10],
            x_range=[.5,n+.5], y_range=yr[:],
            title=label(sector['numerator_trigger'])+' trigger / '+label(sector['denominator_trigger'])+' trigger',
            x_title='Associate Species',
            y_title='#it{Y}_{baryon trigger} / #it{Y}_{meson trigger}' if column == 0 else '',
            note='', series=series, annotations=captions, reuse=None,
            uncertainty_display='STANDARD', category_dividers=False,
            legend=[.54,.747,.945,.867],
            guides=[dict(id='unity',x_low=.5,x_high=n+.5,y_low=1.,y_high=1.,color='#777777',line_style=10,label='')],
            ticks=[dict(x=float(i), label=label(a) if a==b else '#splitline{'+label(a)+'}{'+label(b)+'}')
                   for i,(a,b) in enumerate(sector['associate_pairs'],1)])
        page['panels'].append(panel)
    move_annotation_blocks_from_panel_labels([page])
    return page


def supports_sample_comparisons(payload):
    request = payload['request_echo']
    return (request['scope']['ordered_triggers'] == [421, 4122, 521, 5122]
            and [item['id'] for item in request['profiles']] == ['inclusive'])


def sample_comparison_recipes(payload):
    if not supports_sample_comparisons(payload):
        return {}
    return {name.replace('-','_'):json_file(ROOT/'config'/f'{name}.json')
            for name in ('trigger-comparison','baryon-meson-comparison')}
