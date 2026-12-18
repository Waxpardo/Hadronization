"""Export publication tables and figures from a verified EPJC balance JSON."""
import hashlib
import json
import math
import re
from .selection import CLASSES
from .published import SCIENTIFIC_REQUEST, PUBLISHED_MERGE
from pathlib import Path

from pipeline.epjc.analysis import TRIGGERS, _count_series
from pipeline.epjc.estimator import Series, T9_ONE_SIDED_95, T9_TWO_SIDED_95, ratio, result
from pipeline.epjc.supplement import CATALOG_PIN

CATALOG = Path(__file__).resolve().parents[2] / 'config/heavy-catalog.json'
SCIENCE = {
    'science_content_sha256': '6d60b120ee9d650ce1e4bf0ddfab973a81e460eef122ba215a5533226167b007',
    'request_sha256': 'a04a3c74f99deecb6ba704ff5e748c88af0e3fb42d3902b04daf171ccc4dc3e5',
    'mixed_sha256': '6ab8fa981509fb304ffc4e8a657db976dc9d549db38da787307a6c7e2d9c2080',
    'catalog_sha256': CATALOG_PIN,
    'display_recipe_sha256': '5cab11e2b74038b5c166edae63221389a2d971ecadf74064f254d1a9f0c90bb8',
}
ALIASES = dict(zip(('MONASH', 'JUNCTIONS', 'CLOSEPACKING'), ('Monash', 'SJ', 'CP')))
TRIGGER_NAMES = dict(zip(TRIGGERS, ('D0', 'Lambda_c+', 'B+', 'Lambda_b0')))
COMPARISON_CLASSES = (0, 1, 6, 10, 2, 3, 4, 5, 7, 8, 9, 11)
BONFERRONI_T9 = 5.045639667266529
PAPER_PLOTS = (
    'integrated', 'deficit-evolution', 'coverage-evolution', 'baryon-evolution',
    'closure-meson-evolution', 'partner-fractions', 'trigger-ratio', 'trigger-activity',
    'channels-charm-mesons', 'channels-charm-baryons',
    'channels-beauty-mesons', 'channels-beauty-baryons',
)


def validate_source(data):
    if (data['schema'], data['mode']) != ('hadronization_epjc_balance_v1', 'full_flavour'):
        raise ValueError('expected a full-flavour EPJC balance')
    expected_source = SCIENCE.copy()
    source = data['source']
    if 'scientific_request_sha256' in source:
        # Execution and presentation bindings can change on a verified replay.
        del expected_source['request_sha256']
        expected_source.update(scientific_request_sha256=SCIENTIFIC_REQUEST,
                               merged_index_sha256=PUBLISHED_MERGE)
        for key in ('request_sha256','root_sha256','numerical_package_manifest_sha256'):
            if not re.fullmatch('[0-9a-f]{64}', source.get(key,'')):
                raise ValueError('Missing fresh provenance for '+key)
    for key, expected in expected_source.items():
        if data['source'].get(key) != expected:
            raise ValueError(f'EPJC provenance differs for {key}')


def values(name, estimate):
    center = estimate['center']
    if (estimate['uncertainty_status'] == 'AVAILABLE_ZERO_DISPERSION'
            and estimate['standard_error'] != 0):
        raise ValueError(f'Nonzero error labelled zero dispersion for {name}')
    available = estimate['uncertainty_status'].startswith('AVAILABLE')
    status = 'undefined' if center is None else 'valid' if available else 'unstable'
    return {name: center, name + '_se': estimate['standard_error'] if status == 'valid' else None,
            name + '_status': status}


def labels(tune, cls):
    return dict(tune=ALIASES[tune], percentile=CLASSES[cls], class_id=cls)


def count_yield(species, denominator_blocks, template):
    net = [sum(s['blocks_os_ss_trigger'][i][0] - s['blocks_os_ss_trigger'][i][1]
               for s in species) for i in range(len(denominator_blocks))]
    numerator = _count_series(net, template)
    denominator = _count_series(denominator_blocks, template)
    return result(ratio(numerator, denominator, denominator))


