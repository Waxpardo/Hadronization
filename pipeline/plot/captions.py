"""Labels and publication captions derived from archived particle and selection metadata."""

import math
import re

from .files import ROOT, json_file, reject_symlink_components, sha_file
from .records import INDEPENDENT_NUMERICS, NATIVE_NUMERICS, synthetic_provenance


TARGET_CAMPAIGN = ROOT / "data/campaign.json"
TARGET_CAMPAIGN_SHA256 = "abb02e9317ed18360e518fb02a7aa2976c3e4179665c7f3357e91290a6652cb8"


P1_WITHHELD_SE_DISCLOSURE = (
    "Tune-ratio SE unavailable for unresolved sparse-tail denominators; "
    "see ROOT flags")


def correlation_y_title(rows, component='OS'):
    """Label stored per-bin yields or densities without changing values."""
    quantities = {row['quantity'] for row in rows
                  if row['quantity'] != 'ratio_to_reference_tune'}
    if not quantities:
        return 'Correlation yield (units unavailable)'
    if len(quantities) != 1:
        raise ValueError('correlation panel has absent or mixed numerical units')
    quantity = next(iter(quantities))
    expected_units = {'dphi_per_trigger': 'per_trigger_per_bin',
                      'dphi_density_per_trigger': 'per_trigger_per_radian'}
    if quantity not in expected_units or any(
            row['units'] != expected_units[quantity] for row in rows
            if row['quantity'] != 'ratio_to_reference_tune'):
        raise ValueError('correlation quantity and numerical units disagree')
    numerator = ('(#it{N}_{OS}-#it{N}_{SS})' if component == 'OS_MINUS_SS'
                 else '#it{N}_{pair}')
    if quantity == 'dphi_density_per_trigger':
        return '#frac{1}{#it{N}_{trig}} #frac{d'+numerator+'}{d#Delta#varphi} (rad^{-1})'
    if quantity == 'dphi_per_trigger':
        return numerator+' / #it{N}_{trig} (per bin)'
    raise ValueError('unknown correlation numerical units')


def p1_ratio_uncertainty_note(role, panel_id, points, fallback):
    """Keep withheld finite ratio errors visible without per-point glyphs."""
    if (role == 'multiplicity.composite' and panel_id == 'lower.ratio' and
            any(point.get('state') == 'DRAW' and
                point.get('y') is not None and
                math.isfinite(point['y']) and point.get('error') is None
                for point in points)):
        return P1_WITHHELD_SE_DISCLOSURE
    return fallback


def exact_particle_ratio_title(rows, label):
    """Name the signed numerator and denominator of one yield ratio."""
    pairs = {(row['associate_pdg'], row['reference_pdg']) for row in rows
             if row.get('associate_pdg') and row.get('reference_pdg')}
    if not pairs:
        return ''
    if len(pairs) != 1:
        raise ValueError('baryon/meson panel mixes particle yield ratios')
    associate, reference = next(iter(pairs))
    return '{} / {}'.format(
        label(associate), label(reference))


def tune_display_name(tune):
    return {'MONASH': 'Monash', 'JUNCTIONS': 'SJ', 'CLOSEPACKING': 'CP'}.get(tune, tune or '')


def generator_display_name(name, version):
    if name.upper() in ('PYTHIA', 'PYTHIA 8', 'PYTHIA-8'):
        if version:
            return 'PYTHIA-' + version
        return 'PYTHIA' if name.upper() == 'PYTHIA' else 'PYTHIA-8'
    return f'{name} {version}' if version else name


