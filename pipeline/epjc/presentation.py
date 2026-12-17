"""Export publication tables and figures from a verified EPJC balance JSON."""
import argparse
import csv
import gzip
import hashlib
import json
import math
import re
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
CLASSES = ('0-100', '0-1', '1-10', *(f'{i}-{i+10}' for i in range(10, 100, 10)))
TRIGGER_NAMES = dict(zip(TRIGGERS, ('D0', 'Lambda_c+', 'B+', 'Lambda_b0')))
COMPARISON_CLASSES = (0, 1, 6, 10, 2, 3, 4, 5, 7, 8, 9, 11)
BONFERRONI_T9 = 5.045639667266529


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
    return dict(closure=closure, partners=partners, corrections=corrections, ratios=ratios)


# Keep the publication exports independent of ROOT, with the tune identities,
# physical width and categorical offsets of config/plot.json.
PUBLICATION_STYLE = {
    'font.size': 8.5, 'font.family': 'DejaVu Sans', 'mathtext.fontset': 'dejavusans',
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


def publication_panels(titles, xlabel, *, height, bottom, sharey=True):
    """Two panels with a shared sample caption, tune key and category title."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.ticker import AutoMinorLocator

    fig, axes = plt.subplots(1, 2, figsize=(18 / 2.54, height), sharey=sharey)
    fig.subplots_adjust(left=.097, right=.983, bottom=bottom, top=1 - .43 / height,
                        wspace=0 if sharey else .25)
    for ax, letter, title in zip(axes, ('a)', 'b)'), titles):
        ax.set_title(title, loc='left', size=9, pad=8)
        ax.tick_params(which='both', top=True, right=True, direction='in', width=.65)
        ax.tick_params(which='major', length=4.5, pad=3)
        ax.tick_params(which='minor', length=2.5)
        ax.tick_params(axis='x', length=2.5)
        ax.yaxis.set_minor_locator(AutoMinorLocator(5))
        ax.annotate(letter, (0, 1), xycoords='axes fraction', xytext=(7, -9),
                    textcoords='offset points', va='top')
    caption = (r'PYTHIA-8.317; pp, $\sqrt{s}=13.6$ TeV' '\n'
               r'Hard $\mathrm{c\bar{c}}$, $\mathrm{b\bar{b}}$; '
               r'$\hat{p}_{\mathrm{T}}\geq 2$ GeV/$c$; $|\eta|\leq 4$')
    axes[0].annotate(caption, (0, 1), xycoords='axes fraction', xytext=(23, -9),
                     textcoords='offset points', va='top', fontsize=8, linespacing=1.35)
    handles = [Line2D([], [], color=color, marker=marker, markersize=3.2,
                      markeredgewidth=0, linewidth=.6, label=tune)
               for tune, (color, marker, _) in TUNE_STYLES.items()]
    axes[1].legend(handles=handles, loc='upper right', bbox_to_anchor=(.94, .97),
                   handlelength=1, handletextpad=.25, borderpad=.4,
                   labelspacing=.6, frameon=False)
    fig.text(.54, .11 / height, xlabel, ha='center', va='bottom')
    return fig, axes


def plot_categories(ax, tune, rows, field, *, scale=1):
    """Draw full bin widths at the central values and one SE at each marker."""
    color, marker, offset = TUNE_STYLES[tune]
    width = ax.get_window_extent().width * 72 / ax.figure.dpi / len(rows)
    # Keep nearly coincident markers distinguishable even in the 11-class view.
    offset *= max(1., 3.5 / (.08 * width))
    for i, row in enumerate(rows):
        if row[field] is None:
            continue
        center = scale * row[field]
        se = row[field + '_se']
        ax.hlines(center, i - .5, i + .5, color=color, linewidth=.6)
        ax.errorbar(i + offset, center, yerr=None if se is None else scale * se,
                    color=color, marker=marker, ms=3.2, markeredgewidth=0,
                    linestyle='none', elinewidth=.85, capsize=0, zorder=3)
    ax.set_xlim(-.5, len(rows) - .5)


def save_plot(fig, output, name):
    import matplotlib.pyplot as plt

    try:
        fig.savefig(output / f'{name}.pdf', metadata={'CreationDate': None, 'ModDate': None})
        fig.savefig(output / f'{name}.png', dpi=300)
    finally:
        plt.close(fig)


def write_plots(tables, output):
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MultipleLocator

    closure = {(r['class_id'], r['trigger_pdg'], r['tune']): r for r in tables['closure']}
    ratios = {(abs(r['os_meson_pdg']), r['tune']): r for r in tables['ratios']
              if r['displayed'] and r['class_id'] == 0}
    d, lc, b, lb = TRIGGER_LABELS
    with plt.rc_context(PUBLICATION_STYLE):
        fig, axes = publication_panels((d + ' trigger', b + ' trigger'),
                                       'Multiplicity percentile (%)', height=3.2, bottom=.26)
        for ax, trigger in zip(axes, (421, 521)):
            for tune in TUNE_STYLES:
                rows = [closure[i, trigger, tune] for i in range(1, 12)]
                plot_categories(ax, tune, rows, 'baryon', scale=100)
            ax.set_xticks(range(11))
            ax.set_xticklabels([c.replace('-', '–') for c in CLASSES[1:]],
                               rotation=60, fontsize=8)
            ax.set_ylim(0, 45)
            ax.yaxis.set_major_locator(MultipleLocator(10))
        axes[0].set_ylabel('Baryonic share (%)')
        save_plot(fig, output, 'baryon-evolution')

        fig, axes = publication_panels(('Closure deficit', 'Displayed share'),
                                       'Trigger Species', height=2.95, bottom=.22, sharey=False)
        for ax, field, label, limits, step in (
                (axes[0], 'epsilon', r'$\epsilon_t$ (%)', (12, 19.5), 1),
                (axes[1], 'coverage', r'$D_t/S_t$ (%)', (30, 71), 5)):
            for tune in TUNE_STYLES:
                rows = [closure[0, t, tune] for t in TRIGGERS]
                plot_categories(ax, tune, rows, field, scale=100)
            ax.set_xticks(range(4))
            ax.set_xticklabels(TRIGGER_LABELS, fontsize=11)
            ax.set_ylabel(label)
            ax.set_ylim(*limits)
            ax.yaxis.set_major_locator(MultipleLocator(step))
        save_plot(fig, output, 'integrated')

        titles = (lc + ' trigger / ' + d + ' trigger', lb + ' trigger / ' + b + ' trigger')
        fig, axes = publication_panels(titles, 'Associate Species (meson trigger)',
                                       height=3.8, bottom=.2)
        # For beauty the two triggers have opposite beauty signs. Label the
        # denominator associates consistently with the definition in the text.
        charm = {421: r'\bar{\mathrm{D}}^0', 411: r'\mathrm{D}^-', 431: r'\mathrm{D}_{\mathrm{s}}^-',
                 4122: r'\bar{\Lambda}_{\mathrm{c}}^-', 4112: r'\bar{\Sigma}_{\mathrm{c}}^0',
                 4212: r'\bar{\Sigma}_{\mathrm{c}}^-', 4222: r'\bar{\Sigma}_{\mathrm{c}}^{--}'}
        beauty = {521: r'\mathrm{B}^-', 511: r'\bar{\mathrm{B}}^0',
                  531: r'\bar{\mathrm{B}}_{\mathrm{s}}^0', 541: r'\mathrm{B}_{\mathrm{c}}^-',
                  5122: r'\Lambda_{\mathrm{b}}^0', 5112: r'\Sigma_{\mathrm{b}}^-',
                  5212: r'\Sigma_{\mathrm{b}}^0', 5222: r'\Sigma_{\mathrm{b}}^+'}
        for ax, labels in zip(axes, (charm, beauty)):
            ax.axhline(1., color='#777777', lw=.7, ls=(0, (1, 4)), zorder=0)
            for tune in TUNE_STYLES:
                rows = [ratios[pdg, tune] for pdg in labels]
                plot_categories(ax, tune, rows, 'K_corrected')
            ax.set_xticks(range(len(labels)))
            ax.set_xticklabels(['$' + label + '$' for label in labels.values()], fontsize=9)
            ax.tick_params(axis='x', pad=10)
            ax.yaxis.set_major_locator(MultipleLocator(.25))
            ax.set_ylim(.4, 1.6)
        axes[0].set_ylabel(r'$K_a^{\mathrm{corr}}$ (integrated)')
        save_plot(fig, output, 'trigger-ratio')


def export(source, output):
    from tempfile import TemporaryDirectory

    source, output = Path(source), Path(output)
    opener = gzip.open if source.suffix == '.gz' else open
    with opener(source, 'rt', encoding='utf-8') as stream:
        tables = table_rows(json.load(stream))
    if output.exists() or output.is_symlink():
        raise FileExistsError(f'output already exists: {output}')
    with TemporaryDirectory(dir=output.parent) as scratch:
        staging = Path(scratch)
        (staging / 'tables').mkdir()
        (staging / 'plots').mkdir()
        for name, rows in tables.items():
            with (staging / 'tables' / f'{name}.csv').open('x', encoding='utf-8', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
                writer.writeheader()
                writer.writerows(rows)
        write_plots(tables, staging / 'plots')
        output.mkdir()
        (staging / 'tables').rename(output / 'tables')
        (staging / 'plots').rename(output / 'plots')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('balance_json')
    parser.add_argument('new_output_dir')
    args = parser.parse_args(argv)
    try:
        import matplotlib
        matplotlib.use('Agg')
        export(args.balance_json, args.new_output_dir)
    except (OSError, ValueError, TypeError, KeyError, ImportError) as error:
        parser.exit(2, f'ERROR: {error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
