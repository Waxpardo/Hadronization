"""Assemble ROOT pages from authenticated rows, preserving scientific identities."""

import math
from dataclasses import dataclass
from types import SimpleNamespace

from .captions import (
    CORRELATION_CENTER_ONLY_DISCLOSURE, activity_proxy_caption, add_publication_captions,
    apply_cold_page_style, correlation_y_title, exact_particle_ratio_title,
    generator_display_name, p1_ratio_uncertainty_note, p1_uncertainty_display,
    species_latex_label, tune_display_name,
)
from .files import canonical, sha_bytes
from .layout import (
    _padded_range, add_correlation_scale_labels, apply_display_limits, apply_tune_ratio_scale,
    join_paired_columns, join_ratio_pads, move_annotation_blocks_from_panel_labels,
    nested_inset_geometry, reserve_annotation_headroom, reserve_correlation_scale_headroom,
    reserve_panel_label_data_headroom, reserve_spectrum_tune_key,
    synchronize_complete_comparison_y_ranges, synchronize_paired_y_ranges,
    verify_common_comparison_y_ranges,
)
from .records import (
    _render_numbers, compact_paper_status_note, partial_numerics, typed_panel_status,
)
from .renderer import DRAWING_SCHEMA
from .spectra import g9_drawing_pages
from .views import (
    _panel_key, _series_identity, activity_emphasis, activity_lines_without_markers,
    balancing_species_views, baryon_meson_views, canonical_page_name, categorical_display_x,
    checked_category_order, checked_p1_occupied_support, checked_tune_ratio_layout,
    correlation_display_scale, correlation_reference_partners, focused_extreme_pages,
    identified_correlation_rows, p1_reference_display_high, resolved_class_styles,
    selected_extreme_class_ids, species_display_order, tune_separated_activity_pages,
    tune_separated_baryon_meson_page,
)


@dataclass(frozen=True)
class Drawing:
    """Page-independent metadata for one admitted numerical result."""

    context: SimpleNamespace
    presentation: dict
    config: dict
    header: str
    information: str
    labels: dict
    order: list
    styles: dict
    class_styles: dict
    pattern_digest: str
    by_pdg: dict

    def label(self, pdg):
        """Typeset a particle only after checking its signed PDG against the archive."""
        value = self.presentation.get("species_labels", {}).get(str(pdg))
        if not isinstance(value, str) or not value:
            raise ValueError("S numerical species display label is absent: " + str(pdg))
        return species_latex_label(pdg, value)

    @property
    def independent(self):
        return getattr(self.context, "independent", False)


@dataclass(frozen=True)
class View:
    """One role and its visible rows, grouped by the panel that owns them."""

    drawing: Drawing
    role: str
    family: str
    shown: list
    grouped: dict
    pair_sign_view: bool
    teaching_view: bool
    has_tune_ratios: bool


def _drawing(context, presentation, config):
    provenance=presentation['scientific_provenance']
    header='{generator}, {beam}, #sqrt{{#it{{s}}}} = {energy} TeV'.format(
        generator=generator_display_name(**provenance['generator']),
        beam=provenance['collision_system']['beam'],
        energy=format(provenance['collision_system']['sqrt_s_gev']/1000.,'.15g'))
    classes=context.classes
    labels={str(c['id']):'{}-{}'.format(
        *(format(float(value),'.15g') for value in c['percentile_interval']))
        for c in classes}
    order=[str(c['id']) for c in reversed(classes) if not c['integrated']]
    styles={s['id']:s for s in config['style_identities']['tunes']}
    class_styles=resolved_class_styles(
        classes, config['style_identities']['class_line_patterns'])
    class_pattern_digest=sha_bytes(canonical(
        config['style_identities']['class_line_patterns']).encode('ascii'))
    tunes=context.tunes
    if any(tune not in styles for tune in tunes):
        raise ValueError('projection requests a tune without a presentation style')
    definitions=presentation['selection_definitions']
    pair_eta=definitions['pair_acceptance']['eta']
    profile_caption=context.profile_caption
    blocks=len(context.block_ids)
    events=context.events
    base_information=(profile_caption+'; |#eta_{trig,assoc}| '
                      +('#leq ' if pair_eta['operator']=='abs<=' else
                        pair_eta['operator']+' ')
                      +format(pair_eta['value'],'.15g')+
                      '; finite-MC SE: #it{K}='+str(blocks)+
                      ', #it{N}_{evt,total}='+format(events,','))
    by_pdg={p:f for f,ps in config['families'].items() for p in ps}
    return Drawing(context, presentation, config, header, base_information,
                   labels, order, styles, class_styles, class_pattern_digest, by_pdg)


def _assign_rows(context, manifest):
    """Account for every numerical row before applying presentation filters."""
    assigned={r['id']:[] for r in manifest['roles']}
    exclusions = []
    for r in context.public_rows:
        if not r['role_id']:
            exclusions.append((r['semantic_id'],'NON_NOMINAL_ROLE'))
            continue
        if (r['role_id'].startswith(('correlations.', 'balancing.')) and
                not r['trigger_pdg']):
            if not partial_numerics(context):
                raise ValueError('complete numerical point lacks a channel key')
            exclusions.append((r['semantic_id'], 'UNBOUND_TEST_CHANNEL'))
            continue
        if r['family'] == 'sample_counts':
            exclusions.append((r['semantic_id'], 'S_OWNS_TABLE_EXPORT'))
            continue
        if r['role_id'] not in assigned: raise ValueError('undeclared render role')
        _render_numbers(r)
        assigned[r['role_id']].append(r)
    return assigned, exclusions


