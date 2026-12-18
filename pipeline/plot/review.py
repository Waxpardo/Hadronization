"""Check the synthetic review packet against the publication layout and status rules."""


from .captions import CORRELATION_CENTER_ONLY_DISCLOSURE
from .views import canonical_page_name, selected_extreme_class_ids


def review_uncertainty_presentation(page):
    """Keep retained K10 errors distinct from errors drawn in a PDF."""
    role=page['role']
    active=[(panel,point) for panel in page['panels']
            for series in panel['series'] for point in series['points']
            if point['state']=='DRAW']
    if not any(point['error'] is not None and point['error']>0
               for _,point in active):
        return role+' lacks retained finite-MC error'
    teaching=[panel for panel in page['panels']
              if panel['id'].startswith('correlation.teaching.')]
    if teaching and any(panel['uncertainty_display']=='CENTERS_ONLY'
                        for panel in teaching):
        if not page['information'].endswith(
                CORRELATION_CENTER_ONLY_DISCLOSURE):
            return role+' centers-only teaching lacks visible SE disclosure'
        return None
    if any(panel['uncertainty_display']!='CENTERS_ONLY' and
           point['error'] is not None and point['error']>0
           for panel,point in active):
        return None
    if role=='multiplicity.composite' and any(
            'SE not drawn' in panel['note'] for panel in page['panels']):
        return None
    return role+' has neither drawn finite-MC errors nor a display disclosure'