def target_analysis_caption(payload):
    """Bind preview context to accepted campaign bytes, never synthetic provenance."""
    provenance=payload['provenance']
    synthetic=synthetic_provenance(payload)
    source_campaign=payload['request_echo']['sources']['campaign_id']
    if not synthetic and source_campaign!='HF_RUN3_V1':
        return '{generator}; {beam}, #sqrt{{#it{{s}}}} = {energy} TeV'.format(
            generator=generator_display_name(provenance['generator_name'],
                                             provenance['generator_version']),
            beam=provenance['collision_system'],
            energy=format(float.fromhex(provenance['energy_gev'])/1000,'.15g'))
    reject_symlink_components(TARGET_CAMPAIGN, 'target campaign descriptor')
    if sha_file(TARGET_CAMPAIGN) != TARGET_CAMPAIGN_SHA256:
        raise ValueError('target campaign descriptor SHA256 differs')
    target=json_file(TARGET_CAMPAIGN, 'target campaign descriptor')
    source_tunes = payload['request_echo']['scope']['ordered_tunes']
    if payload['schema'] == 'hadronization_projection_result_v4':
        same_tunes = (len(source_tunes) == len(set(source_tunes)) and
                      set(target['tune_order']) == set(source_tunes))
    else:
        same_tunes = target['tune_order'] == source_tunes
    if (target['schema']!='hadronization_campaign_record_v1' or
            not same_tunes):
        raise ValueError('target campaign scope differs')
    version=target['runtime']['pythia_version']
    beam=target['physics']['beam']
    energy=target['physics']['sqrt_s_gev']
    if (not isinstance(version,str) or not version or
            not isinstance(beam,str) or not beam or
            type(energy) not in (int,float) or energy<=0):
        raise ValueError('target campaign generator/collision differs')
    if not synthetic:
        if (provenance['generator_name'].upper()!='PYTHIA' or
                provenance['generator_version']!=version or
                provenance['collision_system']!=beam or
                float.fromhex(provenance['energy_gev'])!=energy):
            raise ValueError('numerical provenance contradicts target campaign')
    caption='{}; {}, #sqrt{{#it{{s}}}} = {} TeV'.format(
        generator_display_name('PYTHIA', version), beam, format(energy/1000,'.15g'))
    # Synthetic packets carry their own visible TEST_ONLY marker.  The
    # authenticated target campaign is 13.6 TeV; calling it merely planned
    # here would misdescribe the existing production dataset.
    return caption


def activity_proxy_caption(selection, threshold, eta_window):
    """Describe only the population authenticated by the typed activity cut."""
    if not (selection['charged'] and selection['final'] and
            selection['exclude_heavy_constituents'] and
            selection['pt']['low_operator']=='GT'):
        raise ValueError('P1 typed charged-final activity differs')
    return ('#it{N}_{ch}: Charged primaries, heavy flavour excluded; '
            '#it{p}_{T} > '+format(threshold,'.15g')+
            ' GeV/c, |#eta| #leq '+format(eta_window,'.15g'))


def sample_caption(payload):
    """Read sample facts from the checksum-bound campaign descriptor."""
    campaign_id = payload['request_echo']['sources']['campaign_id']
    if payload['schema'] == INDEPENDENT_NUMERICS:
        exposure = {row['tune_id']:row['count'] for row in
                    payload['request_echo']['sources']['expected_events_by_tune']}
        entries = [f'{tune_display_name(tune)} {exposure[tune]:,}' for tune in
                   payload['request_echo']['scope']['ordered_tunes']]
        incomplete = [tune_display_name(tune) for tune,count in exposure.items() if count < 10]
        suffix = ' (SE withheld for '+', '.join(incomplete)+')' if incomplete else ''
        return ['Accepted events: '+', '.join(entries)+suffix]
    if campaign_id != 'HF_RUN3_V1' and not synthetic_provenance(payload):
        return ['Generator-level sample; selection in numerical provenance']
    if sha_file(TARGET_CAMPAIGN) != TARGET_CAMPAIGN_SHA256:
        raise ValueError('caption campaign descriptor SHA256 differs')
    physics = json_file(TARGET_CAMPAIGN, 'caption campaign')['physics']
    if (physics['hard_processes'] != ['ccbar', 'bbbar'] or
            physics['heavy_hadron_decays'] != 'disabled'):
        raise ValueError('caption heavy-sample definition differs')
    return ['Hard c#bar{c}, b#bar{b}; #hat{p}_{T} #geq '+
            format(physics['pthat_min_gev'], '.15g')+' GeV/c']