def _role_views(assigned, presentation, config):
    views = []
    for role, rows in sorted(assigned.items()):
        if role == 'balancing.baryon_meson.activity':
            views.extend((role, subset, filename, triggers)
                         for filename, subset, triggers in baryon_meson_views(
                             rows, presentation, config['presets']['paper_default']))
        else:
            views.append((role, rows, None, None))
    return views


def _select_view(drawing, role, family, rows, view_triggers, exclusions):
    """Apply trigger, pair and tune filters, retaining exclusion reasons."""
    context = drawing.context
    config, presentation = drawing.config, drawing.presentation
    reference_tune = context.reference_tune
    paper = config['presets']['paper_default']
    configured_charm = str(paper['trigger_pdgs'][0])
    if ((family in ('balancing', 'correlations') and
         role.endswith('charm')) or
        role == 'balancing.baryon_meson.activity'):
        science_charm = {r['trigger_pdg'] for r in rows
                         if r['trigger_pdg'] in ('411', '421')}
        if science_charm and configured_charm not in science_charm:
            raise ValueError('configured charm meson lacks numerical '
                             'science tuples: '+configured_charm)
    allowed_triggers = {str(value) for value in (view_triggers or (
        paper['baryon_meson_trigger_pdgs']
        if role == 'balancing.baryon_meson.activity' else
        paper['trigger_pdgs']))}
    trigger_shown = [r for r in rows if r['trigger_pdg'] in
                     allowed_triggers] if family in ('balancing',
                     'correlations') else rows
    trigger_shown_ids = {r['semantic_id'] for r in trigger_shown}
    exclusions.extend((r['semantic_id'], 'PRESENTATION_TRIGGER_FILTER')
                      for r in rows if r['semantic_id'] not in
                      trigger_shown_ids)
    correlation_view = config['layout']['correlation_view']
    pair_sign_view = (family == 'correlations' and
                      correlation_view == 'monash_pair_sign' and reference_tune is not None)
    teaching_view = (family == 'correlations' and
                     correlation_view in ('monash_pair_sign',
                                          'monash_balance') and reference_tune is not None)
    if family == 'correlations':
        unfiltered = trigger_shown
        if pair_sign_view:
            trigger_shown = identified_correlation_rows(trigger_shown)
        else:
            reference_pairs = {(str(p['trigger_pdg']),
                str(p['associate_pdg'])) for p in presentation['pairs']
                if p['sign'] == -1 and abs(p['associate_pdg']) ==
                abs(p['reference_meson_pdg'])}
            trigger_shown = [r for r in trigger_shown
                if (r['trigger_pdg'], r['associate_pdg']) in reference_pairs]
        selected_ids = {r['semantic_id'] for r in trigger_shown}
        exclusions.extend((r['semantic_id'], 'PRESENTATION_CORRELATION_SCOPE')
                          for r in unfiltered if r['semantic_id'] not in
                          selected_ids)
    if teaching_view:
        shown = [r for r in trigger_shown if r['tune'] == reference_tune and
                 not r['reference_tune']]
        shown_ids = {r['semantic_id'] for r in shown}
        exclusions.extend((r['semantic_id'], 'PRESENTATION_TUNE_FILTER')
                          for r in trigger_shown if r['semantic_id'] not in
                          shown_ids)
    else:
        shown = trigger_shown
    grouped = {}
    for row in shown:
        if pair_sign_view:
            suffix = "subtraction" if row["component"] == "OS_MINUS_SS" else "identified"
            key = f"correlation.teaching.{row['trigger_pdg']}.{suffix}"
        elif teaching_view:
            suffix = "lower" if row["component"] == "OS_MINUS_SS" else "upper"
            key = f"correlation.balance.{row['trigger_pdg']}.{suffix}"
        else:
            key = _panel_key(row, drawing.by_pdg, presentation)
        grouped.setdefault(key, []).append(row)
    ratios = checked_tune_ratio_layout(
        context.tunes, reference_tune, rows, role,
        partial=partial_numerics(context), independent=drawing.independent)
    return View(drawing, role, family, shown, grouped, pair_sign_view,
                teaching_view, ratios and not teaching_view)


def _balance_recipe(view, add):
    role, has_tune_ratios = view.role, view.has_tune_ratios
    label = view.drawing.label
    reference = tune_display_name(view.drawing.context.reference_tune)
    triggers = sorted({r["trigger_pdg"] for r in view.shown if r["trigger_pdg"]},
                      key=lambda pdg: (abs(int(pdg)), int(pdg) < 0))
    integrated='.integrated.' in role
    title=('Multiplicity-integrated' if integrated else 'Multiplicity-dependent')+' '+role.split('.')[-1]+' balancing'
    width,height=1900,1250
    for ti,t in enumerate(triggers):
        left=ti/len(triggers); right=(ti+1)/len(triggers)
        add('upper.'+t,[left,.30 if has_tune_ratios else 0.,right,.89],
            title=label(t)+' trigger',x_title='' if has_tune_ratios else 'Associate species',
            y_title='#it{Y} = #frac{#it{N}_{OS} - #it{N}_{SS}}{#it{N}_{trig}}',categorical=True,
            log_y=True,ratio=False,legend=False)
        if has_tune_ratios:
            add('lower.'+t,[left,0.,right,.30],title='',
                x_title='Associate species',
                y_title='#it{Y} / #it{Y}_{' + reference + '}',categorical=True,
                log_y=False,ratio=True,legend=False)
    return title, view.drawing.information, width, height