def review_packet_coverage(plan, context, config):
    """Require visible numerical test points in every approved paper panel."""
    failures = []
    if context.campaign_state != 'PARTIAL_SAMPLE':
        failures.append('review packet must be a test-only partial sample')
    if not getattr(context, 'synthetic', False):
        failures.append('review packet lacks numerical synthetic provenance')
    expected_tunes = [item['id'] for item in
                      config['style_identities']['tunes']]
    if (len(context.tunes) != len(expected_tunes) or
            set(context.tunes) != set(expected_tunes)):
        failures.append('three-tune style coverage differs')
    paper = config['presets']['paper_default']
    charm_meson = str(paper['trigger_pdgs'][0])
    compared = [tune for tune in expected_tunes
                if tune != context.reference_tune]
    page_map = {page['filename']:page for page in plan['pages']}
    if len(page_map) != len(plan['pages']):
        failures.append('review page filename collision')
    roles = ('multiplicity.composite', 'correlations.charm',
             'correlations.beauty', 'balancing.integrated.charm',
             'balancing.activity.charm', 'balancing.integrated.beauty',
             'balancing.activity.beauty',
             'balancing.baryon_meson.activity')
    def page(name):
        value = page_map.get(name)
        if value is None:
            failures.append(name+' absent')
        elif value['scientific_header'] not in (
                'TEST_ONLY / SYNTHETIC',
                'TEST_ONLY / SYNTHETIC / PARTIAL_SAMPLE'):
            failures.append(name+' lacks synthetic marking')
        return value
    def panel(owner, name):
        if owner is None:
            return None
        value = next((item for item in owner['panels']
                      if item['id'] == name), None)
        if value is None:
            failures.append(owner['filename']+'/'+name+' absent')
        return value
    def visible(item, tune=None, class_id=None):
        if item is None:
            return []
        return [point for series in item['series']
                if tune is None or series['tune'] == tune
                for point in series['points']
                if (class_id is None or point['class_id'] == class_id) and
                point['state'] == 'DRAW'
                and point['y'] is not None]
    def require_points(owner, name, tunes, minimum):
        item = panel(owner, name)
        for tune in tunes:
            if len(visible(item, tune)) < minimum:
                failures.append((owner['filename'] if owner else '?')+
                                '/'+name+'/'+tune+' lacks visible points')
        return item
    canonical = {role:page(canonical_page_name(role)) for role in roles}
    p1 = canonical['multiplicity.composite']
    main = require_points(p1, 'upper.distribution', expected_tunes, 5)
    require_points(p1, 'lower.ratio', compared, 5)
    inset = panel(p1, 'inset.monash_boundaries')
    class_count = len([item for item in context.classes
                       if not item['integrated']])
    if class_count != 11:
        failures.append('current eleven-class review domain differs')
    guides = ([] if main is None else [guide for guide in main['guides']
              if guide['id'].startswith('class.')])
    inset_guides = ([] if inset is None else [guide for guide in inset['guides']
                    if guide['id'].startswith('class.')])
    if (guides or len(inset_guides) != class_count or
            len({guide['x_low'] for guide in inset_guides}) <
            min(8, class_count)):
        failures.append('P1 current class boundaries absent/overlap')
    if len([guide for guide in inset_guides
            if guide['label'].endswith('%') and
            '[' not in guide['label'] and
            guide['x_high'] > guide['x_low']]) != class_count:
        failures.append('P1 inset percentile slice labels incomplete')
    lower=panel(p1,'lower.ratio')
    if (main is not None and inset is not None and lower is not None and
            (main['x_range'] != lower['x_range'] or
             inset['x_range'] != [1., main['x_range'][1]] or
             main['x_range'][0] != 0 or not inset['log_x'] or
             not inset['log_y'])):
        failures.append('P1 full-support aligned x domain differs')
    if main is not None and len([point for point in visible(main,
                                            context.reference_tune)
                                 if point['y'] > 0 and
                                 point['support_low'] is not None and
                                 point['support_low'] > 0]) < 5:
        failures.append('P1 reference positive occupied support invisible')
    for role, triggers in (
            ('correlations.charm', (charm_meson,'4122')),
            ('correlations.beauty', ('521','5122'))):
        owner = canonical[role]
        for trigger in triggers:
            if config['layout']['correlation_view'] == 'monash_pair_sign':
                for suffix, associate, components in (
                        ('identified', str(-int(trigger)), {'OS', 'SS'}),
                        ('subtraction', str(-int(trigger)), {'OS_MINUS_SS'})):
                    item = require_points(owner,
                        'correlation.teaching.'+trigger+'.'+suffix,
                        [context.reference_tune],
                        6 if suffix == 'identified' else 3)
                    if item is None:
                        continue
                    identities = {(s['identity']['component'],
                                   s['identity']['associate_pdg'])
                                  for s in item['series']}
                    if identities != {(component, associate)
                                      for component in components}:
                        failures.append(role+'/'+trigger+'/'+suffix+
                                        ' signed pair identity differs')
            elif config['layout']['correlation_view'] == 'monash_balance':
                upper = require_points(owner,
                    'correlation.balance.'+trigger+'.upper',
                    [context.reference_tune], 6)
                lower = require_points(owner,
                    'correlation.balance.'+trigger+'.lower',
                    [context.reference_tune], 3)
                if upper is not None and {series['identity']['component']
                        for series in upper['series']} != {'OS','SS'}:
                    failures.append(role+'/'+trigger+' OS/SS overlay differs')
                if lower is not None and {series['identity']['component']
                        for series in lower['series']} != {'OS_MINUS_SS'}:
                    failures.append(role+'/'+trigger+' subtraction differs')
            else:
                for component in ('OS', 'SS', 'OS_MINUS_SS'):
                    require_points(owner,
                        'correlation.main.'+trigger+'.'+component,
                        expected_tunes, 3)
                    require_points(owner,
                        'correlation.compare.'+trigger+'.'+component,
                        compared, 3)
    for role, triggers in (
            ('balancing.integrated.charm', (charm_meson,'4122')),
            ('balancing.integrated.beauty', ('521','5122'))):
        owner = canonical[role]
        for trigger in triggers:
            declared = getattr(context, 'category_orders', {}).get(role, {}).get(trigger)
            if not declared:
                failures.append(role+'/'+trigger+' numerical categories absent')
                continue
            categories = len(declared)
            upper = require_points(owner, 'upper.'+trigger,
                                   expected_tunes, categories-1)
            require_points(owner, 'lower.'+trigger,
                           compared, categories-1)
            if upper is not None and len({point['scientific_x']
                    for point in visible(upper)}) != categories:
                failures.append(role+'/'+trigger+' category coverage differs')
    class_ids = [str(item['id']) for item in context.classes
                 if not item['integrated']]
    for role, triggers in (
            ('balancing.activity.charm', (charm_meson,'4122')),
            ('balancing.activity.beauty', ('521','5122'))):
        owner = canonical[role]
        for trigger in triggers:
            uppers = [require_points(owner,
                      'upper.{}.{}'.format(tune, trigger),
                      [tune], len(class_ids)) for tune in expected_tunes]
            require_points(owner, 'lower.shared.'+trigger,
                           compared, len(class_ids))
            for class_id in class_ids:
                if any(not visible(upper, class_id=class_id)
                       for upper in uppers):
                    failures.append(role+'/'+trigger+'/class '+class_id+
                                    ' lacks visible point')
        focused = page('supplemental.'+role+'.extremes.pdf')
        for trigger in triggers:
            upper = panel(focused, 'upper.'+trigger)
            lower = panel(focused, 'lower.'+trigger)
            for class_id in selected_extreme_class_ids(context.classes):
                if not visible(upper, class_id=class_id):
                    failures.append(role+' focused '+trigger+'/class '+
                                    class_id+' lacks visible point')
                for tune in compared:
                    if not visible(lower, tune=tune, class_id=class_id):
                        failures.append(role+' focused '+trigger+'/'+tune+
                                        '/class '+class_id+
                                        ' comparison lacks visible point')
    p8 = canonical['balancing.baryon_meson.activity']
    for sector,trigger in (('charm',charm_meson),('beauty','521')):
        upper = require_points(p8,'upper.'+sector+'.'+trigger,
                               expected_tunes,len(class_ids))
        lower = require_points(p8,'lower.'+sector+'.'+trigger,
                               compared,len(class_ids)-1)
        if lower is not None:
            for tune in compared:
                points = [point for series in lower['series']
                          if series['tune'] == tune
                          for point in series['points']]
                if len([point for point in points
                        if point['state']=='DRAW']) < len(class_ids) and not any(
                        point['state']=='MISSING_VALUE' for point in points):
                    failures.append('P8 '+sector+'/'+tune+
                                    ' incomplete comparison lacks missing status')
        for class_id in class_ids:
            if not visible(upper,class_id=class_id):
                failures.append('P8 '+sector+'/class '+class_id+
                                ' lacks visible point')
    p8_by_tune = page(
        'supplemental.balancing.baryon_meson.activity.by_tune.pdf')
    for sector,trigger in (('charm',charm_meson),('beauty','521')):
        for tune in expected_tunes:
            require_points(p8_by_tune,
                'upper.{}.{}.{}'.format(tune, sector, trigger),
                [tune], len(class_ids))
        require_points(p8_by_tune,
            'lower.shared.{}.{}'.format(sector, trigger),
            compared, len(class_ids)-1)
    g9 = [owner for owner in plan['pages']
          if owner['role'] == 'spectra.signed_heavy']
    if len(g9) < 2:
        failures.append('representative G9 signed-species pages absent')
    for owner in g9:
        require_points(owner,'g9.absolute',expected_tunes,3)
        require_points(owner,'g9.ratio',compared,3)
    for owner in canonical.values():
        if owner is not None:
            issue=review_uncertainty_presentation(owner)
            if issue:
                failures.append(issue)
    all_points = [point for owner in plan['pages']
                  for item in owner['panels']
                  for series in item['series']
                  for point in series['points']]
    if not any(point['state'] == 'DRAW' and point['y'] < 0
               for point in all_points):
        failures.append('negative synthetic center absent')
    if not any(point['state'] == 'DRAW' and point['y'] == 0
               for point in all_points):
        failures.append('zero synthetic center absent')
    if not any(point['state'] == 'MISSING_VALUE'
               for point in all_points):
        failures.append('missing synthetic point/status rail absent')
    if not any(point['state'] == 'DRAW' and point['error'] is None
               for point in all_points):
        failures.append('withheld synthetic uncertainty case absent')
    if failures:
        raise ValueError('synthetic review coverage failed ({}): {}'.format(
            len(failures), '; '.join(failures[:16])))
    return {'schema':'hadronization_test_only_review_coverage_v1',
            'canonical_paper_pages':len(roles),
            'supplemental_extreme_pages':2,
            'supplemental_baryon_meson_pages':1,
            'representative_g9_pages':len(g9),
            'visible_points':sum(len(visible(item)) for owner in plan['pages']
                                  for item in owner['panels']),
            'p1_class_boundary_guides':len(inset_guides)}