def epsilon_bounds(estimate):
    e, se = estimate['epsilon'], estimate['epsilon_se']
    if e is None or se is None:
        return dict.fromkeys(('epsilon_low95', 'epsilon_high95', 'epsilon_one_sided_low95',
                              'epsilon_simultaneous_lower95', 'epsilon_positive_one_sided_95',
                              'epsilon_positive_two_sided_95'))
    return dict(epsilon_low95=e-T9_TWO_SIDED_95*se, epsilon_high95=e+T9_TWO_SIDED_95*se,
                epsilon_one_sided_low95=e-T9_ONE_SIDED_95*se,
                epsilon_simultaneous_lower95=e-BONFERRONI_T9*se,
                epsilon_positive_one_sided_95=e>T9_ONE_SIDED_95*se,
                epsilon_positive_two_sided_95=e>T9_TWO_SIDED_95*se)


def table_rows(data):
    validate_source(data)
    catalog = CATALOG.read_bytes()
    if hashlib.sha256(catalog).hexdigest() != CATALOG_PIN:
        raise ValueError('heavy catalog digest differs')
    states = {s['pdg']: s for s in json.loads(catalog)['states']}
    mixed = {p for p, s in states.items() if s['nb'] != s['nbbar'] and s['nc'] != s['ncbar']}
    groups = {(g['class_id'], g['trigger_pdg'], g['tune']): g for g in data['observables']}
    shown = {key: set(g['displayed_associate_pdgs']) for key, g in groups.items()}
    closure, partners, corrections, ratios = [], [], [], []
    for cls in range(12):
        for trigger in TRIGGERS:
            for tune in ALIASES:
                key = cls, trigger, tune
                group = groups[key]
                species = group['species']
                display = shown[key]
                label = dict(**labels(tune, cls), trigger=TRIGGER_NAMES[trigger], trigger_pdg=trigger)
                row = dict(**label, species=len(species), displayed_species=len(display))
                for column, field in (('S', 'total'), ('epsilon', 'epsilon'), ('shown', 'displayed_sum'),
                                      ('coverage', 'displayed_fraction'), ('baryon', 'baryon_fraction'),
                                      ('meson', 'meson_fraction')):
                    row.update(values(column, group[field]))
                total = group['total']
                template = Series(total['center'], tuple(total['delete_one']), total['center_status'],
                                  total['uncertainty_status'], tuple(total['reasons']))
                den = [b[2] for b in species[0]['blocks_os_ss_trigger']]
                mixed_species = [s for s in species if s['associate_pdg'] in mixed]
                legacy = group['total'] if trigger in (521, 5122) else count_yield(
                    [s for s in species if s['associate_pdg'] not in mixed], den, template)
                row.update(values('mixed', count_yield(mixed_species, den, template)))
                row.update(values('published_sector_sum', legacy))
                row.update(epsilon_bounds(row))
                closure.append(row)
                for s in sorted(species, key=lambda s: (s['associate_pdg'] not in display,
                                                         abs(s['associate_pdg']))):
                    p = s['associate_pdg']
                    support = ('no_pairs' if s['support_status'] == 'ZERO_SUPPORT' else
                               'balance_zero' if s['yield']['center'] == 0 else 'present')
                    partners.append(dict(**label, os_pdg=p, ss_pdg=-p, os_name=s['name'],
                                         type=s['kind'], displayed=p in display, has_c_and_b=p in mixed,
                                         support=support, **values('Y', s['yield']),
                                         **values('b', s['fraction'])))
    class_order = {cls: i for i, cls in enumerate(COMPARISON_CLASSES)}

    def comparison_key(record):
        cls, tune = record['class_id'], record['tune']
        trigger = 421 if record['sector'] == 'charm' else 521
        p = record['meson_associate_pdg']
        return class_order[cls], trigger, list(ALIASES).index(tune), p not in shown[cls, trigger, tune], abs(p)

    seen = {}
    for record in sorted(data['comparisons'], key=comparison_key):
        cls, tune, sector = (record[field] for field in ('class_id', 'tune', 'sector'))
        m, b = (421, 4122) if sector == 'charm' else (521, 5122)
        p, a = record['meson_associate_pdg'], record['baryon_associate_pdg']
        label = dict(**labels(tune, cls), sector=sector, lambda_pdg=b, meson_pdg=m)
        key = cls, tune, sector
        factor = record['C']
        if key not in seen:
            corrections.append(dict(**label, **values('C', factor)))
            seen[key] = factor
        elif seen[key] != factor:
            raise ValueError(f'inconsistent correction for {key}')
        direct, reconstructed = record['K_corrected'], record['K_raw_over_C']
        for x, y in zip((direct['center'], *direct['delete_one']),
                        (reconstructed['center'], *reconstructed['delete_one'])):
            if x != y and (x is None or y is None or not math.isclose(x, y, rel_tol=1e-12)):
                raise ValueError(f'inconsistent trigger ratio for {key}, PDG {p}')
        ratios.append(dict(**label, os_lambda_pdg=a, os_meson_pdg=p,
                           os_lambda_name=states[a]['name'], os_meson_name=states[p]['name'],
                           displayed=p in shown[cls, m, tune],
                           **values('K_raw', record['K_raw']), **values('C', factor),
                           **values('K_corrected', direct), **values('K_raw_over_C', reconstructed),
                           identity='undefined' if direct['center'] is None else 'equal_within_roundoff'))
    if (len(closure), len(partners), len(corrections), len(ratios)) != (144, 8640, 72, 4320):
        raise ValueError('EPJC table domain differs')
    return dict(closure=closure, partners=partners, corrections=corrections, ratios=ratios,
                activity_ratios=activity_ratios(groups))