def _baryon_meson_recipe(view, view_triggers, add):
    presentation, label = view.drawing.presentation, view.drawing.label
    grouped, has_tune_ratios = view.grouped, view.has_tune_ratios
    title='Balancing baryon / reference-meson ratio versus activity'
    width,height=1900,1250
    for i,trigger in enumerate(view_triggers):
        t=str(trigger)
        sector=presentation['trigger_sectors'][t]
        left=i/len(view_triggers); right=(i+1)/len(view_triggers)
        for half in (('upper','lower') if has_tune_ratios else ('upper',)):
            name='.'.join((half,sector,t)); members=grouped.get(name,[])
            exact_ratio_title = exact_particle_ratio_title(members, label)
            add(name,[left,.32 if half=='upper' and has_tune_ratios else 0.,right,
                      .89 if half=='upper' else .32],
                title=(label(t)+' trigger: '+exact_ratio_title
                       if half=='upper' else ''),
                x_title='' if half=='upper' and has_tune_ratios else
                    'Multiplicity Percentile Interval (%)',
                y_title=('#it{Y}_{baryon}/#it{Y}_{meson}'
                         if half=='upper' else 'TUNE/Monash'),
                log_y=False,ratio=half=='lower',legend=False)
    return title, view.drawing.information, width, height


def _multiplicity_recipe(view, add):
    drawing, has_tune_ratios = view.drawing, view.has_tune_ratios
    context, presentation = drawing.context, drawing.presentation
    reference_tune, threshold = context.reference_tune, context.activity_threshold
    config, order, independent = drawing.config, drawing.order, drawing.independent
    definitions = presentation["selection_definitions"]
    title=''
    activity=next(item for item in definitions['activities']
                  if item['id']==context.activity_id)
    selection=context.activity_selection
    information=activity_proxy_caption(
        selection, threshold, activity['eta_window'])
    # Use a portrait layout: a dominant log-y
    # spectrum, a compact ratio pad and an embedded percentile inset.
    # The numerical archive retains all 4096 bins.  The paper page is
    # later restricted to the reference-tune occupied range so rare
    # single-event bins in another tune do not flatten the comparison.
    width,height=1050,1360
    add('upper.distribution',[0.,.26 if has_tune_ratios else 0.,1.,.98],
        title='',x_title='' if has_tune_ratios else 'Multiplicity #it{N}_{ch}',
        y_title='Normalized event counts',log_y=True,legend=True)
    if has_tune_ratios:
        add('lower.ratio',[0.,0.,1.,.26],title='',x_title='Multiplicity #it{N}_{ch}',y_title='TUNE/'+tune_display_name(reference_tune),ratio=True)
    # Nested-pad placement, retaining its physical aspect.
    reference_classes = [item for activity in presentation['activity_boundaries']
                         if activity['tune'] == reference_tune and activity['activity_id'] == context.activity_id
                         for item in activity['classes'] if not item['empty'] and item['id'] in order]
    occupied = getattr(context,'p1_occupied_support',None)
    inset_available = (reference_tune is not None and (not independent or (
        len(reference_classes) == 11 and occupied and occupied['high'] > occupied['positive_low'])))
    if inset_available:
        add('inset.monash_boundaries',
            nested_inset_geometry(config['layout']['p1_inset_geometry'],
                [0.,.26 if has_tune_ratios else 0.,1.,.98],width,height),
            title='',x_title='Multiplicity #it{N}_{ch}',
            y_title='Normalized event counts',inset=True)
    return title, information, width, height


