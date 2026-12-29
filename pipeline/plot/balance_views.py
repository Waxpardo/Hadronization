"""Paper panels for closure, displayed channels, composition and trigger ratios."""
from functools import partial

from pipeline.plot.style import PUBLICATION_STYLE, TUNE_STYLES
from pipeline.reduce.balance.observables import TRIGGERS
from pipeline.analyze.selection import CLASSES
from pipeline.reduce.balance.tables import COMPARISON_CLASSES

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


def publication_panels(titles, xlabel, *, height, ratio_height=0, note='', short_bins=False,
                       trigger_title='', top_space=0, distinct_x=(), bottom_rows=()):
    """Join equal scales. Separate category sets use the two outer x edges."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.ticker import AutoMinorLocator

    activity = xlabel == ACTIVITY
    columns = len(titles[0])
    single = columns == 1
    paired = bool(trigger_title)
    width = (9 if single else 18) * 72 / 2.54
    left, right = 51, 51 if paired else 10
    column_width = (width - left - right) / columns
    header = 72 if single else (55 if activity else 40)
    if paired:
        header = 24
    if distinct_x:
        header += 23
    footer = 54 if activity and not short_bins else 39
    row_height = height + ratio_height
    total = header + top_space + len(titles)*row_height + footer
    fig = plt.figure(figsize=(width/72, total/72))
    caption = r'PYTHIA-8.317, pp at $\sqrt{s}=13.6$ TeV'
    caption += ('\n' r'Hard $\mathrm{c\bar{c}}$, $\mathrm{b\bar{b}}$; '
                r'$\hat{p}_{\mathrm{T}}\geq 2$ GeV/$c$; $|\eta|\leq 4$')
    if activity:
        caption += '\n' + r'$N_{\mathrm{ch}}$: charged primaries, $p_{\mathrm{T}}>0.15$ GeV/$c$; $|\eta|\leq 4$'
    if single:
        caption += '\n' + note
    info_x, info_y, key_x = left, 5, width-right
    if paired:
        fig.text(.5, 1-5/total, trigger_title, ha='center', va='top', fontsize=11)
        # The longer activity selection needs the full width below the letters.
        info_x += 7 if activity else 22
        info_y = header + (28 if activity else 7)
        key_x -= 7
    fig.text(.5 if single else info_x/width, 1-info_y/total, caption, va='top',
             ha='center' if single else 'left', fontsize=8 if paired else 8.4, linespacing=1.24)
    key = [Line2D([], [], color=color, marker=marker, markersize=4, markeredgewidth=0,
                  linewidth=.7, label=tune)
           for tune, (color, marker, _) in TUNE_STYLES.items()]
    center = (left+width-right)/(2*width)
    corner = (.5, 1-54/total) if single else (key_x/width, 1-info_y/total)
    fig.legend(handles=key, loc='upper center' if single else 'upper right', bbox_to_anchor=corner,
               ncol=3, borderaxespad=0, borderpad=0, handlelength=1.4,
               handletextpad=.4, columnspacing=1.3, frameon=False, fontsize=9.2)
    if note and not single:
        fig.text(key_x/width, 1-(info_y+16)/total, note, ha='right', va='top', fontsize=8.2)
    fig.text(center, 4/total, xlabel, ha='center', fontsize=10, va='bottom')

    grid = []

    def axes(column, top, size, row_axes, show_bottom, *, sharex=None):
        x = left + column*column_width
        independent = column in distinct_x
        top_labels = independent and not grid
        ax = fig.add_axes([x/width, (top-size)/total, column_width/width, size/total],
                          sharex=sharex, sharey=row_axes[0] if column else None)
        ax.tick_params(which='both', top=True, right=True, direction='in', width=.65)
        ax.tick_params(axis='y', which='major', length=4, pad=3, labelsize=8.5,
                       labelleft=column == 0, labelright=column == 1 and paired)
        ax.tick_params(axis='y', which='minor', length=2.3)
        if column:
            ax.yaxis.set_label_position('right')
            ax.yaxis.label.set_visible(paired)
        # Anchor to the spine, independent of each row's tick-label widths.
        offset = 34 / column_width
        ax.yaxis.set_label_coords(1+offset if column else -offset, .5)
        ax.yaxis.set_minor_locator(AutoMinorLocator(4))
        ax.tick_params(axis='x', which='major', length=3.5, labelbottom=False,
                       top=not independent or top_labels, bottom=not independent or show_bottom)
        ax.tick_params(axis='x', which='minor', length=0, labelbottom=show_bottom,
                       labeltop=top_labels, pad=5, labelsize=8.6 if activity else 10,
                       labelrotation=90 if activity and not short_bins else 0)
        row_axes.append(ax)
        return ax

    top = total - header
    for row, names in enumerate(titles):
        size = height + (top_space if row == 0 else 0)
        show = row == len(titles)-1
        bottom = row in bottom_rows
        upper, lower = [], []
        for column, title in enumerate(names):
            shared = grid[0][column] if row and column not in distinct_x else None
            ax = axes(column, top, size, upper, show and not ratio_height, sharex=shared)
            letter = chr(97 + columns*row + column)
            text = title if single and len(titles) == 1 else f'{letter})  {title}'.rstrip()
            y = 7/size if bottom else 1-7/size
            ax.text(7/column_width, y, text, transform=ax.transAxes, fontsize=9.5,
                    va='bottom' if bottom else 'top')
            if ratio_height:
                axes(column, top-size, ratio_height, lower, show, sharex=ax)
        grid.append(upper)
        if lower:
            grid.append(lower)
        top -= size + ratio_height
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
    ax.set_ylabel(ylabel, fontsize=9.6, ha='center', va='center')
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
    'S': ('Full balance', r'\sum_a Y_{t,a}', 100, (80.5, 89.5, 2), (77, 93, 4)),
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
    titles = [(FIELDS[f][0],) for f in fields]
    fig, grid = publication_panels(titles, 'Trigger species', height=146,
                                   bottom_rows=(1,) if 'meson' in fields else (),
                                   note='Multiplicity integrated')
    for (ax,), field in zip(grid, fields):
        _, label, scale, limits = quantity(field)
        for tune in TUNE_STYLES:
            plot_categories(ax, tune, [rows[t, tune] for t in TRIGGERS], field, scale=scale)
        panel(ax, limits, ylabel=label, labels=TRIGGER_LABELS)
    return fig


def trigger_titles():
    return [[TRIGGER_NAMES[t]+' Trigger' for t in pair] for pair in TRIGGER_PAIRS]


def activity_plot(tables, *, field):
    def series(table, trigger, tune):
        by_class = {r['class_id']: r for r in tables[table]
                    if r['trigger_pdg'] == trigger and r['tune'] == tune}
        return [by_class[c] for c in CLASSES_ASC]

    title, label, scale, limits = quantity(field, activity=True)
    compare = field in TUNE_RATIOS
    fig, grid = publication_panels(trigger_titles(), ACTIVITY, height=123 if compare else 140,
                                   ratio_height=76 if compare else 0, note=title,
                                   bottom_rows=(0, 1) if field in ('meson', 'epsilon') else ())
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
                                   distinct_x=(1,), note='Multiplicity integrated')
    for axes, pair in zip(grid, TRIGGER_PAIRS):
        for ax, trigger in zip(axes, pair):
            species = CHARM if trigger in (421, 4122) else BEAUTY
            if trigger == 5122:
                species = BEAUTY_BARYON_PARTNERS
            for tune in TUNE_STYLES:
                rows = [partners[trigger, p, tune] for p in species]
                plot_categories(ax, tune, rows, 'b', scale=100)
            panel(ax, (.011, 110, None), log=True, labels=species_labels(species),
                  ylabel=r'$b_{t,a}$ (%)')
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


def trigger_plot(tables, *, sector, selected=False):
    """Compare both K definitions for one flavour on matching scales."""
    rows = trigger_data(tables)
    title = RATIO_TITLES[sector]
    if selected:
        pdg = 4122 if sector == 'charm' else 5122
        bins = [(pdg, c) for c in SELECTED]
        labels = activity_labels(SELECTED)
        limits = (.8, 1.7, .2)
        xlabel = ACTIVITY
        note = r'$\Lambda$ associates, selected classes'
    else:
        species = CHANNELS[sector]
        bins = [(p, 0) for p in species]
        labels = species_labels(species)
        limits = (.45, 1.7, .25)
        xlabel = 'Associate species for the meson trigger'
        note = 'Multiplicity integrated'

    fig, grid = publication_panels([('', '')], xlabel, height=185 if selected else 168,
                                   trigger_title=title,
                                   short_bins=selected, note=note)
    for ax, field in zip(grid[0], RATIOS):
        for tune in TUNE_STYLES:
            plot_categories(ax, tune, [rows[p, c, tune] for p, c in bins], field)
        panel(ax, limits, unity=True, labels=labels, ylabel=k_label(field, activity=selected))
    return fig


def corrected_value(row):
    """Report two significant digits in the SE and round the estimate to match."""
    from math import floor, log10

    value, error = row['K_corrected'], row['K_corrected_se']
    if value is None:
        return 'undefined'
    if error is None:
        return f'{value:.4f} (no SE)'
    if error == 0:
        return f'{value:.4f} (zero spread)'
    places = max(0, 1 - floor(log10(float(f'{error:.2g}'))))
    return f'{value:.{places}f} ± {error:.{places}f}'


def trigger_table(tables, *, sector):
    """Pooled, closure-normalised ratios in the same order as the trigger plots."""
    import matplotlib.pyplot as plt

    rows = trigger_data(tables)
    labels = CHANNELS[sector]
    beauty = sector == 'beauty'
    height = 85 + len(labels) * 20
    fig = plt.figure(figsize=(18 / 2.54, height / 72))
    ax = fig.add_axes([.03, 0, .94, 1], xlim=(0, 1), ylim=(height, 0))
    ax.axis('off')

    def text(x, y, label, size=10, align='center'):
        ax.text(x, y, label, fontsize=size, ha=align, va='center')

    text(0, 13, r'$\widetilde K_a$     ' + RATIO_TITLES[sector], 11, 'left')
    text(1, 13, r'PYTHIA-8.317, pp at $\sqrt{s}=13.6$ TeV', 9, 'right')
    text(0, 30, 'Multiplicity integrated', 9, 'left')
    text(1, 30, r'Hard $\mathrm{c\bar{c}}$, $\mathrm{b\bar{b}}$; '
         r'$\hat p_{\mathrm{T}}\geq 2$ GeV/$c$; $|\eta|\leq 4$', 9, 'right')
    ax.hlines([42, height-24], 0, 1, colors='black', linewidth=.85)
    ax.hlines(63, 0, 1, colors='black', linewidth=.5)
    if beauty:
        text(.075, 52, r'$a(\Lambda_{\mathrm{b}}^0)$')
        text(.225, 52, r'$a(\mathrm{B}^+)$')
    else:
        text(.15, 52, 'Associate')
    columns = (.41, .645, .88)
    for x, (tune, (color, marker, _)) in zip(columns, TUNE_STYLES.items()):
        ax.plot(x-.048, 52, marker=marker, color=color, ms=5, mew=0)
        text(x+.015, 52, tune)
    for i, (pdg, name) in enumerate(labels.items()):
        y = 72 + i*20
        if beauty:
            text(.075, y, '$' + BEAUTY_BARYON_PARTNERS[pdg] + '$')
        text(.225 if beauty else .15, y, '$' + name + '$')
        for x, tune in zip(columns, TUNE_STYLES):
            text(x, y, corrected_value(rows[pdg, 0, tune]))
    text(0, height-11, 'Dimensionless, ± 1 statistical standard error (10-block jackknife)', 8.5, 'left')
    return fig


def correction_plot(tables):
    rows = {(r['sector'], r['class_id'], r['tune']): r for r in tables['corrections']}
    classes = (0, *CLASSES_ASC)
    fig, grid = publication_panels([tuple(RATIO_TITLES.values())], ACTIVITY, height=164,
                                   note='Closure ratio')
    for ax, sector in zip(grid[0], CHANNELS):
        for tune in TUNE_STYLES:
            plot_categories(ax, tune, [rows[sector, c, tune] for c in classes], 'C')
        panel(ax, (.97, 1.021, .01), unity=True, labels=activity_labels(classes),
              ylabel=r'$C^{(m)}$')
    return fig


def channel_limits(pdg):
    # Fix the scale across both ratio definitions. Keep rare Bc on its own range.
    if pdg == 541:
        return (-.65, 4.4, 1)
    if pdg == 531:
        return (.72, 1.60, .2)
    if pdg < 1000:
        return (.77, 1.24, .1)
    if pdg == 5122:
        return (.8, 1.68, .2)
    if pdg == 4122:
        return (.8, 1.52, .2)
    return (.55, 2.15, .5) if pdg in CHARM else (.05, 3.05, .5)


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
        titles.append((f'${associate}$',) * 2)
    note = 'Open markers have unresolved precision' if 541 in subset else ''
    height, top_space = 123, 40
    fig, grid = publication_panels(titles, ACTIVITY, height=height, top_space=top_space,
                                   note=note, trigger_title=RATIO_TITLES[sector])
    for axes, pdg in zip(grid, subset):
        lo, hi, step = channel_limits(pdg)
        if pdg == subset[0]:
            # Keep the same points per unit of K below the in-panel keys.
            hi += (hi-lo)*top_space/height
        for ax, field in zip(axes, RATIOS):
            for tune in TUNE_STYLES:
                plot_categories(ax, tune, [rows[pdg, c, tune] for c in classes], field)
            panel(ax, (lo, hi, step), unity=True, labels=activity_labels(classes),
                  ylabel=k_label(field, activity=True))
    return fig


# Each stem is independently selectable in the common plotting workflow.
PLOTS = {
    'integrated': partial(integrated_plot, fields=('S', 'epsilon')),
    'displayed': partial(integrated_plot, fields=('shown',)),
    'coverage': partial(integrated_plot, fields=('coverage',)),
    'composition': partial(integrated_plot, fields=('baryon', 'meson')),
    'baryon-evolution': partial(activity_plot, field='baryon'),
    'trigger-activity': correction_plot,
    **{f'trigger-ratio-{sector}': partial(trigger_plot, sector=sector) for sector in CHANNELS},
    **{f'trigger-selected-{sector}': partial(trigger_plot, sector=sector, selected=True)
       for sector in CHANNELS},
    'closure-evolution': partial(activity_plot, field='S'),
    'deficit-evolution': partial(activity_plot, field='epsilon'),
    'displayed-evolution': partial(activity_plot, field='shown'),
    'coverage-evolution': partial(activity_plot, field='coverage'),
    'meson-evolution': partial(activity_plot, field='meson'),
    'partner-fractions': partner_plot,
    **{f'channels-{sector}-{kind}': partial(channel_plot, sector=sector, kind=kind)
       for sector in CHANNELS for kind in ('mesons', 'baryons')},
    **{f'trigger-table-{sector}': partial(trigger_table, sector=sector) for sector in CHANNELS},
}
BALANCE_PLOTS = tuple(PLOTS)


def write_plots(tables, output, names=BALANCE_PLOTS):
    import matplotlib.pyplot as plt

    with plt.rc_context(PUBLICATION_STYLE):
        for name in names:
            save_plot(PLOTS[name](tables), output, name)