def scientific_caption_lines(page, context):
    """Describe persisted selections without selecting or computing an observable."""
    lines = [context.target_analysis_caption]
    lines.extend(context.sample_caption)
    role = page['role']
    if role.startswith(('balancing.', 'correlations.')):
        profile = context.profile_definition
        eta = format(float.fromhex(profile['trigger_eta']['high']), '.15g')
        if profile['trigger_pt']['low'] is None:
            lines.append('|#eta| #leq '+eta)
        else:
            lines.append('p_{T}^{trig} #geq '+format(float.fromhex(profile['trigger_pt']['low']), '.15g')+
                         ', p_{T}^{assoc} #geq '+format(float.fromhex(profile['associate_pt']['low']), '.15g')+' GeV/c')
            lines[-1] += '; |#eta| #leq '+eta
    if role=='multiplicity.composite' or '.activity.' in role or role.endswith('.activity'):
        activity=context.activity_selection
        eta_line='|#eta| #leq '+format(float.fromhex(activity['eta_window']), '.15g')
        if eta_line in lines:
            lines.remove(eta_line)
        # Share equal eta acceptance once; unequal definitions stay explicit.
        lines = [line.removesuffix('; '+eta_line) for line in lines]
        lines.extend(['N_{ch}: Charged primaries',
            'p_{T} > '+format(float.fromhex(activity['pt']['low']), '.15g')+
            ' GeV/c; |#eta| #leq '+format(float.fromhex(activity['eta_window']), '.15g')])
    if role=='spectra.signed_heavy':
        eta=format(float.fromhex(context.g9_science['eta']['high']), '.15g')
        lines[-1] += '; |#eta| #leq '+eta
        lines.append('Normalized probability per bin')
    if (len(lines)>=3 and lines[-1].startswith('|#eta|')
            and lines[-2].startswith('Hard ')):
        eta_line=lines.pop()
        lines[-1] += '; '+eta_line
    return lines


def paper_width_cm(page):
    return 18. * (max(1., page['width'] / 1900.)
                  if '.trigger-' in page.get('filename', '') else 1.)


def body_text_pixels(page):
    return max(page['text_pixels'], math.ceil(
        9 * page['width'] / (paper_width_cm(page) * 72 / 2.54)))