def _correlation_recipe(view, add):
    drawing, shown, role = view.drawing, view.shown, view.role
    presentation, config, label = drawing.presentation, drawing.config, drawing.label
    tunes, reference_tune = drawing.context.tunes, drawing.context.reference_tune
    base_information = drawing.information
    pair_sign_view, teaching_view = view.pair_sign_view, view.teaching_view
    has_tune_ratios = view.has_tune_ratios
    sector=role.split('.')[-1]
    title=(('' if pair_sign_view else 'Monash balance' if teaching_view else
            'All-tune' if len(tunes)>1 else tune_display_name(tunes[0]))+' '+sector+
           ' angular correlations')
    information=(base_information+
                 '; #Delta#varphi = #varphi_{trig}-#varphi_{assoc}')
    if pair_sign_view:
        title=''
        information=(base_information+'; '+
                     CORRELATION_CENTER_ONLY_DISCLOSURE)
    width,height=1900,2600 if has_tune_ratios else 1850
    paper_triggers=[str(value) for value in
                    config['presets']['paper_default']['trigger_pdgs']
                    if presentation['trigger_sectors'][str(value)]==sector]
    for index,trigger in enumerate(paper_triggers):
        left=index/len(paper_triggers);right=(index+1)/len(paper_triggers)
        partners=correlation_reference_partners(
            presentation['pairs'], trigger)
        if pair_sign_view:
            add('correlation.teaching.'+trigger+'.identified',
                [left,.48,right,.97],
                title=label(trigger)+' trigger (Monash)',x_title='',
                y_title=correlation_y_title(shown),
                log_y=True,legend=True)
            add('correlation.teaching.'+trigger+'.subtraction',
                [left,.05,right,.48],title='',
                x_title='#Delta#varphi (rad)',
                y_title=correlation_y_title(shown, 'OS_MINUS_SS'),
                legend=True)
            continue
        if teaching_view:
            add('correlation.balance.'+trigger+'.upper',
                [left,.45,right,.89],
                title='Monash '+label(trigger)+' trigger',
                x_title='',y_title=correlation_y_title(shown),
                legend=True)
            add('correlation.balance.'+trigger+'.lower',
                [left,.08,right,.45],title='',
                x_title='#Delta#varphi (rad)',
                y_title=correlation_y_title(shown, 'OS_MINUS_SS'),legend=False)
            continue
        if has_tune_ratios:
            geometry={
                'OS': ((.73,.89),(.62,.72)),
                'SS': ((.45,.61),(.34,.44)),
                'OS_MINUS_SS': ((.17,.33),(.04,.16)),
            }
        else:
            geometry={
                'OS': ((.64,.89),None),
                'SS': ((.36,.61),None),
                'OS_MINUS_SS': ((.08,.33),None),
            }
        for component,(main_range,compare_range) in geometry.items():
            caption=component.replace('OS_MINUS_SS','OS - SS')
            caption_title=(label(trigger)+' trigger, OS - SS'
                           if component=='OS_MINUS_SS' else
                           label(trigger)+' trigger #rightarrow '+
                           label(partners[component])+', '+component)
            add('correlation.main.'+trigger+'.'+component,
                [left,main_range[0],right,main_range[1]],
                title=caption_title,
                x_title='' if component!='OS_MINUS_SS' or
                    has_tune_ratios else
                    '#Delta#varphi (rad)',
                y_title=correlation_y_title(shown, component),legend=False)
            if compare_range:
                add('correlation.compare.'+trigger+'.'+component,
                    [left,compare_range[0],right,compare_range[1]],
                    title='',
                    x_title='#Delta#varphi (rad)'
                        if component=='OS_MINUS_SS' else '',
                    y_title=caption+' / '+tune_display_name(reference_tune),
                    ratio=True,legend=False)
    return title, information, width, height


def _view_page(view, view_filename, view_triggers):
    """Choose panel geometry before assigning points and ranges."""
    role, family = view.role, view.family
    recipes = []

    def add(name, geometry, **options):
        recipes.append((name, geometry, options))

    if role == "balancing.baryon_meson.activity":
        title, information, width, height = _baryon_meson_recipe(view, view_triggers, add)
    elif family == "balancing":
        title, information, width, height = _balance_recipe(view, add)
    elif role == "multiplicity.composite":
        title, information, width, height = _multiplicity_recipe(view, add)
    elif family == "correlations":
        title, information, width, height = _correlation_recipe(view, add)
    else:
        title, information, width, height = "", view.drawing.information, 1100, 850

    if not recipes:
        add("unavailable", [0., 0., 1., .88], title="Unavailable",
            x_title="Bin coordinate", y_title="Value")
    page = dict(role=role, family=family, page_index=1, page_count=1,
                filename=view_filename or canonical_page_name(role),
                text_pixels=view.drawing.config["layout"]["text_pixel_size"],
                title=title, information=information, scientific_header=view.drawing.header,
                style_header="class_patterns_sha256=" + view.drawing.pattern_digest,
                header_bottom=.99 if role == "multiplicity.composite" or view.pair_sign_view else .89,
                width=width, height=height,
                panels=[_panel(view, *recipe) for recipe in recipes])
    shown, context = view.shown, view.drawing.context
    if family == 'correlations' and shown:
        axis_ids = {r['axis'] for r in shown}
        if len(axis_ids) != 1:
            raise ValueError('correlation axis is ambiguous')
        axis = next((item for item in context.axes if item['id'] in
                     axis_ids), None)
        if axis is None or len(axis['edges']) < 2:
            raise ValueError('correlation axis is absent')
        domain = [float.fromhex(axis['edges'][0]),
                  float.fromhex(axis['edges'][-1])]
        for panel in page['panels']:
            panel['x_range'] = domain[:]
    if role.startswith('balancing.activity.'):
        for panel in page['panels']:
            panel['geometry'][1] *= .79/.90
            panel['geometry'][3] *= .79/.90
    return page


def _panel_species(view, name, members, options):
    role, family, context = view.role, view.family, view.drawing.context
    present_species={r['associate_pdg'] for r in members
                     if r['associate_pdg']}
    if (family == 'balancing' and
            role != 'balancing.baryon_meson.activity' and
            getattr(context, 'cold', False)):
        trigger_key=name.rsplit('.',1)[-1]
        declared=getattr(context, 'category_orders', {}).get(
            role, {}).get(trigger_key)
        species=checked_category_order(
            declared, present_species,
            partial_numerics(context),
            role, trigger_key)
        species=species_display_order(species)
    else:
        species=(species_display_order(present_species)
                 if options.get('categorical') else
                 sorted(present_species,key=lambda p:abs(int(p))))
    return species


