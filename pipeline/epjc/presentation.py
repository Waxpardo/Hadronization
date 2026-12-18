"""Paper panels for closure, displayed channels, composition and trigger ratios."""
from functools import partial

from pipeline.plot.style import PUBLICATION_STYLE, TUNE_STYLES
from .observables import TRIGGERS
from .selection import CLASSES
from .tables import COMPARISON_CLASSES

TRIGGER_LABELS = (r'$\mathrm{D}^0$', r'$\Lambda_{\mathrm{c}}^+$',
                  r'$\mathrm{B}^+$', r'$\Lambda_{\mathrm{b}}^0$')
TRIGGER_NAMES = dict(zip(TRIGGERS, TRIGGER_LABELS))
TRIGGER_PAIRS = ((421, 521), (4122, 5122))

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


# Multiplicity increases to the right. The pooled sample is separate.
ACTIVITY = 'Multiplicity percentile interval (%)'
CLASSES_ASC = tuple(range(len(CLASSES)-1, 0, -1))
SELECTED = COMPARISON_CLASSES[:4]
RATIOS = ('K_raw', 'K_corrected')
CHANNELS = {'charm': CHARM, 'beauty': BEAUTY}
RATIO_TITLES = {
    'charm': r'$\Lambda_{\mathrm{c}}^+\,/\,\mathrm{D}^0$ triggers',
    'beauty': r'$\Lambda_{\mathrm{b}}^0\,/\,\mathrm{B}^+$ triggers',
}