def activity_ratios(groups):
    """Lower panels use the same independent-tune deletions as projection ratios."""
    from .projection_compare import _comparison, _series
    rows = []
    for cls in range(1, 12):
        for trigger in TRIGGERS:
            ref = groups[cls, trigger, 'MONASH']
            for tune in ('JUNCTIONS', 'CLOSEPACKING'):
                obs = groups[cls, trigger, tune]
                row = dict(**labels(tune, cls), reference='Monash', trigger_pdg=trigger)
                for key, field in [('epsilon', 'epsilon'), ('coverage', 'displayed_fraction'),
                                   ('baryon', 'baryon_fraction')]:
                    a, b = _series(obs[field]), _series(ref[field])
                    v, se, status, _ = _comparison(a, b, ratio)
                    if not status.startswith('AVAILABLE'):
                        raise ValueError(f'Unresolved activity contrast {row} {key}')
                    row[key], row[key+'_se'] = v, se
                rows.append(row)
    return rows


# Keep the publication exports independent of ROOT, with the tune identities,
# physical width and categorical offsets of config/plot.json.
PUBLICATION_STYLE = {
    'font.size': 8.8, 'font.family': 'sans-serif',
    'font.sans-serif': ['Helvetica', 'Liberation Sans', 'Arial', 'DejaVu Sans'],
    'mathtext.fontset': 'custom', 'mathtext.rm': 'sans', 'mathtext.it': 'sans:italic',
    'mathtext.bf': 'sans:bold',
    'text.usetex': False, 'pdf.fonttype': 42, 'axes.linewidth': .65, 'axes.grid': False,
    'axes.spines.top': True, 'axes.spines.right': True, 'savefig.bbox': None,
}
TUNE_STYLES = {
    'Monash': ('#000000', 'o', -.08),
    'SJ': ('#0072B2', 's', 0.),
    'CP': ('#D55E00', '^', .08),
}
TRIGGER_LABELS = (r'$\mathrm{D}^0$', r'$\Lambda_{\mathrm{c}}^+$',
                  r'$\mathrm{B}^+$', r'$\Lambda_{\mathrm{b}}^0$')