def _points(view, values, species, options, ident, display_scale):
    """Preserve scientific coordinates independently of categorical offsets."""
    role, family = view.role, view.family
    order, tunes = view.drawing.order, view.drawing.context.tunes
    categorical_dodge = view.drawing.config["layout"]["categorical_tune_dodge"]
    tune, cl = ident["tune"], ident.get("class_id", "")
    points=[]
    for r in values:
        v=_render_numbers(r); low,high=v['bin_low'],v['bin_high']; sl,sh=low,high
        if family=='balancing':
            base=float((species.index(r['associate_pdg']) if options.get('categorical') else order.index(r['class_id']))+1)
            display_class=(r['class_id'] if role==
                'balancing.baryon_meson.activity' else cl)
            scientific_x=base
            x=categorical_display_x(
                base,role,display_class,tune,tunes,order,
                categorical_dodge, bool(r['reference_tune']))
        else:
            x=None if sl is None or sh is None or sl>=sh else (sl+sh)/2
            scientific_x=x
        state='EMPTY_SUPPORT' if x is None else 'MISSING_VALUE' if v['value'] is None else 'DRAW'
        points.append({'semantic_id':r['semantic_id'],'bin':int(r['bin_index']) if r['bin_index'] else -1,
            'scientific_x':scientific_x,'display_x':x,
            'x':x,'y':None if v['value'] is None else v['value']*display_scale,
            'error':None if v['finite_mc_error'] is None else v['finite_mc_error']*display_scale,
            'bin_low':low,'bin_high':high,'support_low':sl,
            'support_high':sh,'class_id':r['class_id'],
            'value_status':r['value_status'],
            'uncertainty_status':r['uncertainty_status'],
            'reasons':r['reasons'],'state':state})
    points.sort(key=lambda q:(q['x'] is None,q['x'] or 0,q['semantic_id']))
    return points


def _series_style(view, ident, species):
    drawing, role = view.drawing, view.role
    tune, cl = ident["tune"], ident.get("class_id", "")
    label = drawing.label
    if role == "balancing.baryon_meson.activity":
        return (1 + species.index(ident["associate_pdg"]),
                label(ident["associate_pdg"]) + " / " + label(ident["reference_pdg"]))
    if view.family != "correlations":
        class_series = view.family == "balancing" and ".activity." in role
        legend = drawing.labels[cl] + "%" if class_series and cl else tune_display_name(tune)
        return drawing.class_styles.get(cl, 1), legend

    component = ident["component"]
    line_style = {"OS": 1, "SS": 2, "OS_MINUS_SS": 7}[component]
    if not view.pair_sign_view:
        return line_style, component if view.teaching_view else tune
    if component == "OS_MINUS_SS":
        return line_style, "OS - SS"
    if ident["associate_pdg"]:
        trigger = int(ident["trigger_pdg"])
        return line_style, label(trigger) + " - " + label(-trigger if component == "OS" else trigger)
    return line_style, {"OS": "HF opposite sign (OS)", "SS": "HF same sign (SS)"}[component]


def _panel_series(view, members, species, options):
    role, family = view.role, view.family
    tunes, classes = view.drawing.context.tunes, view.drawing.context.classes
    groups = {}
    for r in members:
        ident=_series_identity(r);key='|'.join(ident.values())
        groups.setdefault(key,[]).append(r)
    series=[]
    extreme_ids=set(selected_extreme_class_ids(classes))
    for key,values in sorted(groups.items(),key=lambda kv:(
            kv[1][0]['class_id'] in extreme_ids,
            tunes.index(kv[1][0]['tune']),
            int(kv[1][0]['class_id'] or 0),kv[0])):
        ident = _series_identity(values[0])
        tune, cl = ident["tune"], ident.get("class_id", "")
        display_scale = correlation_display_scale(role, ident, view.drawing.config)
        points = _points(view, values, species, options, ident, display_scale)
        line_style, legend_label = _series_style(view, ident, species)
        same_sign = view.pair_sign_view and ident["component"] == "SS"
        style = view.drawing.styles[tune]
        legend = options.get("legend") and (
            role != "balancing.baryon_meson.activity" or tune == view.drawing.context.reference_tune)
        mode = "curve"
        if family in {"correlations", "multiplicity"}:
            mode = "histogram"
        elif options.get("categorical") or role == "balancing.baryon_meson.activity":
            mode = "categories"
        series.append(dict(key=key, identity=ident, tune=tune, class_id=cl,
                           display_y_scale=display_scale,
                           color="#000000" if view.pair_sign_view else style["color"],
                           marker="open_circle" if same_sign else style["marker"],
                           line_style=7 if same_sign else line_style, label=legend_label,
                           emphasis=activity_emphasis(role, cl, classes),
                           legend_label=legend_label if legend else "",
                           draw_mode=mode, points=points))
    return series


def _distribution_ranges(drawing, series, valid, log_y):
    context, independent = drawing.context, drawing.independent
    occupied = getattr(context, "p1_occupied_support", None)
    if occupied is None and not partial_numerics(context):
        raise ValueError("S numerical ROOT lacks authenticated P1 occupied support")
    if (occupied is not None and
            occupied['high'] <= occupied['positive_low'] and
            not partial_numerics(context) and not independent):
        raise ValueError('complete numerical P1 positive support absent')
    xr=(checked_p1_occupied_support(occupied, series)[0]
        if occupied is not None else [0.,1.])
    visible=[q for q in valid if q['x'] is not None and xr[0]<=q['x']<=xr[1]]
    yr=_padded_range([z for q in visible for z in (q['y'],q['y']-(q['error'] or 0),q['y']+(q['error'] or 0))],.10,log_y)
    note='Finite-MC SE band; full bin errors saved in ROOT'
    positive=[q['y'] for q in visible if q['y']>0]
    if log_y and positive:
        # One decade below the smallest positive visible center;
        # nearly cancelling lower errors must not set a log floor.
        yr[0]=max(yr[0],min(positive)/10.)
        # The paper axis shows the full logarithmic count scale.
        # Extend farther for a future sample with rarer occupied
        # bins instead of clipping its authenticated support.
        # Leave the 10^-8 tick/label clear of the ratio-pad seam.
        if not independent:
            yr[0]=min(yr[0],3e-9)
        yr[1]=max(yr[1],1.)
        if independent:
            peak=max(q['y']+(q['error'] or 0.) for q in visible)
            # Keep the scientific caption and tune key clear in
            # samples whose occupied support has tall single bins.
            yr[1]=max(yr[1],yr[0]*math.exp(math.log(peak/yr[0])/.53))
        # The exact errors also remain in ROOT/drawing record.
    return xr, yr, note