def publication_panels(titles, xlabel, *, height, ratio_height=0, note='', repeat_x=False,
                       short_bins=False):
    """Keep fixed physical margins and type sizes at the paper's 18 cm width."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.ticker import AutoMinorLocator

    activity = xlabel == ACTIVITY
    width = 18 * 72 / 2.54
    left, right, gap = 53, 10, 58
    column_width = (width - left - gap - right) / 2
    # Allow for the taller math-text metrics of the cluster Matplotlib build.
    header = 56 if activity else 40
    footer = 54 if activity and not short_bins else 39
    spacing = 41 if repeat_x else 23
    row_height = height + ratio_height
    total = header + 15 + len(titles)*row_height + (len(titles)-1)*spacing + footer
    fig = plt.figure(figsize=(width/72, total/72))
    caption = (r'PYTHIA-8.317, pp at $\sqrt{s}=13.6$ TeV' '\n'
               r'Hard $\mathrm{c\bar{c}}$, $\mathrm{b\bar{b}}$; '
               r'$\hat{p}_{\mathrm{T}}\geq 2$ GeV/$c$; $|\eta|\leq 4$')
    if activity:
        caption += '\n' + r'$N_{\mathrm{ch}}$: charged primaries, $p_{\mathrm{T}}>0.15$ GeV/$c$; $|\eta|\leq 4$'
    fig.text(left/width, 1-5/total, caption, va='top', fontsize=8.4, linespacing=1.24)
    key = [Line2D([], [], color=color, marker=marker, markersize=4, markeredgewidth=0,
                  linewidth=.7, label=tune)
           for tune, (color, marker, _) in TUNE_STYLES.items()]
    fig.legend(handles=key, loc='upper right', bbox_to_anchor=(1-right/width, 1-5/total),
               ncol=3, borderaxespad=0, borderpad=0, handlelength=1.4,
               handletextpad=.4, columnspacing=1.3, frameon=False, fontsize=9.2)
    if note:
        fig.text(1-right/width, 1-21/total, note, ha='right', va='top', fontsize=8.2)
    fig.text((left+width-right)/(2*width), 4/total, xlabel, ha='center', fontsize=10, va='bottom')

    def axes(x, top, size, show_labels):
        ax = fig.add_axes([x/width, (top-size)/total, column_width/width, size/total])
        ax.tick_params(which='both', top=True, right=True, direction='in', width=.65)
        ax.tick_params(axis='y', which='major', length=4, pad=3, labelsize=8.5)
        ax.tick_params(axis='y', which='minor', length=2.3)
        ax.yaxis.set_minor_locator(AutoMinorLocator(4))
        ax.tick_params(axis='x', which='major', length=3.5, labelbottom=False)
        ax.tick_params(axis='x', which='minor', length=0, labelbottom=show_labels,
                       pad=5, labelsize=8.6 if activity else 10,
                       labelrotation=90 if activity and not short_bins else 0)
        return ax

    grid = []
    for row, pair in enumerate(titles):
        top = total - header - 15 - row*(row_height + spacing)
        show = repeat_x or row == len(titles)-1
        upper, lower = [], []
        for column, title in enumerate(pair):
            x = left + column*(column_width + gap)
            ax = axes(x, top, height, show and not ratio_height)
            letter = chr(97 + 2*row + column)
            ax.set_title(f'{letter})  {title}', loc='left', fontsize=9.5, pad=6)
            upper.append(ax)
            if ratio_height:
                lower.append(axes(x, top-height, ratio_height, show))
        grid.append(upper)
        if lower:
            grid.append(lower)
    return fig, grid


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
            ax.plot(i + offset, center, marker=marker, ms=3.7, markerfacecolor='none',
                    markeredgecolor=color, markeredgewidth=.8, linestyle='none', zorder=3)
            continue
        ax.hlines(center, i - .5, i + .5, color=color, linewidth=.6)
        ax.errorbar(i + offset, center, yerr=scale * se,
                    color=color, marker=marker, ms=3.3, markeredgewidth=0,
                    linestyle='none', elinewidth=.85, capsize=1.8, capthick=.7, zorder=3)


def save_plot(fig, output, name):
    import matplotlib.pyplot as plt

    try:
        fig.savefig(output / f'{name}.pdf', metadata={'CreationDate': None, 'ModDate': None})
    finally:
        plt.close(fig)


def panel(ax, limits, *, ylabel, labels, unity=False, log=False):
    """Tick both bin edges. Keep the category labels centred and unticked."""
    from matplotlib.ticker import FixedFormatter, FixedLocator, MultipleLocator, NullFormatter

    lo, hi, step = limits
    low, high = ax.dataLim.intervaly
    if low < lo or high > hi:
        raise ValueError(f'Paper scale clips data or uncertainty: {low}, {high}')
    ax.set_ylabel(ylabel, fontsize=9.6, labelpad=4)
    ax.set_ylim(lo, hi)
    if log:
        ax.set_yscale('log')
        ax.set_yticks((.02, .1, 1, 10))
        ax.set_yticklabels(('0.02', '0.1', '1', '10'))
    else:
        pad = (hi-lo)*5 / (ax.get_window_extent().height * 72 / ax.figure.dpi)
        ticks = MultipleLocator(step).tick_values(lo, hi)
        ax.yaxis.set_major_locator(FixedLocator([v for v in ticks if lo+pad < v < hi-pad]))
    if unity:
        ax.axhline(1., color='#737373', lw=.75, ls=(0, (1.4, 3.3)), zorder=0)
    n = len(labels)
    ax.set_xlim(-.5, n-.5)
    ax.xaxis.set_major_locator(FixedLocator([i-.5 for i in range(n+1)]))
    ax.xaxis.set_major_formatter(NullFormatter())
    ax.xaxis.set_minor_locator(FixedLocator(range(n)))
    ax.xaxis.set_minor_formatter(FixedFormatter(labels))


def species_labels(species):
    return tuple('$'+label+'$' for label in species.values())


def activity_labels(classes):
    return ['All' if c == 0 else CLASSES[c].replace('-', '–') for c in classes]


# Integrated and activity views use the same symbols, units and signed counts.
# The last two tuples are (minimum, maximum, tick step) for the two views.
FIELDS = {
    'S': ('Full balance', r'\sum_a Y_{t,a}', 1, (.805, .895, .02), (.77, .93, .04)),
    'epsilon': ('Closure deficit', r'\epsilon_t', 100, (10.5, 19.5, 2), (7, 23, 4)),
    'shown': ('Displayed yield', r'\sum_{\mathrm{disp}}Y_{t,a}', 1, (.23, .54, .05), (.20, .59, .08)),
    'coverage': ('Displayed share', r'\sum_{\mathrm{disp}} b_{t,a}', 100, (26, 64, 10), (24, 68, 10)),
    'baryon': ('Baryonic share', r'\sum_{\mathrm{baryons}} b_{t,a}', 100, (0, 42, 10), (0, 46, 10)),
    'meson': ('Mesonic share', r'\sum_{\mathrm{mesons}} b_{t,a}', 100, (58, 100, 10), (54, 100, 10)),
}
TUNE_RATIOS = {'epsilon': (.83, 1.29, .1), 'coverage': (.82, 1.68, .2), 'baryon': (.15, 10.9, 3)}


def quantity(field, *, activity=False):
    title, symbol, scale, integrated, evolution = FIELDS[field]
    if activity:
        symbol += '^{(m)}'
    label = '$'+symbol+'$' + (' (%)' if scale == 100 else '')
    return title, label, scale, evolution if activity else integrated


def integrated_plot(tables, *, fields):
    rows = {(r['trigger_pdg'], r['tune']): r for r in tables['closure'] if r['class_id'] == 0}
    titles = tuple(FIELDS[f][0] for f in fields)
    fig, grid = publication_panels([titles], 'Trigger species', height=148,
                                   note='Multiplicity integrated')
    for ax, field in zip(grid[0], fields):
        _, label, scale, limits = quantity(field)
        for tune in TUNE_STYLES:
            plot_categories(ax, tune, [rows[t, tune] for t in TRIGGERS], field, scale=scale)
        panel(ax, limits, ylabel=label, labels=TRIGGER_LABELS)
    return fig


def trigger_titles():
    return [[TRIGGER_NAMES[t]+' trigger' for t in pair] for pair in TRIGGER_PAIRS]


def activity_plot(tables, *, field):
    def series(table, trigger, tune):
        by_class = {r['class_id']: r for r in tables[table]
                    if r['trigger_pdg'] == trigger and r['tune'] == tune}
        return [by_class[c] for c in CLASSES_ASC]

    title, label, scale, limits = quantity(field, activity=True)
    compare = field in TUNE_RATIOS
    fig, grid = publication_panels(trigger_titles(), ACTIVITY, height=123 if compare else 140,
                                   ratio_height=63 if compare else 0, note=title)
    labels = activity_labels(CLASSES_ASC)
    for i, pair in enumerate(TRIGGER_PAIRS):
        k = 2*i if compare else i
        for j, trigger in enumerate(pair):
            ax = grid[k][j]
            for tune in TUNE_STYLES:
                plot_categories(ax, tune, series('closure', trigger, tune), field, scale=scale)
            panel(ax, limits, ylabel=label, labels=labels)
            if compare:
                lower = grid[k+1][j]
                for tune in TUNE_STYLES:
                    if tune != 'Monash':
                        plot_categories(lower, tune, series('activity_ratios', trigger, tune), field)
                panel(lower, TUNE_RATIOS[field], unity=True, labels=labels, ylabel='Tune / Monash')
    return fig


def partner_plot(tables):
    partners = {(r['trigger_pdg'], abs(r['os_pdg']), r['tune']): r
                for r in tables['partners'] if r['class_id'] == 0 and r['displayed']}
    fig, grid = publication_panels(trigger_titles(), 'Associate species', height=154,
                                   repeat_x=True, note='Multiplicity integrated')
    for axes, pair in zip(grid, TRIGGER_PAIRS):
        for ax, trigger in zip(axes, pair):
            species = CHARM if trigger in (421, 4122) else BEAUTY
            if trigger == 5122:
                species = BEAUTY_BARYON_PARTNERS
            for tune in TUNE_STYLES:
                rows = [partners[trigger, p, tune] for p in species]
                plot_categories(ax, tune, rows, 'b', scale=100)
            panel(ax, (.011, 48, None), log=True, labels=species_labels(species),
                  ylabel=r'$b_{t,a}$ (%)')
            ax.axvline(2.5 if species is CHARM else 3.5, color='#bcbcbc', lw=.65, zorder=0)
    return fig


def trigger_data(tables):
    rows = {(abs(r['os_meson_pdg']), r['class_id'], r['tune']): r
            for r in tables['ratios'] if r['displayed']}
    if (len(rows) != sum(r['displayed'] for r in tables['ratios']) or
            len(rows) != 12*len(TUNE_STYLES)*(len(CHARM)+len(BEAUTY))):
        raise ValueError('Incomplete or duplicate displayed channel domain')
    return rows


def k_label(field, *, activity=False):
    tag = r'\mathrm{raw}' if field == 'K_raw' else r'\mathrm{corr}'
    if activity:
        tag = '(m),' + tag
    return '$K_a^{' + tag + '}$'


def trigger_plot(tables):
    rows = trigger_data(tables)
    titles = [list(RATIO_TITLES.values()) for _ in RATIOS]
    fig, grid = publication_panels(titles, 'Associate species for the meson trigger', height=142,
                                   note='Multiplicity integrated')
    for axes, field in zip(grid, RATIOS):
        for ax, species in zip(axes, CHANNELS.values()):
            for tune in TUNE_STYLES:
                plot_categories(ax, tune, [rows[p, 0, tune] for p in species], field)
            panel(ax, (.45, 1.55, .25), unity=True, labels=species_labels(species),
                  ylabel=k_label(field))
            ax.axvline(2.5 if species is CHARM else 3.5, color='#bcbcbc', lw=.65, zorder=0)
    return fig


def comparison_axis(ax, limits, label, classes):
    panel(ax, limits, unity=True, labels=activity_labels(classes), ylabel=label)
    # The inclusive sample is not another disjoint percentile class.
    ax.axvline(.5, color='#8f8f8f', lw=.7, zorder=0)
    if classes != SELECTED:
        for i, cls in enumerate(classes):
            if cls in SELECTED[1:]:
                ax.axvspan(i-.5, i+.5, color='#f0f0f0', lw=0, zorder=-1)


def correction_plot(tables):
    rows = {(r['sector'], r['class_id'], r['tune']): r for r in tables['corrections']}
    classes = (0, *CLASSES_ASC)
    fig, grid = publication_panels([tuple(RATIO_TITLES.values())], ACTIVITY, height=164,
                                   note='Closure ratio')
    for ax, sector in zip(grid[0], CHANNELS):
        for tune in TUNE_STYLES:
            plot_categories(ax, tune, [rows[sector, c, tune] for c in classes], 'C')
        comparison_axis(ax, (.97, 1.016, .01), r'$C^{(m)}$', classes)
    return fig


def lambda_plot(tables):
    """A compact comparison at the three specified activity percentiles."""
    rows = trigger_data(tables)
    classes = SELECTED
    titles = [tuple(RATIO_TITLES.values()) for _ in RATIOS]
    fig, grid = publication_panels(titles, ACTIVITY, height=122, short_bins=True,
                                   note=r'$\Lambda$ associates, selected classes')
    for axes, field in zip(grid, RATIOS):
        for ax, pdg in zip(axes, (4122, 5122)):
            for tune in TUNE_STYLES:
                plot_categories(ax, tune, [rows[pdg, c, tune] for c in classes], field)
            comparison_axis(ax, (.8, 1.52, .2), k_label(field, activity=True), classes)
    return fig


def channel_limits(pdg):
    # Fix the scale across both ratio definitions. Keep rare Bc on its own range.
    if pdg == 541:
        return (-.65, 4.4, 1)
    if pdg == 531:
        return (.72, 1.44, .2)
    if pdg < 1000:
        return (.77, 1.16, .1)
    if pdg in (4122, 5122):
        return (.8, 1.52, .2)
    return (.55, 2.15, .5) if pdg in CHARM else (.05, 2.55, .5)


def channel_plot(tables, *, sector, kind):
    rows = trigger_data(tables)
    species = CHANNELS[sector]
    subset = [p for p in species if (p >= 1000) == (kind == 'baryons')]
    classes = (0, *CLASSES_ASC)
    titles = []
    for pdg in subset:
        associate = species[pdg]
        if sector == 'beauty':
            associate = BEAUTY_BARYON_PARTNERS[pdg] + r'\,/\, ' + associate
        titles.append(('$'+associate+'$   raw', '$'+associate+'$   corrected'))
    note = RATIO_TITLES[sector]
    if 541 in subset:
        note += '\nOpen markers have unresolved precision'
    fig, grid = publication_panels(titles, ACTIVITY, height=111, note=note)
    for axes, pdg in zip(grid, subset):
        for ax, field in zip(axes, RATIOS):
            for tune in TUNE_STYLES:
                plot_categories(ax, tune, [rows[pdg, c, tune] for c in classes], field)
            comparison_axis(ax, channel_limits(pdg), k_label(field, activity=True), classes)
    return fig


# Each stem is independently selectable in the common plotting workflow.
PLOTS = {
    'integrated': partial(integrated_plot, fields=('S', 'epsilon')),
    'displayed': partial(integrated_plot, fields=('shown', 'coverage')),
    'composition': partial(integrated_plot, fields=('baryon', 'meson')),
    'baryon-evolution': partial(activity_plot, field='baryon'),
    'trigger-activity': correction_plot,
    'trigger-ratio': trigger_plot,
    'trigger-selected': lambda_plot,
    'closure-evolution': partial(activity_plot, field='S'),
    'deficit-evolution': partial(activity_plot, field='epsilon'),
    'displayed-evolution': partial(activity_plot, field='shown'),
    'coverage-evolution': partial(activity_plot, field='coverage'),
    'meson-evolution': partial(activity_plot, field='meson'),
    'partner-fractions': partner_plot,
    **{f'channels-{sector}-{kind}': partial(channel_plot, sector=sector, kind=kind)
       for sector in CHANNELS for kind in ('mesons', 'baryons')},
}
PAPER_PLOTS = tuple(PLOTS)


def write_plots(tables, output, names=PAPER_PLOTS):
    import matplotlib.pyplot as plt

    with plt.rc_context(PUBLICATION_STYLE):
        for name in names:
            save_plot(PLOTS[name](tables), output, name)
