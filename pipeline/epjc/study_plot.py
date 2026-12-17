"""Render the study's balance sums and selected projection summaries."""
import json
import os
from pathlib import Path
import tempfile
import textwrap

from matplotlib import rc_context, rcParams
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

from .presentation import CLASSES
from .selection import selection


ACCEPTANCE = {
    'both_eta4': 'Trigger and associate |η| ≤ 4',
    'associate_unlimited': 'Trigger |η| ≤ 4, unrestricted associate η',
    'both_unlimited': 'Unrestricted trigger and associate η',
}
STATUS = ('Filled point ± 1 jackknife SE   ·   Open point: SE withheld   ·   Triangle: flagged center'
          '   ·   Foot marks: gray = missing, gold = absent support')
ACTIVITY = 'Charged primaries exclude heavy flavour and require pT > 0.15 GeV/c.'


def draw(ax, points):
    """Render each available value and its supplied error independently."""
    groups = {}
    missing, absent = [], []
    for x, row in points:
        if row.get('support_status') in ('ABSENT', 'ZERO_SUPPORT'):
            absent.append(x)
        if row['center'] is None:
            missing.append(x)
            continue
        key = (row['center_status'] == 'AVAILABLE', row['standard_error'] is not None)
        groups.setdefault(key, []).append((x, row['center'], row['standard_error']))
    for (valid, has_se), values in groups.items():
        xs, ys, errors = zip(*values)
        color = '#145b75' if valid else '#99490f'
        ax.errorbar(xs, ys, yerr=errors if has_se else None, ls='none',
                    marker='o' if valid else '^', ms=3.5, color=color,
                    mfc=color if has_se else 'white', capsize=1.8, elinewidth=.85)
    if missing:
        ax.plot(missing, [.025]*len(missing), '|', color='#768089',
                transform=ax.get_xaxis_transform(), ms=5)
    if absent:
        ax.plot(absent, [.07]*len(absent), '|', color='#a97815',
                transform=ax.get_xaxis_transform(), ms=4)
    ax.grid(axis='y', color='#dbe0e3', linewidth=.6)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.tick_params(labelsize=8)


def describe(document):
    cuts = selection(document)
    if 'selection' not in document:
        return ACCEPTANCE.get(document.get('acceptance', 'both_eta4'))

    def region(pair):
        if pair is None:
            return 'any η'
        lo, hi = pair
        return f'|η| ≤ {hi:g}' if lo == -hi else f'{lo:g} ≤ η ≤ {hi:g}'
    return f'Trigger {region(cuts.trigger)}, associate {region(cuts.associate)}'


def literal(name):
    return name if 'text.parse_math' in rcParams else name.replace('$', r'\$')


def activity_region(activity):
    if activity == 'all':
        return 'all η'
    if isinstance(activity, tuple):
        return f'{activity[0]:g} ≤ η ≤ {activity[1]:g}'
    return f'|η| ≤ {activity}'


def class_ticks(ax, edges, fixed, activity):
    labels = ['All']
    for i in range(1, len(CLASSES)):
        low = edges[i-1]+1 if i <= len(edges) else 0
        high = edges[i-2] if i >= 2 else None
        interval = (f'≥{low}' if high is None else '∅' if high < low else
                    str(low) if low == high else f'{low}–{high}')
        labels.append(interval if fixed else f'{CLASSES[i]}%\n{interval}')
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=40, ha='right')
    ax.set_xlabel(f'Fixed charged-primary count, {activity_region(activity)}' if fixed else
                  f'Tune-local nominal percentile / charged-primary count, {activity_region(activity)}')