def _panel_axes(view, name, options, series, species, valid):
    family = view.family
    padding = view.drawing.config["layout"]["axis_padding_fraction"]
    label, labels, order = view.drawing.label, view.drawing.labels, view.drawing.order
    has_tune_ratios = view.has_tune_ratios
    log_y=options.get('log_y',False)
    signed_linear=family=='balancing' and any(
        q['y']-(q['error'] or 0)<=0 for q in valid)
    if signed_linear: log_y=False
    bounds=[z for q in valid for z in (q['y'],q['y']-(q['error'] or 0),q['y']+(q['error'] or 0))]
    if options.get('ratio'): bounds.append(1.)
    yr=_padded_range(bounds,padding,log_y)
    xs=[z for q in valid for z in (q['support_low'],q['support_high']) if z is not None]
    xr=[min(xs),max(xs)] if xs else [0.,1.]; ticks=[];note=''
    if family=='balancing' and name!='unavailable':
        tick_labels=[label(p) for p in species] if options.get('categorical') else [labels[c] for c in order]
        xr=[.5,len(tick_labels)+.5] if tick_labels else [.5,1.5]
        # Shared categorical coordinates appear once, below the lower
        # tune-comparison pad; duplicating them cuts into its title.
        if not (has_tune_ratios and name.startswith('upper.')):
            ticks=[{'x':float(i+1),'label':label}
                   for i,label in enumerate(tick_labels)]
    elif name=='upper.distribution':
        xr, yr, note = _distribution_ranges(view.drawing, series, valid, log_y)
    if family == "correlations" and options.get("x_title"):
        angles = [(-math.pi, "-#pi"), (-math.pi / 2, "-#pi/2"), (0., "0"),
                  (math.pi / 2, "#pi/2"), (math.pi, "#pi"), (3 * math.pi / 2, "3#pi/2")]
        ticks = [dict(x=value, label=text) for value, text in angles
                 if xr[0] - 1e-12 <= value <= xr[1] + 1e-12]
    if log_y:
        for q in valid:
            if q['y']<=0:q['state']='LOG_NONPOSITIVE'
    if signed_linear:
        note='signed y uses linear scale'
    return xr, yr, ticks, log_y, signed_linear, note


def _panel_note(view, name, series, valid, note):
    role, family = view.role, view.family
    missing=[q for s in series for q in s['points']
             if q['state']!='DRAW']
    if missing:
        status_note='{} missing (#times)'.format(len(missing))
        if name != 'upper.distribution':
            note=(note+'; ' if note else '')+status_note
        else:
            note+='; #times = unavailable'
    state_keys=[]
    if any(q['uncertainty_status']=='AVAILABLE_ZERO_DISPERSION'
           for q in valid):
        state_keys.append('exact-zero SE saved in ROOT')
    if any(q['error'] is None for q in valid):
        state_keys.append('? = withheld SE')
    if state_keys:
        note=(note+'; ' if note else '')+'; '.join(state_keys)
    note=p1_ratio_uncertainty_note(role,name,valid,note)
    if family=='balancing' and name.startswith('lower.'):
        # The signed zero guide and the upper-pad note already carry
        # this explanation; status crosses show missing points. A
        # second footer collides with the categorical x-title.
        note=''
    return note


def _panel_geometry(view, name, options):
    role, family = view.role, view.family
    pair_sign_view, teaching_view = view.pair_sign_view, view.teaching_view
    has_tune_ratios, independent = view.has_tune_ratios, view.drawing.independent
    small=family=='balancing'
    margins=[.20,.035,.22,.17] if small else [.14,.04,.16,.10]
    legend=[.24,.68,.96,.82] if small else [.59,.69,.95,.85]
    if small and has_tune_ratios and name.startswith('upper.'):
        margins=[.20,.035,.10,.17]
    if small and has_tune_ratios and name.startswith('lower.'):
        margins=[.20,.035,.43,.17]
    if role=='balancing.baryon_meson.activity':
        # The panel-level particle-ratio key is intentionally absent;
        # keep only enough headroom for the trigger title itself.
        margins=[.20,.035,.32,.10]; legend=[.23,.80,.98,.91]
    if family=='correlations':
        margins=[.17,.04,
                 .29 if options.get('x_title') else .13,
                 .10]
        legend=[.48,.63,.96,.93]
        if pair_sign_view:
            margins[3]=.22
        if teaching_view and name.endswith('.upper'):
            legend=[.62,.91,.96,.98]
        if pair_sign_view and name.endswith('.identified'):
            legend=[.20,.62,.66,.75]
        if pair_sign_view and name.endswith('.subtraction'):
            legend=[.20,.63,.70,.76]
    if name=='upper.distribution':
        margins=[.16,.045,.14 if independent and not has_tune_ratios else .0,.12]
        legend=[.76,.750,.95,.870]
    if name=='lower.ratio': margins=[.16,.045,.34,.0]
    return margins, legend