def add_publication_captions(pages, context):
    """Place sample text inside frames and retain separate column titles."""
    for page in pages:
        panels=[p for p in page['panels'] if not p.get('reuse')]
        top=max(p['geometry'][3] for p in panels)
        row=[p for p in panels if p['geometry'][3]==top]
        target=min(row, key=lambda p:p['geometry'][0])
        lines=scientific_caption_lines(page,context)
        page['scientific_caption']=lines
        for panel in page['panels']: panel['annotations']=[]
        font=body_text_pixels(page)
        if page['role'] == 'spectra.signed_heavy':
            for panel in row:
                ph=page['height']*(panel['geometry'][3]-panel['geometry'][1])
                panel['margins'][3]=1.8*font/ph
        elif page['role'] != 'multiplicity.composite':
            if page['role'].startswith('balancing.'):
                page['height']=max(page['height'],2950 if len(panels)>4 else 1600)
            # Reserve only the column title above the frame. Scientific text
            # is inside the data panel at the selected reference position.
            titled=[p for p in panels if p in row or p['id'].startswith('correlation.main.')]
            for panel in titled:
                ph=page['height']*(panel['geometry'][3]-panel['geometry'][1])
                panel['margins'][3]=(3. if panel['id'].startswith('correlation.main.') else 1.8)*font/ph
        ph=page['height']*(target['geometry'][3]-target['geometry'][1])
        x=target['margins'][0]+.025
        keyfont=font+(2 if page['width']>1500 else 0)
        # ROOT centers legend text in each row. Its visible baseline lies
        # 0.39 font heights below that center with the selected Helvetica font.
        y=1.-target['margins'][3]-1.865*keyfont/ph
        step=1.30*font/ph
        if page['role'].startswith('correlations.'):
            pw=page['width']*(target['geometry'][2]-target['geometry'][0])
            x=target['margins'][0]+1.55*font/pw
            y=1.-target['margins'][3]-2.465*(font+2)/ph
        if page['role']=='spectra.signed_heavy':
            pw=page['width']*(target['geometry'][2]-target['geometry'][0])
            x=target['margins'][0]+2.*font/pw
            # Compensate for the native pixel rounding of spectrum legend rows.
            y += .035*font/ph
        if (page['role'].startswith('balancing.') and
                page['role']!='balancing.baryon_meson.activity' and len(row)>1):
            x=target['margins'][0]+.32*(1.-target['margins'][0])
        if page['role']=='multiplicity.composite':
            target['legend']=[.76,.705,.95,.825]
            y=.825-(.825-.705)/6.-.39*keyfont/ph
            font=18;step=1.30*font/ph;x=.45
        target['annotations']=[{'x':x,'y':y-i*step,'size':float(font),'text':line}
                               for i,line in enumerate(lines)]
        for panel in panels:
            if panel['id'].startswith('correlation.teaching.') and panel['id'].endswith('.identified'):
                ph=page['height']*(panel['geometry'][3]-panel['geometry'][1])
                pw=page['width']*(panel['geometry'][2]-panel['geometry'][0])
                keyfont=font+2
                top=1.-panel['margins'][3]-1.25*keyfont/ph
                right=1.-panel['margins'][1]-1.5*keyfont/pw
                panel['legend']=[right-4.6*keyfont/pw,
                    top-3.3*keyfont/ph,right,top]
            if page['role']=='balancing.baryon_meson.activity' and panel in row and panel is not target:
                ph=page['height']*(panel['geometry'][3]-panel['geometry'][1])
                pw=page['width']*(panel['geometry'][2]-panel['geometry'][0])
                top=1.-panel['margins'][3]-.65*(font+2)/ph
                panel['legend']=[.035,top-4.95*(font+2)/ph,
                                  .035+(font+2)*10.44/pw,top]
        if page['role']=='multiplicity.composite':
            for panel in page['panels']:
                if panel.get('reuse'):
                    panel['annotations'].append({'x':.24,'y':.85,'size':15.,'text':'Monash percentile intervals'})
        if page['role']=='spectra.signed_heavy':
            page['title']=page['title'].removeprefix('G9 ').replace(' (1)','')
            for panel in panels:
                panel['x_title']=panel['x_title'].replace(' (1)','')
                panel['note']=''
            if page.get('scientific_header'):
                flags=[q for p in panels for z in p['series'] for q in z['points']]
                notes=[]
                if any(q['state']=='DRAW' and q['error'] is None for q in flags): notes.append('? = uncertainty unavailable')
                if any(q['state'] not in ('DRAW','LOG_NONPOSITIVE') for q in flags): notes.append('Gaps: undefined or unavailable bins')
                target['annotations'].extend({'x':.56,'y':.74-i*.045,'size':float(font-2),'text':text}
                                             for i,text in enumerate(notes))
        if page['role'].startswith('correlations.'):
            if not any(p['id'].startswith('correlation.teaching.') for p in panels):
                for panel in panels:
                    if panel['id'].startswith('correlation.compare.') and panel['y_title']:
                        panel['y_title']='R_{tune/Monash}'
            if any(p['id'].startswith('correlation.teaching.') for p in panels):
                for panel in panels:
                    if panel['id'].endswith('.subtraction'):
                        for z in panel['series']: z['legend_label']=''
        # Column identifiers remain independent of particle labels and tune keys.
        for index,panel in enumerate(sorted(row,key=lambda p:p['geometry'][0])):
            if panel['title'] and page['role']!='spectra.signed_heavy':
                panel['title']='('+chr(97+index)+') '+panel['title']


def apply_cold_page_style(pages, context):
    """The owner layout applies equally to preview and full science packets."""
    for page in pages:
        if page['role']=='multiplicity.composite':
            page['title']=context.target_analysis_caption
        elif page['role'] != 'spectra.signed_heavy':
            page['title']=''
            science=(getattr(context, 'pair_selection_caption', '')
                     if page['role'].startswith(('balancing.', 'correlations.'))
                     else '')
            teaching=any(panel['id'].startswith('correlation.teaching.') and
                         panel['uncertainty_display']=='CENTERS_ONLY'
                         for panel in page.get('panels', []))
            page['information']=(
                (science+'; ' if science else '')+
                CORRELATION_CENTER_ONLY_DISCLOSURE) if teaching else science
        page['scientific_header']=(
            'TEST_ONLY / SYNTHETIC / PARTIAL_SAMPLE'
            if context.numerics_schema == 'hadronization_projection_result_v4'
            and context.synthetic and context.campaign_state == 'PARTIAL_SAMPLE'
            else 'TEST_ONLY / SYNTHETIC' if context.synthetic else
            'TEST_ONLY PARTIAL_SAMPLE' if context.campaign_state=='PARTIAL_SAMPLE'
            else '')


def p1_uncertainty_display(synthetic):
    # Display the persisted one-standard-error envelope without recomputing
    # the estimator or drawing thousands of overlapping vertical bars.
    return 'DENSE_BAND'


