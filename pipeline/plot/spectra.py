"""Build signed heavy-particle spectrum pages from the G9 record."""


from .captions import g9_science_caption, species_latex_label, tune_display_name
from .files import canonical, sha_bytes
from .layout import _padded_range
from .records import NATIVE_NUMERICS, _render_numbers, partial_numerics, typed_panel_status


def g9_drawing_pages(context, rows, config, header, information, labels):
    """Lay out saved signed-species spectra; every number comes from S rows."""
    information, ratio_title, absolute_title = g9_science_caption(
        context.g9_science, context.reference_tune, context.numerics_schema)
    axes = {axis['id']: axis for axis in context.axes}
    tunes = context.tunes
    reference = context.reference_tune
    styles = {style['id']: style for style in config['style_identities']['tunes']}
    pattern_digest = sha_bytes(canonical(
        config['style_identities']['class_line_patterns']).encode('ascii'))
    pages = []
    seen = set()
    for item in context.g9_pages:
        pdg, axis_id = item['pdg'], item['axis_id']
        if (not isinstance(pdg, int) or axis_id not in axes or
                (pdg, axis_id) in seen):
            raise ValueError('G9 signed-species/axis page domain differs')
        seen.add((pdg, axis_id))
        axis = axes[axis_id]
        members = [row for row in rows if row['associate_pdg'] == str(pdg)
                   and row['axis'] == axis_id]
        if not members and not partial_numerics(context):
            raise ValueError('complete numerical G9 page has no points')
        regular_edges = [float.fromhex(edge) for edge in axis['edges']]
        if len(regular_edges) < 2:
            raise ValueError('G9 numerical axis has no regular support')
        drawn_support = [(float(row['bin_low']), float(row['bin_high']))
                         for row in members
                         if row['flow'] == 'REGULAR' and row['value'] and
                         float(row['value']) != 0 and row['bin_low'] and
                         row['bin_high']]
        if drawn_support:
            x_low = min(low for low, _ in drawn_support)
            x_high = max(high for _, high in drawn_support)
        else:
            x_low, x_high = regular_edges[0], regular_edges[-1]
        if x_low >= x_high:
            raise ValueError('G9 display axis is reversed')
        variable = axis['variable'].rsplit('_', 1)[-1]
        if variable in ('eta', 'phi'):
            # These bounded scientific axes must not collapse to the few
            # occupied bins of a sparse partial sample.
            x_low, x_high = regular_edges[0], regular_edges[-1]
        no_floor_pt = (variable == 'pt' and
                       context.numerics_schema in NATIVE_NUMERICS)
        log_x = variable == 'pt' and not no_floor_pt
        if no_floor_pt:
            if regular_edges[0] != 0. or regular_edges[1] != .5:
                raise ValueError('G9 no-floor first pT bin support differs')
            x_low = 0.
            x_high = max(x_high, regular_edges[1])
        if log_x:
            # The authenticated pT axis can span several orders of magnitude.
            # A positive center keeps the first regular bin visible; only its
            # drawn left edge is clipped by the renderer at the frame edge.
            positive_centers = [(low + high) / 2 for low, high in drawn_support
                                if (low + high) / 2 > 0]
            if not positive_centers:
                positive_centers = [(low + high) / 2
                                    for low, high in zip(regular_edges,
                                                         regular_edges[1:])
                                    if (low + high) / 2 > 0]
            x_low = min(positive_centers)
        x_title = ({'pt':'#it{p}_{T}', 'eta':'#eta', 'phi':'#varphi'}.get(
            variable, variable) +
            (' (' + axis['units'] + ')' if axis['units'] else ''))
        filename = 'G9_{}_{}.pdf'.format(pdg, axis_id)
        species_label = species_latex_label(
            pdg, labels.get(str(pdg), 'PDG '+str(pdg)))
        if not species_label.strip():
            raise ValueError('G9 signed-species label is empty')
        page = {
            'role':'spectra.signed_heavy', 'family':'kinematics',
            'page_index':1, 'page_count':1, 'filename':filename,
            'text_pixels':config['layout']['text_pixel_size'],
            'title':'G9 '+species_label+' '+x_title,
            'information':information,
            'scientific_header':header,
            'style_header':'class_patterns_sha256='+pattern_digest,
            'header_bottom':.99, 'width':1100, 'height':1200,
            'panels':[],
        }
        has_ratio = not getattr(context,'independent',False) or any(row['reference_tune'] for row in members)
        for ratio in ((False, True) if has_ratio else (False,)):
            selected = [row for row in members
                        if bool(row['reference_tune']) == ratio]
            units = {row['units'] for row in selected if row['units']}
            if len(units) > 1:
                raise ValueError('G9 panel has incompatible saved ordinate units')
            y_unit = next(iter(units), '')
            groups = {}
            for row in selected:
                groups.setdefault(row['tune'], []).append(row)
            series = []
            for tune in tunes:
                if tune not in groups:
                    continue
                points = []
                for row in groups[tune]:
                    values = _render_numbers(row)
                    flow = row['flow']
                    low, high = values['bin_low'], values['bin_high']
                    x = ((low + high) / 2 if low is not None and
                         high is not None and low < high else None)
                    state = ('FLOW_BIN' if flow != 'REGULAR' else
                             'EMPTY_SUPPORT' if x is None else
                             'MISSING_VALUE' if values['value'] is None else
                             'DRAW')
                    points.append({
                        'semantic_id':row['semantic_id'],
                        'bin':int(row['bin_index']) if row['bin_index'] else -1,
                        'scientific_x':x, 'display_x':x, 'x':x,
                        'y':values['value'], 'error':values['finite_mc_error'],
                        'bin_low':low, 'bin_high':high,
                        'support_low':low, 'support_high':high,
                        'class_id':row['class_id'],
                        'value_status':row['value_status'],
                        'uncertainty_status':row['uncertainty_status'],
                        'reasons':row['reasons'], 'state':state,
                    })
                points.sort(key=lambda point:(point['x'] is None,
                                               point['x'] or 0,
                                               point['semantic_id']))
                style = styles[tune]
                series.append({
                    'key':'G9|{}|{}|{}|{}'.format(pdg,axis_id,
                                                 'ratio' if ratio else 'absolute',
                                                 tune),
                    'identity':{'pdg':pdg, 'axis':axis_id, 'tune':tune,
                                'ratio':ratio},
                    'tune':tune, 'class_id':'', 'color':style['color'],
                    'marker':style['marker'], 'line_style':1,
                    'emphasis':'NORMAL',
                    'label':tune_display_name(tune),
                    'legend_label':'' if ratio else tune_display_name(tune),
                    'draw_mode':'histogram', 'points':points,
                })
            valid = [point for item in series for point in item['points']
                     if point['state'] == 'DRAW' and point['y'] is not None]
            y_values = [value for point in valid
                        for value in (point['y'],
                                      point['y']-(point['error'] or 0),
                                      point['y']+(point['error'] or 0))]
            if ratio:
                y_values.append(1.)
            log_y = not ratio and variable == 'pt' and bool(valid) and all(
                value > 0 for value in y_values)
            y_range = _padded_range(y_values,
                                    config['layout']['axis_padding_fraction'],
                                    log_y)
            flow_count = sum(row['flow'] != 'REGULAR' for row in selected)
            missing_count = sum(point['state'] == 'MISSING_VALUE'
                                for item in series for point in item['points'])
            note = ('flow bins retained: '+str(flow_count) if flow_count else '')
            if axis_id == 'pt':
                note += ('; ' if note else '')+(
                    '#it{p}_{T}<0 rejected; high overflow counted' if no_floor_pt else
                    '#it{p}_{T} under/overflow in denominator')
            else:
                note += ('; ' if note else '')+'no '+axis_id+' flow bins'
            if missing_count:
                note += ('; ' if note else '')+'missing bins: '+str(missing_count)
            if any(point['state'] == 'DRAW' and point['error'] is None
                   for item in series for point in item['points']):
                note += ('; ' if note else '') + (
                    'SE unavailable for unresolved ratios; see ROOT flags')
            if valid:
                panel_status = 'AVAILABLE'
            else:
                panel_status, note = typed_panel_status(context, selected)
            panel = {
                'id':'g9.ratio' if ratio else 'g9.absolute',
                'status':panel_status,
                'log_y':log_y, 'log_x':log_x,
                'geometry':[0.,.12,1.,.34] if ratio else [0.,.34 if has_ratio else .12,1.,.90],
                'x_range':[x_low,x_high], 'y_range':y_range,
                'title':'',
                'x_title':x_title if ratio or not has_ratio else '',
                'y_title':ratio_title if ratio else absolute_title,
                'note':(note if not valid or ratio else ''),
                'series':series,
                'category_dividers':True,
                'uncertainty_display':'STANDARD',
                'guides':([{'id':'unity','x_low':x_low,'x_high':x_high,
                            'y_low':1.,'y_high':1.,'color':'#777777',
                            'line_style':10,'label':''}] if ratio else []),
                'ticks':[],
                'margins':[.16,.04,.28,.08] if ratio else [.16,.04,.06 if has_ratio else .15,.13],
                'legend':[.53,.69,.95,.87] if ratio else
                         [.53,.86,.95,.98], 'reuse':None,
            }
            page['panels'].append(panel)
        pages.append(page)
    return pages