def _panel(view, name, geometry, options):
    context, config = view.drawing.context, view.drawing.config
    role, family = view.role, view.family
    members = view.grouped.get(name, [])
    species = _panel_species(view, name, members, options)
    series = _panel_series(view, members, species, options)
    valid = [q for s in series for q in s["points"] if q["state"] == "DRAW"]
    xr, yr, ticks, log_y, signed_linear, note = _panel_axes(
        view, name, options, series, species, valid)
    margins, legend = _panel_geometry(view, name, options)
    if valid:
        note = _panel_note(view, name, series, valid, note)
        status='AVAILABLE'
    else:
        status, note = typed_panel_status(context, members)
        note = compact_paper_status_note(status, note)
        if family=='balancing' and name.startswith('lower.'):
            # The comparison pad is too shallow for both status and
            # cause text beside categorical labels. Its point codes
            # remain exact in the ROOT and drawing record.
            note=''
    panel={'id':name,'status':status,'log_y':log_y,'log_x':False,'geometry':geometry,
           'x_range':xr,'y_range':yr,'title':options.get('title',''),'x_title':options['x_title'],'y_title':options['y_title'],
           'note':note,'series':series,'guides':[],'ticks':ticks,'margins':margins,'legend':legend,'reuse':None,
           'category_dividers':(
               config['layout']['activity_category_dividers']
               if role.startswith('balancing.') else True),
           'uncertainty_display':p1_uncertainty_display(context.synthetic)
               if role=='multiplicity.composite' else
               'STANDARD'}
    if options.get('ratio'):
        panel['guides'].append({'id':'unity','x_low':xr[0],'x_high':xr[1],'y_low':1.,'y_high':1.,'color':'#777777','line_style':10,'label':''})
    if signed_linear:
        panel['guides'].append({'id':'signed_zero','x_low':xr[0],
            'x_high':xr[1],'y_low':0.,'y_high':0.,
            'color':'#777777','line_style':7,'label':''})
    return panel


def _sync_multiplicity_axes(pages, drawing):
    context, presentation = drawing.context, drawing.presentation
    reference_tune = context.reference_tune
    labels, order = drawing.labels, drawing.order
    mult={p['id']:p for page in pages if page['role']=='multiplicity.composite' for p in page['panels']}
    if mult and reference_tune is None:
        occupied = context.p1_occupied_support
        if occupied:
            mult['upper.distribution']['x_range'][1] = max(1., occupied['high'])
    if mult and 'inset.monash_boundaries' not in mult:
        lower=mult.get('lower.ratio')
        if lower:
            lower['x_range']=mult['upper.distribution']['x_range'][:]
            lower['guides'][0].update(x_low=lower['x_range'][0],x_high=lower['x_range'][1])
    if mult and 'inset.monash_boundaries' in mult:
        top=mult['upper.distribution']; inset=mult['inset.monash_boundaries']
        # Use the complete populated reference-tune range for the shared
        # linear paper axis. Other tunes retain their complete 4096-bin
        # numerical distributions in ROOT, including farther-tail entries.
        monash_series=[series for series in top['series']
                       if series['tune']==reference_tune]
        top['x_range'][1]=p1_reference_display_high(top['series'], reference_tune)
        active_bounds=[b for activity in presentation['activity_boundaries']
                       if activity['activity_id']==context.activity_id and
                       activity['tune']==reference_tune
                       for b in activity['classes'] if not b['empty']]
        if active_bounds:
            if any(b['low'] is None or b['high'] is None for b in active_bounds):
                raise ValueError('typed P1 class interval lacks an edge')
            rightmost_low=max(b['low'] for b in active_bounds)
            if rightmost_low >= top['x_range'][1]:
                raise ValueError('P1 reference classes exceed display support')
        lower=mult.get('lower.ratio')
        if lower:
            lower['x_range']=top['x_range'][:]
            lower['guides'][0].update(x_low=top['x_range'][0],x_high=top['x_range'][1])
        occupied = getattr(context, "p1_occupied_support", None)
        inset.update(reuse={'panel':'upper.distribution','tune':reference_tune},
            status=top['status'],
            x_range=[1.0,top['x_range'][1]],
            y_range=top['y_range'][:],log_y=True, log_x=True,
            margins=[.18,.065,.25,.20],
            uncertainty_display='DENSE_BAND',
            x_title='Multiplicity #it{N}_{ch}')
        if (occupied is not None and
                occupied['high'] <= occupied['positive_low']):
            inset['status']='NOT_MATERIALIZED'
            inset['note']='No positive occupied #it{N}_{ch} bin in partial sample'
        for activity in presentation['activity_boundaries']:
            if activity['activity_id'] != context.activity_id:
                continue
            tune=activity['tune']
            if tune != reference_tune:
                continue
            for b in activity['classes']:
                class_id = b['id']
                if class_id not in order or b['empty']:
                    continue
                if b['low'] is None:
                    raise ValueError('nonempty numerical class boundary lacks low edge')
                if b['high'] is None or b['high'] < b['low']:
                    raise ValueError('typed P1 class interval has no inclusive upper edge')
                boundary = float(b['low'])
                guide = {
                    'id':'class.'+tune+'.'+class_id,
                    'x_low':boundary,'x_high':float(b['high']+1),
                }
                class_definition=labels[class_id]+'%'
                inset['guides'].append({
                    'id':guide['id'],
                    'x_low':guide['x_low'],'x_high':guide['x_high'],
                    'y_low':inset['y_range'][0],
                    'y_high':inset['y_range'][1],
                    'color':'#666666','line_style':2,
                    'label':class_definition})
    if mult and 'inset.monash_boundaries' in mult:
        inset['note']=''
        inset['ticks']=[]
        inset_values=[point['y'] for series in monash_series for point in series['points']
                      if point['state']=='DRAW' and point['display_x'] is not None
                      and inset['x_range'][0]<=point['display_x']<=inset['x_range'][1]
                      and point['y']>0]
        if inset_values:
            low=max(min(inset_values)*.5,1e-300)
            inset['y_range']=[low,max(max(inset_values)*3.,low*10.)]
        for guide in inset['guides']:
            guide['y_low']=inset['y_range'][0]
            guide['y_high']=inset['y_range'][1]


