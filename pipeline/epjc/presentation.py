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


def write_plots(tables, output):
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.lines import Line2D
    from matplotlib.ticker import MaxNLocator

    def number(value):
        return np.nan if value is None else value

    with plt.rc_context():
        plt.rcParams.update({'font.size':9,'font.family':'DejaVu Sans','axes.spines.right':False,'axes.spines.top':False,'axes.linewidth':.65,'pdf.fonttype':42,'axes.labelcolor':'#182E40','text.color':'#182E40','xtick.color':'#182E40','ytick.color':'#182E40'})
        tunes=['Monash','SJ','CP']
        colors=['#163e67','#007c74','#c75016']
        marks=['o','s','^']
        T=[r'$D^0$',r'$\Lambda_c^+$',r'$B^+$',r'$\Lambda_b^0$']
        A = {(r['class_id'], r['trigger_pdg'], r['tune']): r for r in tables['closure']}
        def style(ax):
            ax.grid(which='major',axis='y',color='#d9e3ea',lw=.6)
            ax.set_axisbelow(True)
            ax.tick_params(length=3,pad=3,labelsize=8.5)
            ax.yaxis.set_major_locator(MaxNLocator(5))
        def key(f):
            handles=[Line2D([],[],marker=m,ms=5,color=c,lw=1.2) for m,c in zip(marks,colors)]
            f.legend(handles,tunes,ncol=3,loc='upper center',frameon=False,bbox_to_anchor=(0.5,1.005),fontsize=9)
        def save(f,name):
            try:
                f.savefig(output / f'{name}.pdf', metadata={'CreationDate': None, 'ModDate': None})
            finally:
                plt.close(f)
        fig,axes=plt.subplots(1,2,figsize=(7.1,3.2))
        fig.subplots_adjust(left=.1,bottom=.24,top=.75,right=.98,wspace=.25)
        key(fig)
        for ax,t,st in zip(axes,[421,521],['Charm   /   '+T[0]+' trigger','Beauty   /   '+T[2]+' trigger']):
            style(ax)
            ax.set_title(st,loc='left',size=10,weight='bold',pad=8)
            x=np.arange(11)
            for i,u in enumerate(tunes):
                r=[A[j,t,u] for j in range(1,12)]
                ax.errorbar(x+.12*(i-1),[100*number(z['baryon']) for z in r],yerr=[100*number(z['baryon_se']) for z in r],color=colors[i],marker=marks[i],ms=3.7,lw=1.05,capsize=1.55)
            ax.set_xlim(-.48,10.48)
            ax.set_xticks(x)
            ax.set_xticklabels([z['percentile'].replace('-','–') for z in r],rotation=52,ha='right',fontsize=7.6)
            ax.set_xlabel('Multiplicity percentile (%)',fontsize=9)
        axes[0].set_ylabel('Baryonic share (%)')
        save(fig,'baryon-evolution')
        fig,axes=plt.subplots(1,2,figsize=(7.1,2.95))
        fig.subplots_adjust(left=.1,bottom=.21,top=.74,right=.98,wspace=.28)
        key(fig)
        for ax,(fld,label) in zip(axes,[('epsilon',r'Closure deficit   $\epsilon_t$  (%)'),('coverage','Share in Figs. 4–7  (%)')]):
            style(ax)
            ax.set_title(label,loc='left',size=10,weight='bold',pad=7)
            for i,u in enumerate(tunes):
                r=[A[0,t,u] for t in (421,4122,521,5122)]
                ax.errorbar(np.arange(4)+.19*(i-1),[100*number(z[fld]) for z in r],yerr=[100*number(z[fld+'_se']) for z in r],color=colors[i],marker=marks[i],ms=4.4,ls='none',lw=1,capsize=2)
            ax.set_xticks(range(4))
            ax.set_xticklabels(T, fontsize=10)
            ax.set_xlim(-.52, 3.52)
            ax.set_xlabel('Trigger species')
        save(fig,'integrated')


        data = {(r['class_id'], abs(r['os_meson_pdg']), r['tune']): r
                for r in tables['ratios'] if r['displayed']}
        fig,axes=plt.subplots(1,2,figsize=(7.1,3.8))
        fig.subplots_adjust(left=.095,bottom=.15,top=.795,right=.985,wspace=.31)
        key(fig)
        for ax,st,ids,labs in zip(axes,['Charm','Beauty'],[[421,411,431,4122,4112,4212,4222],[521,511,531,541,5122,5112,5212,5222]],[[r'$\bar D^0$',r'$D^-$',r'$D_s^-$',r'$\bar\Lambda_c^-$',r'$\bar\Sigma_c^0$',r'$\bar\Sigma_c^-$',r'$\bar\Sigma_c^{--}$'],[r'$B^-$',r'$\bar B^0$',r'$\bar B_s^0$',r'$B_c^-$',r'$\Lambda_b^0$',r'$\Sigma_b^-$',r'$\Sigma_b^0$',r'$\Sigma_b^+$']]):
            ax.set_title(st,loc='left',size=10,weight='bold',pad=8)
            ax.axvline(1.,ls='--',color='#455667',lw=.8,zorder=-2)
            ax.axhline(len(ids)-4.5,color='#bccbd3',lw=.6)
            ax.grid(which='major',axis='x',color='#d9e3ea',lw=.55)
            ax.set_axisbelow(True)
            ax.tick_params(length=2.3,labelsize=9)
            for i,u in enumerate(tunes):
                r=[data[0,t,u] for t in ids]
                ax.errorbar([number(z['K_corrected']) for z in r],np.arange(len(r))+.215*(i-1),xerr=[number(z['K_corrected_se']) for z in r],color=colors[i],marker=marks[i],ms=3.5,ls='none',lw=1,capsize=1.6)
            ax.set_xticks(np.arange(.6,1.401,.2))
            ax.set_xlim(.5, 1.425)
            ax.set_ylim(len(ids)-.48, -.56)
            ax.set_yticks(range(len(ids)))
            ax.set_yticklabels(labs,fontsize=9)
            ax.set_xlabel(r'$K_a^{\rm corr}$  (integrated)')
        save(fig,'trigger-ratio')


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