CORRELATION_CENTER_ONLY_DISCLOSURE = (
    'Statistical errors omitted for display; K10 errors and covariance '
    'saved in ROOT')


def g9_science_caption(science, reference, numerics_schema):
    """Translate S's authenticated G9 selection and normalization into text."""
    current = numerics_schema in NATIVE_NUMERICS
    legacy = numerics_schema == 'hadronization_projection_result_v3_g9_science'
    if not (current or legacy):
        raise ValueError('S G9 numerical schema differs')
    model = ('G9_direct_primary_selected_no_pt_floor_eta4' if current else
             'G9_direct_primary_selected_strict_pt0p15_eta4')
    denominator = ('weighted_all_origin_selected_final_same_signed_species_and_tune'
                   if current else
                   'weighted_selected_final_same_signed_species_and_tune')
    pt_flow = ('negative_underflow_rejected_overflow_in_denominator_and_output'
               if current else
               'underflow_and_overflow_in_denominator_and_output')
    if (science['model_id'] != model or
            science['status_low'] != 81 or science['status_high'] != 89 or
            science['source_family'] != 'kinematics' or
            science['final'] is not True or science['selected'] is not True or
            science['denominator'] != denominator or
            science['normalization'] !=
            'per_bin_probability_no_bin_width_division' or
            science['units'] != 'probability_per_bin' or
            science['ratio'] !=
            'same_bin_probability_over_reference_tune_probability' or
            science['pt_flow'] != pt_flow or
            science['eta_flow'] !=
            'no_materialized_flow_inclusive_upper_endpoint' or
            science['phi_flow'] !=
            'no_materialized_flow_inclusive_upper_endpoint' or
            science['axis_ids'] != ['pt', 'eta', 'phi']):
        raise ValueError('S G9 selection/normalization contract differs')
    pt, eta = science['pt'], science['eta']
    if ((current and (science.get('origin_scope') != 'ALL_ORIGINS' or
                      any(pt[key] is not None for key in
                          ('low', 'high', 'low_operator', 'high_operator')))) or
            (legacy and (pt['low_operator'] != 'GT' or
                         pt['high'] is not None)) or
            eta['low_operator'] != 'GE' or
            eta['high_operator'] != 'LE' or
            float.fromhex(eta['low']) != -float.fromhex(eta['high']) or
            (current and pt['domain'] != 'PHYSICAL') or
            pt['units'] != 'GeV'):
        raise ValueError('S G9 cut predicates differ')
    if current:
        cut = ('G9 direct final {}-{}, all origins, no #it{{p}}_{{T}} floor, '
               '|#eta| #leq {}; #it{{P}}_{{bin}}=#it{{W}}_{{bin}}/#it{{W}}_{{sel}} per species/tune (no bin-width divide)'
               .format(science['status_low'], science['status_high'],
                       format(float.fromhex(eta['high']), '.15g')))
    else:
        cut = ('G9 selected final (status {}-{}), #it{{p}}_{{T}} > {} GeV, '
               '|#eta| #leq {}; #it{{P}}_{{bin}} = #it{{W}}_{{bin}}/#it{{W}}_{{sel}} per species/tune (no bin-width divide)'
               .format(science['status_low'], science['status_high'],
                       format(float.fromhex(pt['low']), '.15g'),
                       format(float.fromhex(eta['high']), '.15g')))
    return cut, '#it{P}_{bin} / #it{P}_{bin,'+tune_display_name(reference)+'}', 'Probability / bin'