def _expand_views(pages, drawing):
    context, config = drawing.context, drawing.config
    independent, tunes = drawing.independent, context.tunes
    presentation = drawing.presentation
    pages = balancing_species_views(pages, context, config)
    unavailable_views = []
    extremes = selected_extreme_class_ids(context.classes)
    empty_extreme = independent and len(tunes) > 1 and len(extremes) == 3 and any(
        item['empty'] for activity in presentation['activity_boundaries']
        for item in activity['classes'] if item['id'] in extremes)
    if empty_extreme:
        focused = []
        unavailable_views.append(dict(view='activity_extreme_intervals',
                                      reason='EMPTY_PERCENTILE_INTERVAL'))
    else:
        focused = focused_extreme_pages(pages, context, config['layout']['axis_padding_fraction'])
    tune_order = [item['id'] for item in config['style_identities']['tunes']
                  if not independent or item['id'] in tunes]
    if len(tune_order) == 3:
        pages = tune_separated_activity_pages(pages, tune_order)
        pages.extend(tune_separated_activity_pages(focused, tune_order))
    else:
        pages.extend(focused)
    activity_lines_without_markers(pages)
    if len(tune_order) == 3:
        pages.append(tune_separated_baryon_meson_page(pages, tune_order))
    return pages, unavailable_views


def _paginate(pages, config):
    maximum=config['layout']['maximum_panels_per_page']
    if maximum < 6:
        paginated=[]
        for page in pages:
            panels=page['panels']; count=(len(panels)+maximum-1)//maximum
            for index in range(count):
                part=dict(page, page_index=index+1, page_count=count,
                          filename=canonical_page_name(page['role'],index+1,count),
                          panels=panels[index*maximum:(index+1)*maximum])
                for pi,panel in enumerate(part['panels']):
                    panel['geometry']=[pi/len(part['panels']),0.,(pi+1)/len(part['panels']),.90]
                paginated.append(part)
        pages=paginated
    return pages


def _finish_layout(pages, drawing):
    """Preserve the order of dependent range, caption and clearance adjustments."""
    context, config = drawing.context, drawing.config
    join_ratio_pads(pages)
    synchronize_paired_y_ranges(pages)
    apply_display_limits(pages)
    for page in pages:
        if page['role'].startswith('correlations.'):
            for panel in page['panels']:
                if panel['geometry'][0]==0:
                    panel['margins'][0] += .05
    join_paired_columns(pages)
    apply_cold_page_style(pages,context)
    add_publication_captions(pages,context)
    add_correlation_scale_labels(pages,require_drawn=drawing.independent)
    apply_tune_ratio_scale(pages, config)
    reserve_spectrum_tune_key(pages)
    move_annotation_blocks_from_panel_labels(pages)
    reserve_annotation_headroom(pages)
    reserve_correlation_scale_headroom(pages)
    synchronize_paired_y_ranges(pages)
    reserve_panel_label_data_headroom(pages)
    synchronize_complete_comparison_y_ranges(pages)
    synchronize_paired_y_ranges(pages)
    verify_common_comparison_y_ranges(pages)


def drawing_plan(projection, manifest, config):
    """Lay out all pages before narrowing any saved role or filename selection."""
    if not isinstance(projection, SimpleNamespace) or not projection.cold:
        raise ValueError("paper layout requires S-admitted cold numerics")
    context = projection
    if context.request_id != manifest["request_id"]:
        raise ValueError("projection/layout request identity differs")
    drawing = _drawing(context, manifest["presentation"], config)
    assigned, exclusions = _assign_rows(context, manifest)
    families = {item["id"]: item["family"] for item in manifest["roles"]}
    pages = []
    for role, rows, filename, triggers in _role_views(assigned, drawing.presentation, config):
        if families[role] == "kinematics":
            continue
        view = _select_view(drawing, role, families[role], rows, triggers, exclusions)
        pages.append(_view_page(view, filename, triggers))

    _sync_multiplicity_axes(pages, drawing)
    pages, unavailable_views = _expand_views(pages, drawing)
    pages = _paginate(pages, config)
    if "spectra.signed_heavy" in assigned:
        pages.extend(g9_drawing_pages(
            context, assigned["spectra.signed_heavy"], config, drawing.header,
            drawing.information, drawing.presentation["species_labels"]))
    _finish_layout(pages, drawing)
    plan = dict(schema=DRAWING_SCHEMA, request_id=manifest["request_id"],
                pages=pages, exclusions=sorted(exclusions))
    if drawing.independent:
        plan["unavailable_views"] = unavailable_views
    return plan