def publication_panels(titles, xlabel, *, height, bottom, sharey=True, stack=(1,),
                       row_space=0, bottom_letters=(), sparse=False):
    """Two columns with a shared sample caption, tune key and category title."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.ticker import AutoMinorLocator

    fig, grid = plt.subplots(len(stack), 2, figsize=(18 / 2.54, height), squeeze=False,
                             sharey='row' if sharey else False,
                             gridspec_kw={'height_ratios': stack})
    left, right = .112, .983
    fig.subplots_adjust(left=left, right=right, bottom=bottom, top=1 - .74 / height,
                        wspace=0 if sharey else .35, hspace=row_space)
    axes = grid[0]
    for ax, title in zip(axes, titles):
        ax.set_title(title, loc='left', size=9, pad=8)
    for i, ax in enumerate(grid.flat):
        letter = chr(97+i) + ')'
        ax.tick_params(labelbottom=i >= grid.size-2)
        ax.tick_params(which='both', top=True, right=True, direction='in', width=.65)
        ax.tick_params(which='major', length=4.5, pad=3)
        ax.tick_params(which='minor', length=2.5)
        ax.tick_params(axis='x', length=2.5)
        ax.yaxis.set_minor_locator(AutoMinorLocator(5))
        if i in bottom_letters:
            ax.annotate(letter, (0, 0), xycoords='axes fraction', xytext=(5, 5),
                        textcoords='offset points', va='bottom')
        else:
            ax.annotate(letter, (0, 1), xycoords='axes fraction', xytext=(5, -5),
                        textcoords='offset points', va='top')
    caption = (r'PYTHIA-8.317, pp at $\sqrt{s}=13.6$ TeV' '\n'
               r'Hard $\mathrm{c\bar{c}}$, $\mathrm{b\bar{b}}$; '
               r'$\hat{p}_{\mathrm{T}}\geq 2$ GeV/$c$; $|\eta|\leq 4$')
    if xlabel == ACTIVITY:
        caption += '\n' + r'$N_{\mathrm{ch}}$: $p_{\mathrm{T}}>0.15$ GeV/$c$; $|\eta|\leq 4$'
    fig.text(left, 1 - .09 / height, caption, va='top', fontsize=8, linespacing=1.25)
    handles = [Line2D([], [], color=color, marker=marker, markersize=3.2,
                      markeredgewidth=0, linewidth=.6, label=tune)
               for tune, (color, marker, _) in TUNE_STYLES.items()]
    fig.legend(handles=handles, loc='upper right', bbox_to_anchor=(right, 1 - .06 / height),
               ncol=3, handlelength=1, handletextpad=.35, columnspacing=1.15, frameon=False)
    if sparse:
        fig.text(.977, 1 - .28 / height, 'Open markers indicate unresolved precision',
                 ha='right', va='top', fontsize=8)
    if xlabel:
        fig.text((left+right)/2, .11 / height, xlabel, ha='center', va='bottom')
    return fig, axes if len(stack) == 1 else grid


def plot_categories(ax, tune, rows, field, *, scale=1):
    """Draw full bin widths at the central values and one SE at each marker."""
    color, marker, offset = TUNE_STYLES[tune]
    width = ax.get_window_extent().width * 72 / ax.figure.dpi / len(rows)
    # Keep nearly coincident markers distinguishable even in the 11-class view.
    offset *= max(1., 4.4 / (.08 * width))
    for i, row in enumerate(rows):
        if row[field] is None:
            continue
        center = scale * row[field]
        se = row[field + '_se']
        if se is None or se == 0:
            # Sparse Bc channels have finite estimates with no useful precision.
            ax.plot(i + offset, center, marker=marker, ms=3.5, markerfacecolor='none',
                    markeredgecolor=color, markeredgewidth=.8, linestyle='none', zorder=3)
            continue
        ax.hlines(center, i - .5, i + .5, color=color, linewidth=.6)
        ax.errorbar(i + offset, center, yerr=scale * se,
                    color=color, marker=marker, ms=2.8, markeredgewidth=0,
                    linestyle='none', elinewidth=.85, capsize=1.8, capthick=.7, zorder=3)
    ax.set_xlim(-.5, len(rows) - .5)


def save_plot(fig, output, name):
    import matplotlib.pyplot as plt

    try:
        fig.savefig(output / f'{name}.pdf', metadata={'CreationDate': None, 'ModDate': None})
    finally:
        plt.close(fig)


CHARM = {421: r'\bar{\mathrm{D}}^0', 411: r'\mathrm{D}^-', 431: r'\mathrm{D}_{\mathrm{s}}^-',
         4122: r'\bar{\Lambda}_{\mathrm{c}}^-', 4112: r'\bar{\Sigma}_{\mathrm{c}}^0',
         4212: r'\bar{\Sigma}_{\mathrm{c}}^-', 4222: r'\bar{\Sigma}_{\mathrm{c}}^{--}'}
BEAUTY = {521: r'\mathrm{B}^-', 511: r'\bar{\mathrm{B}}^0',
          531: r'\bar{\mathrm{B}}_{\mathrm{s}}^0', 541: r'\mathrm{B}_{\mathrm{c}}^-',
          5122: r'\Lambda_{\mathrm{b}}^0', 5112: r'\Sigma_{\mathrm{b}}^-',
          5212: r'\Sigma_{\mathrm{b}}^0', 5222: r'\Sigma_{\mathrm{b}}^+'}
BEAUTY_BARYON_PARTNERS = {
    521: r'\mathrm{B}^+', 511: r'\mathrm{B}^0', 531: r'\mathrm{B}_{\mathrm{s}}^0',
    541: r'\mathrm{B}_{\mathrm{c}}^+', 5122: r'\bar{\Lambda}_{\mathrm{b}}^0',
    5112: r'\bar{\Sigma}_{\mathrm{b}}^+', 5212: r'\bar{\Sigma}_{\mathrm{b}}^0',
    5222: r'\bar{\Sigma}_{\mathrm{b}}^-',
}

# Common scales within each comparison. Activity increases to the right.
CLASSES_ASC = tuple(range(11, 0, -1))
ACTIVITY = 'Multiplicity Percentile Interval (%)'
ACTIVITY_PANELS = (
    ('epsilon', 'deficit-evolution', r'$\epsilon_t^{(m)}$ (%)', (8, 30, 4), (.84, 1.34, .15)),
    ('coverage', 'coverage-evolution',
     r'$\sum_{a\in\mathrm{displayed}}Y_{t,a}^{(m)} / \sum_a Y_{t,a}^{(m)}$ (%)',
     (25, 80, 10), (.84, 1.78, .25)),
    ('baryon', 'baryon-evolution', r'$\sum_{a\in\mathrm{baryons}} b_{t,a}^{(m)}$ (%)',
     (0, 48, 10), (.3, 11.8, 3)),
)


def panel(ax, limits, *, unity=False, labels=None):
    from matplotlib.ticker import FixedLocator, MultipleLocator
    lo, hi, step = limits
    # Check the actual data limits, including the vertical jackknife bars.
    low, high = ax.dataLim.intervaly
    if low < lo or high > hi:
        raise ValueError(f'Paper scale clips data or uncertainty: {low}, {high}')
    ax.set_ylim(lo, hi)
    # Shared panel borders need a little space between adjacent y labels.
    pad = (hi-lo)*6.5 / (ax.get_window_extent().height * 72 / ax.figure.dpi)
    ticks = MultipleLocator(step).tick_values(lo, hi)
    ax.yaxis.set_major_locator(FixedLocator([v for v in ticks if lo+pad < v < hi-pad]))
    if unity:
        ax.axhline(1., color='#777777', lw=.7, ls=(0, (1, 4)), zorder=0)
    if labels is None:
        ax.set_xticks(range(11))
        ax.set_xticklabels([CLASSES[i] for i in CLASSES_ASC], rotation=90, fontsize=8.5)
    else:
        ax.set_xticks(range(len(labels)))
        ax.set_xticklabels(labels, fontsize=9)
        ax.tick_params(axis='x', pad=6)


def species_labels(species):
    return tuple(f'${label}$' for label in species.values())


def activity_plots(tables, output):
    def keyed(name):
        return {(r['class_id'], r['trigger_pdg'], r['tune']): r for r in tables[name]}

    absolute, relative = keyed('closure'), keyed('activity_ratios')
    d, lc, b, lb = TRIGGER_LABELS
    trigger_pairs = (((421, d), (521, b)), ((4122, lc), (5122, lb)))
    for field, name, label, scale, comparison in ACTIVITY_PANELS:
        fig, grid = publication_panels(tuple(title+' trigger' for _, title in trigger_pairs[0]), ACTIVITY,
                                       height=6.9, bottom=.125, stack=(3, 1.4, 3, 1.4))
        for i, pair in enumerate(trigger_pairs):
            for j, (trigger, title) in enumerate(pair):
                upper, lower = grid[2*i, j], grid[2*i+1, j]
                if i:
                    upper.annotate(title+' trigger', (0, 1), xycoords='axes fraction',
                                   xytext=(23, -6), textcoords='offset points', va='top')
                for tune in TUNE_STYLES:
                    rows = [absolute[c, trigger, tune] for c in CLASSES_ASC]
                    plot_categories(upper, tune, rows, field, scale=100)
                    if tune != 'Monash':
                        rows = [relative[c, trigger, tune] for c in CLASSES_ASC]
                        plot_categories(lower, tune, rows, field)
                panel(upper, scale)
                panel(lower, comparison, unity=True)
                if not j:
                    upper.set_ylabel(label)
                    lower.set_ylabel('TUNE/Monash')
        fig.align_ylabels(grid[:, 0])
        save_plot(fig, output, name)

    fields = (
        ('S', r'$\sum_a Y_{t,a}^{(m)}=1-\epsilon_t^{(m)}$ (%)', (75, 94, 4)),
        ('meson', r'$\sum_{a\in\mathrm{mesons}} b_{t,a}^{(m)}$ (%)', (52, 100, 10)),
    )
    fig, grid = publication_panels((d+' trigger', b+' trigger'), ACTIVITY,
                                   height=7.15, bottom=.12, stack=(1, 1, 1, 1), row_space=.17,
                                   bottom_letters=(2, 3, 6, 7))
    for i, pair in enumerate(trigger_pairs):
        for j, (trigger, title) in enumerate(pair):
            if i:
                grid[2*i, j].set_title(title+' trigger', loc='left', size=9, pad=2)
            for k, (field, label, bounds) in enumerate(fields):
                ax = grid[2*i+k, j]
                for tune in TUNE_STYLES:
                    plot_categories(ax, tune, [absolute[c, trigger, tune] for c in CLASSES_ASC],
                                    field, scale=100)
                panel(ax, bounds)
                if not j:
                    ax.set_ylabel(label, fontsize=8.5)
    fig.align_ylabels(grid[:, 0])
    save_plot(fig, output, 'closure-meson-evolution')


def trigger_plots(tables, output):
    rows = {(abs(r['os_meson_pdg']), r['class_id'], r['tune']): r
            for r in tables['ratios'] if r['displayed']}
    if (len(rows) != sum(r['displayed'] for r in tables['ratios']) or
            len(rows) != 12*len(TUNE_STYLES)*(len(CHARM)+len(BEAUTY))):
        raise ValueError('Incomplete or duplicate displayed channel domain')
    d, lc, b, lb = TRIGGER_LABELS
    titles = (lc+' trigger / '+d+' trigger', lb+' trigger / '+b+' trigger')
    fields = (('K_raw', r'$K_a^{\mathrm{raw}}$'),
              ('K_corrected', r'$K_a^{\mathrm{corr}}=K_a^{\mathrm{raw}}/C$'))
    fig, grid = publication_panels(titles, 'Associate Species (meson trigger)',
                                   height=5.85, bottom=.13, stack=(1.18, 1))
    for i, (field, label) in enumerate(fields):
        for ax, labels in zip(grid[i], (CHARM, BEAUTY)):
            for tune in TUNE_STYLES:
                plot_categories(ax, tune, [rows[p, 0, tune] for p in labels], field)
            panel(ax, (.4, 1.65, .25), unity=True, labels=species_labels(labels))
        grid[i, 0].set_ylabel(label)
    save_plot(fig, output, 'trigger-ratio')

    fig, grid = publication_panels(titles, ACTIVITY, height=4.85, bottom=.18, stack=(2, 1))
    corrections = {(r['sector'], r['class_id'], r['tune']): r for r in tables['corrections']}
    for j, (pdg, sector) in enumerate(((4122, 'charm'), (5122, 'beauty'))):
        for tune in TUNE_STYLES:
            plot_categories(grid[0, j], tune, [rows[pdg, c, tune] for c in CLASSES_ASC],
                            'K_corrected')
            plot_categories(grid[1, j], tune, [corrections[sector, c, tune] for c in CLASSES_ASC],
                            'C')
        panel(grid[0, j], (.8, 1.7, .2), unity=True)
        panel(grid[1, j], (.966, 1.025, .01), unity=True)
    grid[0, 0].set_ylabel(r'$K_{\Lambda}^{(m),\mathrm{corr}}=K_{\Lambda}^{(m),\mathrm{raw}}/C^{(m)}$')
    grid[1, 0].set_ylabel(r'$C^{(m)}$')
    fig.align_ylabels(grid[:, 0])
    save_plot(fig, output, 'trigger-activity')

    activity_labels = (r'$K_a^{(m),\mathrm{raw}}$',
                       r'$K_a^{(m),\mathrm{corr}}=K_a^{(m),\mathrm{raw}}/C^{(m)}$')
    for sector, labels in [('charm', CHARM), ('beauty', BEAUTY)]:
        for kind, baryons in [('mesons', False), ('baryons', True)]:
            subset = [p for p in labels if (p >= 1000) == baryons]
            titles = tuple(label+' ('+sector+')' for label in activity_labels)
            fig, grid = publication_panels(titles, ACTIVITY, height=1.6*len(subset)+1.65,
                                           bottom=.11 if len(subset)==4 else .135,
                                           stack=(1.35,)+(1,)*(len(subset)-1), sparse=541 in subset)
            for i, pdg in enumerate(subset):
                # The same range on the raw and normalised sides of each row.
                if pdg == 541:
                    limits = (-.6, 4.6, 1)
                elif baryons:
                    limits = (.1, 2.8, .5) if sector=='beauty' else (.34, 2.36, .5)
                else:
                    limits = (.73, 1.49, .2) if pdg==531 else (.755, 1.245, .1)
                for ax, (field, _) in zip(grid[i], fields):
                    for tune in TUNE_STYLES:
                        plot_categories(ax, tune, [rows[pdg, c, tune] for c in CLASSES_ASC], field)
                    panel(ax, limits, unity=True)
                grid[i, 0].set_ylabel('$'+labels[pdg]+'$', rotation=0, labelpad=10,
                                      fontsize=10, va='center')
            fig.align_ylabels(grid[:, 0])
            save_plot(fig, output, 'channels-'+sector+'-'+kind)


def integrated_plot(tables, output):
    closure = {(r['trigger_pdg'], r['tune']): r for r in tables['closure'] if r['class_id'] == 0}
    corrections = {(r['sector'], r['tune']): r for r in tables['corrections'] if r['class_id'] == 0}
    fig, grid = publication_panels(('', ''), None, height=6.5, bottom=.07,
                                   sharey=False, stack=(1, 1, 1), row_space=.33, bottom_letters=(5,))
    fields = (
        ('S', r'$\sum_a Y_{t,a}=1-\epsilon_t$ (%)', (81, 89, 2)),
        ('epsilon', r'$\epsilon_t$ (%)', (11, 19, 2)),
        ('coverage', r'$\sum_{a\in\mathrm{displayed}}Y_{t,a} / \sum_a Y_{t,a}$ (%)', (27, 64, 10)),
        ('C', r'$C$', (.995, 1.012, .004)),
        ('baryon', r'$\sum_{a\in\mathrm{baryons}} b_{t,a}$ (%)', (0, 42, 10)),
        ('meson', r'$\sum_{a\in\mathrm{mesons}} b_{t,a}$ (%)', (58, 100, 10)),
    )
    sectors = ('charm', 'beauty')
    for ax, (field, label, bounds) in zip(grid.flat, fields):
        for tune in TUNE_STYLES:
            if field == 'C':
                plot_categories(ax, tune, [corrections[s, tune] for s in sectors], field)
            else:
                plot_categories(ax, tune, [closure[t, tune] for t in TRIGGERS], field, scale=100)
        panel(ax, bounds, unity=field == 'C', labels=sectors if field == 'C' else TRIGGER_LABELS)
        ax.tick_params(labelbottom=True)
        ax.set_ylabel(label)
    fig.align_ylabels(grid)
    save_plot(fig, output, 'integrated')


def partner_plot(tables, output):
    partners = {(r['trigger_pdg'], abs(r['os_pdg']), r['tune']): r
                for r in tables['partners'] if r['class_id'] == 0 and r['displayed']}
    d, lc, b, lb = TRIGGER_LABELS
    fig, grid = publication_panels((d+' trigger', b+' trigger'), 'Associate Species',
                                   height=5.35, bottom=.12, stack=(1, 1), row_space=.31,
                                   bottom_letters=(0, 1, 2, 3))
    panels = ((421, d, CHARM), (521, b, BEAUTY), (4122, lc, CHARM),
              (5122, lb, BEAUTY_BARYON_PARTNERS))
    for i, (trigger, title, species) in enumerate(panels):
        ax = grid.flat[i]
        if i >= 2:
            ax.set_title(title+' trigger', loc='left', size=9, pad=8)
        for tune in TUNE_STYLES:
            plot_categories(ax, tune, [partners[trigger, p, tune] for p in species], 'b', scale=100)
        low, high = ax.dataLim.intervaly
        if low < .014 or high > 40:
            raise ValueError(f'Paper scale clips partner fraction or uncertainty: {low}, {high}')
        ax.set_yscale('log')
        ax.set_ylim(.014, 40)
        ax.set_yticks((.02, .1, 1, 10))
        ax.set_yticklabels(('.02', '.1', '1', '10'))
        ax.set_xticks(range(len(species)))
        ax.set_xticklabels(species_labels(species))
        ax.tick_params(labelbottom=True, axis='x', pad=5)
        ax.axvline(3.5 if trigger in (521, 5122) else 2.5, color='#bcbcbc', lw=.65, zorder=0)
    for ax in grid[:, 0]:
        ax.set_ylabel(r"$b_{t,a}=Y_{t,a}/\sum_{a'}Y_{t,a'}$ (%)")
    fig.align_ylabels(grid[:, 0])
    save_plot(fig, output, 'partner-fractions')


def write_plots(tables, output):
    import matplotlib.pyplot as plt

    with plt.rc_context(PUBLICATION_STYLE):
        integrated_plot(tables, output)
        activity_plots(tables, output)
        partner_plot(tables, output)
        trigger_plots(tables, output)