def species_latex_label(pdg, value):
    """Return ROOT TLatex typography for an authenticated species label."""
    signed_identity = {
        '411':'D^{+}', '-411':'D^{-}',
        '421':'D^{0}', '-421':'#bar{D}^{0}',
        '431':'D_{s}^{+}', '-431':'D_{s}^{-}',
        '4122':'#Lambda_{c}^{+}',
        '-4122':'#bar{#Lambda}_{c}^{-}',
        '521':'B^{+}', '-521':'B^{-}',
        '511':'B^{0}', '-511':'#bar{B}^{0}',
        '531':'B_{s}^{0}', '-531':'#bar{B}_{s}^{0}',
        '541':'B_{c}^{+}', '-541':'B_{c}^{-}',
        '5122':'#Lambda_{b}^{0}',
        '-5122':'#bar{#Lambda}_{b}^{0}',
        '4112':'#Sigma_{c}^{0}', '-4112':'#bar{#Sigma}_{c}^{0}',
        '4212':'#Sigma_{c}^{+}', '-4212':'#bar{#Sigma}_{c}^{-}',
        '4222':'#Sigma_{c}^{++}', '-4222':'#bar{#Sigma}_{c}^{--}',
        '5112':'#Sigma_{b}^{-}', '-5112':'#bar{#Sigma}_{b}^{+}',
        '5212':'#Sigma_{b}^{0}', '-5212':'#bar{#Sigma}_{b}^{0}',
        '5222':'#Sigma_{b}^{+}', '-5222':'#bar{#Sigma}_{b}^{-}',
        '4132':'#Xi_{c}^{0}', '-4132':'#bar{#Xi}_{c}^{0}',
        '4232':'#Xi_{c}^{+}', '-4232':'#bar{#Xi}_{c}^{-}',
        '5132':'#Xi_{b}^{-}', '-5132':'#bar{#Xi}_{b}^{+}',
        '5232':'#Xi_{b}^{0}', '-5232':'#bar{#Xi}_{b}^{0}',
        '4312':"#Xi_{c}^{'0}", '-4312':"#bar{#Xi}_{c}^{'0}",
        '4322':"#Xi_{c}^{'+}", '-4322':"#bar{#Xi}_{c}^{'-}",
        '5312':"#Xi_{b}^{'-}", '-5312':"#bar{#Xi}_{b}^{'+}",
        '5322':"#Xi_{b}^{'0}", '-5322':"#bar{#Xi}_{b}^{'0}",
        '4332':'#Omega_{c}^{0}', '-4332':'#bar{#Omega}_{c}^{0}',
        '5332':'#Omega_{b}^{-}', '-5332':'#bar{#Omega}_{b}^{+}',
    }
    if str(pdg) in signed_identity:
        return signed_identity[str(pdg)]
    compact = {
        'Dplus': 'D^{+}', 'Dminus': 'D^{-}',
        'Dzero': 'D^{0}', 'Dzerobar': '#bar{D}^{0}',
        'Dsplus': 'D_{s}^{+}', 'Dsminus': 'D_{s}^{-}',
        'Lambdacplus': '#Lambda_{c}^{+}',
        'Lambdacplusbar': '#bar{#Lambda}_{c}^{-}',
        'Bminus': 'B^{-}', 'Bplus': 'B^{+}',
        'Bzero': 'B^{0}', 'Bzerobar': '#bar{B}^{0}',
        'Bszero': 'B_{s}^{0}', 'Bszerobar': '#bar{B}_{s}^{0}',
        'Bcminus': 'B_{c}^{-}', 'Bcplus': 'B_{c}^{+}',
        'Lambdabzero': '#Lambda_{b}^{0}',
        'Lambdabzerobar': '#bar{#Lambda}_{b}^{0}',
    }
    if value in compact:
        return compact[value]
    # Format the authenticated generator name; do not identify states by a label.
    # A neutral charge is the final zero, distinct from spin subscripts such as _0.
    match = re.fullmatch(r"(D|B|Lambda|Sigma|Xi|Omega)([\*']?)(?:_([0-9a-z]+?))?(\([0-9]+\))?(bar)?(\+\+|--|\+|-|0)", value)
    if match:
        base, excitation, subscript, mass, anti, charge = match.groups()
        symbol = base if base in ('D','B') else '#'+base
        if anti: symbol = '#bar{'+symbol+'}'
        if subscript: symbol += '_{'+subscript+'}'
        symbol += '^{'+excitation+charge+'}'
        if mass: symbol += mass
        return symbol
    quarkonium = re.fullmatch(
        r'(eta|chi|h)_([012]?[bc])(\([0-9]+S?\))?', value)
    if quarkonium:
        base, subscript, state = quarkonium.groups()
        return {'eta': '#eta', 'chi': '#chi', 'h': 'h'}[base] + '_{' + subscript + '}' + (state or '')
    return {'J/psi': 'J/#psi'}.get(value, value.replace('Upsilon', '#Upsilon', 1)
                                  if value.startswith('Upsilon') else
                                  '#'+value if value.startswith('psi(') else value)