def pages(pdf, tune, size, heading, detail, panels, plot):
    for start in range(0, len(panels), 4):
        fig = Figure(figsize=(12, 8.5))
        fig.subplots_adjust(left=.085, right=.97, top=.79, bottom=.15, hspace=.85, wspace=.27)
        fig.text(.06, .945, heading, fontsize=19, weight='bold', color='#172e3b')
        name = textwrap.fill(literal(tune), width=100)
        fig.text(.06, .90, f'{name}   ·   {size:,} successful events', fontsize=12, va='top')
        fig.text(.06, .822, detail, fontsize=10)
        for i, panel in enumerate(panels[start:start+4]):
            ax = fig.add_subplot(2, 2, i+1)
            plot(ax, panel)
        fig.text(.06, .034, STATUS, fontsize=9, color='#354753')
        pdf.savefig(fig)
        fig.clear()


def balance_pages(pdf, document, tune):
    data = document['tunes'][tune]
    groups = {}
    for row in data['observables']:
        groups.setdefault(row['trigger_pdg'], []).append((row['class_id'], row['total']))

    def plot(ax, trigger):
        draw(ax, groups[trigger])
        class_ticks(ax, data['thresholds'][0], document['fixed_nch'] is not None, selection(document).activity)
        ax.set_title(f'Trigger PDG {trigger}', loc='left')
        ax.set_ylabel('Integrated balance S')
        ax.axhline(1, color='#8997a0', lw=.7, ls='--')

    pages(pdf, tune, document['events_per_tune'], 'Integrated heavy-flavour balance',
          describe(document) + '   ·   ' + ACTIVITY,
          sorted(groups), plot)


def projection_pages(pdf, document, tune):
    data = document['tunes'][tune]
    panels, tails = {}, {}
    for row in data['multiplicity']:
        eta = {'a15_eta1': 1, 'a15_eta4': 4}.get(row['activity'], selection(document).activity)
        key = (f'Charged primaries, {activity_region(eta)}', 'Charged-primary count', 'Probability per event')
        panels.setdefault(key, []).append((row['bin'], row))
    for row in data['spectra']:
        if row['axis'] == 'eta':
            edges = document['axes']['eta']
            i = row['bin']
            key = (f'Direct final spectrum, PDG {row["pdg"]}', 'Pseudorapidity η',
                   'Fraction of species per bin')
            if i >= len(edges)-1:
                bound = 'η < −4' if i == len(edges)-1 else 'η > 4'
                fraction = '—' if row['center'] is None else f"{row['center']:.3g}"
                tails.setdefault(key, []).append(f'{bound}  {fraction}')
            else:
                panels.setdefault(key, []).append(((edges[i]+edges[i+1])/2, row))
    for row in data['correlations']:
        if row['component'] == 'OS_MINUS_SS' and row['os_associate'] == 0:
            edges = document['axes']['dphi']
            i = row['bin']
            key = (f'All selected associates, trigger PDG {row["trigger"]}',
                   'Δφ (rad)', 'Net pairs / trigger / rad')
            panels.setdefault(key, []).append(((edges[i]+edges[i+1])/2, row))
    for row in data['baryon_meson']:
        key = (f'Trigger {row["trigger"]}, associates {row["os_baryon"]} / {row["os_meson"]}',
               'class', 'Net baryon / meson yield')
        panels.setdefault(key, []).append((row['class_id'], row))

    def plot(ax, key):
        title, xlabel, ylabel = key
        draw(ax, panels[key])
        ax.set_title(title, loc='left', fontsize=11)
        ax.set_ylabel(ylabel)
        if key in tails:
            xlabel += '    ·    ' + '    '.join(tails[key])
        if xlabel == 'class':
            class_ticks(ax, data['thresholds'][0], document.get('fixed_nch') is not None, selection(document).activity)
        else:
            ax.set_xlabel(xlabel)

    pages(pdf, tune, document['events_per_tune'], 'Multiplicity, spectra and pair projections',
          describe(document) + '   ·   ' + ACTIVITY,
          list(panels), plot)


