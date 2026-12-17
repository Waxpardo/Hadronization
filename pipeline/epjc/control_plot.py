"""Plot the integrated normalized Lambda ratios in the three simulated windows."""
import csv
from itertools import product
import math
from pathlib import Path

from .controls import PROFILES
from .presentation import (ALIASES, PUBLICATION_STYLE, TRIGGER_LABELS, TUNE_STYLES,
                           plot_categories, save_plot)


SECTORS = ('charm', 'beauty')
CUT = r'$|\eta|\leq 4$'
WINDOWS = {'both_eta4': (CUT, CUT),
           'associate_unlimited': (CUT, 'No cut'),
           'both_unlimited': ('No cut', 'No cut')}


def _read_ratios(csv_path):
    """Read the pooled estimates and their matched delete-one standard errors."""
    expected = set(product(SECTORS, ALIASES, map(str, PROFILES)))
    ratios = {}
    with Path(csv_path).open(encoding='utf-8', newline='') as stream:
        for row in csv.DictReader(stream):
            if row['metric'] != 'normalized_lambda':
                continue
            key = row['sector'], row['tune'], row['profile']
            if row['class_id'] != '0' or key not in expected or key in ratios:
                raise ValueError(f'Unexpected integrated Lambda ratio {key}')
            center, se = float(row['center']), float(row['se'])
            if not math.isfinite(center) or not math.isfinite(se) or se < 0:
                raise ValueError(f'Invalid integrated Lambda estimate {key}')
            ratios[key] = dict(K=center, K_se=se)
    if ratios.keys() != expected:
        raise ValueError('Incomplete integrated Lambda acceptance comparison')
    return ratios


def write_controls(csv_path, directory):
    """Render inference.csv with categorical windows and one statistical SE."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.ticker import AutoMinorLocator, MultipleLocator

    ratios = _read_ratios(csv_path)
    output = Path(directory)
    output.mkdir(parents=True, exist_ok=True)
    d, lc, b, lb = TRIGGER_LABELS
    titles = (lc + ' trigger / ' + d + ' trigger', lb + ' trigger / ' + b + ' trigger')
    windows = [WINDOWS[profile] for profile in PROFILES.values()]
    with plt.rc_context(PUBLICATION_STYLE):
        fig, axes = plt.subplots(1, 2, figsize=(18 / 2.54, 3.65), sharey=True)
        fig.subplots_adjust(left=.11, right=.983, bottom=.24, top=.88, wspace=0)
        for ax, sector, title, letter in zip(axes, SECTORS, titles, ('a)', 'b)')):
            ax.set_title(title, loc='left', size=9, pad=8)
            ax.tick_params(which='both', top=True, right=True, direction='in', width=.65)
            ax.tick_params(axis='y', length=4.5, pad=3)
            ax.tick_params(which='minor', length=2.5)
            ax.yaxis.set_minor_locator(AutoMinorLocator(5))
            ax.yaxis.set_major_locator(MultipleLocator(.05))
            ax.annotate(letter, (0, 1), xycoords='axes fraction', xytext=(7, -9),
                        textcoords='offset points', va='top')
            ax.axhline(1., color='#777777', lw=.7, ls=(0, (1, 4)), zorder=0)
            for tune, alias in ALIASES.items():
                rows = [ratios[sector, tune, str(p)] for p in PROFILES]
                plot_categories(ax, alias, rows, 'K')
            ax.set_xticks(range(len(windows)))
            ax.set_xticklabels([])
            ax.tick_params(axis='x', length=2.5)
            for i, window in enumerate(windows):
                for value, y in zip(window, (-12, -26)):
                    ax.annotate(value, (i, 0), xycoords=('data', 'axes fraction'),
                                xytext=(0, y), textcoords='offset points', ha='center', va='center')
        for label, y in zip(('Trigger', 'Associate'), (-12, -26)):
            axes[0].annotate(label, (0, 0), xycoords='axes fraction', xytext=(-4, y),
                             textcoords='offset points', ha='right', va='center')

        axes[0].set_ylim(.98, 1.26)
        axes[0].set_ylabel(r'$K_{\Lambda}^{\mathrm{corr}}$ (integrated)')
        caption = (r'PYTHIA-8.317; pp, $\sqrt{s}=13.6$ TeV' '\n'
                   r'Hard $\mathrm{c\bar{c}}$, $\mathrm{b\bar{b}}$; '
                   r'$\hat{p}_{\mathrm{T}}\geq 2$ GeV/$c$')
        axes[0].annotate(caption, (0, 1), xycoords='axes fraction', xytext=(23, -9),
                         textcoords='offset points', va='top', fontsize=8, linespacing=1.35)
        handles = [Line2D([], [], color=color, marker=marker, markersize=3.2,
                          markeredgewidth=0, linewidth=.6, label=tune)
                   for tune, (color, marker, _) in TUNE_STYLES.items()]
        axes[1].legend(handles=handles, loc='upper right', bbox_to_anchor=(.94, .97),
                       handlelength=1, handletextpad=.25, borderpad=.4,
                       labelspacing=.6, frameon=False)
        axes[1].annotate(r'$\pm 1$ jackknife SE', (0, 1), xycoords='axes fraction',
                         xytext=(23, -9), textcoords='offset points', va='top', fontsize=8)
        fig.text(.546, .04, 'Pseudorapidity acceptance', ha='center', va='bottom')
        save_plot(fig, output, 'acceptance-controls')