def compare_pages(pdf, document, names):
    """Overlay the same activity definition without pairing independent tune blocks."""
    colors = ['#09688c', '#b5441e', '#287457', '#784c99', '#996111', '#a12d65']
    cuts = document.get('fixed_nch')
    if cuts is None:
        labels = ['All'] + [CLASSES[i]+'%' for i in range(1, len(CLASSES))]
    else:
        endpoints = [0] + [cut+1 for cut in cuts]
        labels = ['All', f'≥{endpoints[-1]}'] + [
            f'{low}–{high}' for low, high in reversed(list(zip(endpoints, cuts)))]
    for start in range(0, len(names), len(colors)):
        tunes = names[start:start+len(colors)]
        fig = Figure(figsize=(12, 8.5))
        fig.subplots_adjust(left=.09, right=.97, top=.78, bottom=.15, hspace=.73, wspace=.26)
        fig.text(.06,.94, 'Tune comparison', fontsize=20, weight='bold')
        fig.text(.06,.895, describe(document) + '   ·   ' +
                 ('Common charged counts' if cuts is not None else 'Tune-local activity percentiles')
                 + f', {activity_region(selection(document).activity)}')
        for index, (trigger, baryon) in enumerate(((421,4122),(521,5122))):
            for ratio in (False, True):
                ax = fig.add_subplot(2,2,1+index+2*ratio)
                if ratio:
                    ax.axhline(1, color='#a2b7bd', lw=.9, ls='--')
                title = (f'Normalized Λ-partner ratio   ·   PDG {baryon} / {trigger}' if ratio else
                         f'Baryonic share   ·   PDG {trigger} triggers')
                ax.set_title(title, loc='left', fontsize=12)
                for j, name in enumerate(tunes):
                    data = document['tunes'][name]
                    if ratio:
                        pairs = [(r['class_id'],r['K_corrected']) for r in data['comparisons']
                                 if abs(r['baryon_associate_pdg']) == baryon]
                    else:
                        pairs = [(r['class_id'],r['baryon_fraction']) for r in data['observables']
                                 if r['trigger_pdg'] == trigger]
                    offset = (j-(len(tunes)-1)/2)*.55/len(tunes)
                    for c, estimate in pairs:
                        if estimate['center'] is None:
                            continue
                        se = estimate['standard_error']
                        ax.errorbar(c+offset, estimate['center'], yerr=se, color=colors[j],
                                    marker='o', ms=4, mfc='white' if se is None else colors[j], capsize=2)
                    if index == 0 and not ratio:
                        ax.plot([], [], 'o', color=colors[j], label=literal(name))
                ax.set_xticks(range(len(labels)))
                ax.set_xticklabels(labels, rotation=35, ha='right', fontsize=8)
                ax.grid(axis='y', color='#e1e6ea')
                ax.spines['top'].set_visible(False)
                ax.spines['right'].set_visible(False)
        fig.legend(loc='upper left', bbox_to_anchor=(.05,.88), ncol=3, frameon=False, fontsize=9)
        fig.text(.06,.04,'Filled points show one jackknife standard error. Open points have withheld errors. Undefined centers are omitted.',fontsize=9)
        pdf.savefig(fig)
        fig.clear()


def render(directory, record, output):
    directory, output = Path(directory), Path(output)
    if (output.exists() or output.is_symlink() or output.suffix.lower() != '.pdf'
            or directory.resolve() in output.resolve().parents):
        raise ValueError('Choose a new PDF outside the verified study directory')
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp)/'study.pdf'
        with rc_context({'font.family': 'DejaVu Sans', 'pdf.fonttype': 42,
                         **({'text.parse_math': False} if 'text.parse_math' in rcParams else {})}), PdfPages(staged) as pdf:
            for profile in record['profiles']:
                document = json.loads((directory/f'balance-{profile}.json').read_bytes())
                if len(record['tunes']) > 1:
                    compare_pages(pdf, document, record['tunes'])
                for tune in record['tunes']:
                    balance_pages(pdf, document, tune)
            if 'projections.json' in record['files']:
                document = json.loads((directory/'projections.json').read_bytes())
                for tune in record['tunes']:
                    projection_pages(pdf, document, tune)
        os.link(staged, output)
