"""One catalogue for study listings, publication figure pairs and the summary PDF."""
from collections import defaultdict
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import tempfile
import textwrap

from pipeline.files import ROOT, sha as digest, unique_mapping

from pipeline.reduce.balance.observables import class_bounds
from pipeline.analyze.selection import CLASSES, RECIPES, selection
from pipeline.plot.study_views import eta_region, balance_views, projection_views

SCHEMA = 'hadronization_study_figures_v2'
ACCEPTANCE = {
    'both_eta4': 'Trigger and associate |η| ≤ 4',
    'associate_unlimited': 'Trigger |η| ≤ 4, all associate η',
    'both_unlimited': 'All trigger and associate η',
}


def describe(document):
    if 'selection' not in document:
        return ACCEPTANCE[document.get('acceptance', 'both_eta4')]

    cuts = selection(document)
    return f'Trigger {eta_region(cuts.trigger)}, associate {eta_region(cuts.associate)}'


@dataclass
class Page:
    stem: str
    title: str
    profile: int
    tunes: tuple
    reference: str
    document: dict
    panels: list

    def styles(self):
        # Use the complete study order even on filtered and paginated views.
        styles = _styles(self.document['tunes'])
        return {name: styles[name] for name in self.tunes}

    def comparisons(self):
        if self.reference is None:
            return ()
        # Older projections have enough information for differences only.
        if self.profile is None and all('numerator_delete_one' in r
                                        for p in self.panels[self.tunes.index(self.reference)]
                                        for r in p.points.values()):
            return ('difference', 'ratio')
        return ('difference',)

    def metadata(self):
        return dict(stem=self.stem, title=self.title, profile=self.profile,
                    tune=self.tunes[0] if len(self.tunes) == 1 else None,
                    tunes=list(self.tunes), reference=self.reference,
                    comparisons=list(self.comparisons()), events_per_tune=self.document['events_per_tune'],
                    acceptance=describe(self.document), activity=selection(self.document).estimator,
                    panels=[p.title for p in self.panels[0]])


def _subset(requested, available, label):
    if requested is None:
        return available
    if not requested or len(set(requested)) != len(requested):
        raise ValueError('empty or duplicate ' + label)
    unknown = set(requested) - set(available)
    if unknown:
        raise ValueError(f'unknown {label} {sorted(unknown)}')
    return [x for x in available if x in requested]


def _groups(names, record, reference):
    if len(names) > 1:
        anchor = reference if reference is not None else names[0]
        others = [name for name in names if name != anchor]
        for i in range(0, len(others), 3):
            batch = others[i:i+3] + [anchor]
            tag = 'overlay' if len(names) <= 4 else f'overlay-{i//3+1:03d}'
            yield tag, tuple(n for n in names if n in batch)
    for name in names:
        yield f'tune-{record["tunes"].index(name)+1:03d}', (name,)


def catalogue(directory, record, *, tunes=None, profiles=None, pages=None, reference=None, summary=False):
    """Apply tune/profile filters before resolving exact, manifest-ordinal page stems."""
    names = _subset(tunes, record['tunes'], 'tune')
    if reference is not None and (reference not in names or len(names) < 2):
        raise ValueError('choose a reference among at least two selected tunes')
    if reference is None and record.get('reference') in names:
        reference = record['reference']
    sources = _subset(profiles, record['profiles'], 'profile')
    if profiles is None and 'projections.json' in record['files']:
        sources = [*sources, None]
    if pages is not None and (not pages or len(set(pages)) != len(pages)):
        raise ValueError('empty or duplicate page')
    seen = set()
    for profile in sources:
        prefix = '' if profile is None else f'profile-{profile}-'
        if pages and not any(p.startswith(prefix) and (profile is not None or not p.startswith('profile-'))
                             for p in pages):
            continue
        path = Path(directory)/('projections.json' if profile is None else f'balance-{profile}.json')
        if 'schema' in record:
            from pipeline.study import read_member
            document = read_member(path, record, profile)
        else:
            document = json.loads(path.read_bytes(), object_pairs_hook=unique_mapping)
        views = {}
        for tune in names:
            items = (projection_views(document, document['tunes'][tune]) if profile is None
                     else balance_views(document, tune))
            views[tune] = {}
            for slug, title, panels in items:
                if slug in views[tune]:
                    raise ValueError(f'duplicate study figure name {slug}')
                views[tune][slug] = title, panels
        for tag, group in _groups(names, record, reference):
            overlay = len(group) > 1
            for slug, (title, panels) in views[group[0]].items():
                if slug == 'overview' and not overlay:
                    continue
                stem = prefix + tag + '-' + slug
                if pages is not None and stem not in pages:
                    continue
                if summary:
                    if profile is None:
                        if overlay or not slug.startswith('projections-'):
                            continue
                    elif slug != ('overview' if overlay else 'a-full-balance'):
                        continue
                aligned = [views[tune][slug][1] for tune in group]
                if any([(p.table, p.title, p.axis, p.labels) for p in other] !=
                       [(p.table, p.title, p.axis, p.labels) for p in panels] for other in aligned[1:]):
                    raise ValueError(f'inconsistent panel domain for {stem}')
                seen.add(stem)
                yield Page(stem, title, profile, group, reference if overlay else None, document, aligned)
    if pages and set(pages) != seen:
        raise ValueError(f'unknown page for this selection {sorted(set(pages)-seen)}. '
                         'Use plot list --results STUDY --sha256 SHA with the same filters')
    if not seen:
        raise ValueError('no study pages selected')


def contrast(a, b, *, projection=False, ratio=False, table=None):
    """Use the same independent-tune operations and denominator screens as the CSVs."""
    if not projection or (not ratio and ('delete_one' not in a or 'delete_one' not in b)):
        from pipeline.reduce.balance.compare import _difference
        # Compact summaries may carry only centers and SEs. Never pair tune blocks.
        if projection:
            from pipeline.reduce.balance.estimator import with_support
            a, b = with_support(a), with_support(b)
        defaults = dict(uncertainty_status='UNKNOWN', reasons='', support_status='')
        return _difference({**defaults, **a}, {**defaults, **b})
    from pipeline.reduce.balance import estimator, projection_compare
    operation = estimator.ratio if ratio else estimator.difference
    center, se, status, reasons = projection_compare.contrast(table, a, b, operation)
    state = 'AVAILABLE'
    if 'DENOMINATOR_STATISTICALLY_UNRESOLVED' in reasons.split('|'):
        state = 'UNSTABLE_DENOMINATOR'
    elif not status.startswith('AVAILABLE'):
        state = next((r['center_status'] for r in (a, b) if r['center_status'] != 'AVAILABLE'), state)
    return dict(center=center, standard_error=se, center_status=state, reasons=reasons,
                uncertainty_status=status, support_status=a['support_status'],
                reference_support_status=b['support_status'])


def _aligned(page, index):
    """Only a multiplicity histogram has implicit numerical zeros beyond its last bin."""
    panels = [row[index] for row in page.panels]
    points = [p.points for p in panels]
    if panels[0].table == 'multiplicity' and len({len(pts) for pts in points}) > 1:
        from pipeline.reduce.balance.projections import estimate, complements, ZERO
        bins = sorted(set().union(*points))
        points = []
        for name, panel in zip(page.tunes, panels):
            blocks = page.document['tunes'][name]['block_events']
            reasons = ['UNEQUAL_OR_EMPTY_BLOCKS'] if len(set(blocks)) != 1 else []
            zero = estimate(complements(ZERO), complements(blocks), 0, reasons)
            points.append({x: panel.points.get(x, zero) for x in bins})
    if any(p.keys() != points[0].keys() for p in points):
        raise ValueError(f'inconsistent point domain for {page.stem}')
    return points


def point_style(row):
    if row['center'] is None:
        return 'missing'
    if any(row.get(k) in ('ABSENT', 'ZERO_SUPPORT') for k in ('support_status', 'reference_support_status')):
        return 'absent'
    if row['center_status'] != 'AVAILABLE':
        return 'flagged'
    if not row['standard_error']:
        return 'open'
    return 'resolved'


def draw(ax, points, style, offset, *, dense=False, track=0):
    color, marker = style
    groups = defaultdict(list)
    for x, row in points:
        groups[point_style(row)].append((x+offset, row['center'], row['standard_error']))
    for status, values in groups.items():
        xs, ys, errors = zip(*values)
        if status == 'missing':
            ax.plot(xs, [.035+.045*track]*len(xs), '|', color=color,
                    transform=ax.get_xaxis_transform(), ms=3 if dense else 4)
            continue
        resolved = status == 'resolved'
        shape = {'absent': 'x', 'flagged': 'D'}.get(status, marker)
        ax.errorbar(xs, ys, yerr=errors if resolved else None, color=color, ls='none',
                    marker=shape, ms=2.2 if dense else 3.4, markeredgewidth=.65,
                    markerfacecolor=color if resolved else 'none', elinewidth=.8,
                    capsize=0 if dense else 1.7, zorder=3 if resolved else 4)


def _classes(page):
    labels = ['All']
    fixed = page.document.get('fixed_nch') is not None
    edges = page.document['tunes'][page.tunes[0]]['thresholds'][0]
    for i in range(1, len(CLASSES)):
        lo, hi = class_bounds(edges, i)
        bounds = f'≥{lo}' if hi is None else 'empty' if hi < lo else str(lo) if lo == hi else f'{lo}–{hi}'
        labels.append(bounds if fixed else CLASSES[i] if len(page.tunes) > 1 else f'{CLASSES[i]}\n{bounds}')
    title = 'Charged-primary count' if fixed else 'Tune-local percentile (%)'
    if not fixed and len(page.tunes) == 1:
        title += ' / count'
    return [labels[0], *labels[:0:-1]], title


def _plot_panel(page, index, axes, styles):
    panel = page.panels[0][index]
    series = _aligned(page, index)
    activity = panel.table == 'baryon_meson' or (panel.table is None and not panel.labels)
    labels, xlabel = _classes(page) if activity else (panel.labels, panel.axis)
    axes[0].set_title(f'{chr(97+index)})  {panel.title}', loc='left', fontsize=8.7, pad=6)
    for level, ax in enumerate(axes):
        guide = (panel.guide, 0, 1)[level]
        if guide is not None:
            ax.axhline(guide, color='#888888', lw=.65, ls=(0, (1, 3)), zorder=0)
        defined = False
        for j, (name, points) in enumerate(zip(page.tunes, series)):
            if level and name == page.reference:
                continue
            if level:
                ref = series[page.tunes.index(page.reference)]
                points = {x: contrast(row, ref[x], projection=page.profile is None,
                                      ratio=level == 2, table=panel.table) for x, row in points.items()}
            defined |= any(row['center'] is not None for row in points.values())
            offset = (j - (len(series)-1)/2)*.72/len(series) if labels else 0
            draw(ax, ((len(CLASSES)-x if activity and x else x, r) for x, r in points.items()),
                 styles[name], offset, dense=not labels, track=0 if labels else j)
        if not defined:
            ax.text(.5, .64, 'No defined estimates', ha='center', transform=ax.transAxes,
                    fontsize=7.6, color='#555555')
        ax.tick_params(direction='in', top=True, right=True, width=.65, labelsize=7.4,
                       labelbottom=ax is axes[-1])
        ax.set_ylabel((panel.ylabel, 'Tune − ref.', 'Tune / ref.')[level], fontsize=8)
        ax.margins(y=.13)
        if labels:
            ax.set_xlim(-.5, len(labels)-.5)
            ax.set_xticks(range(len(labels)))
        if panel.axis == 'pT (GeV/c)':
            from matplotlib.ticker import FuncFormatter
            ax.set_xscale('log')
            ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f'{x:g}'))
    if labels:
        axes[-1].set_xticklabels(labels, rotation=90, ha='center')
    if panel.tails and len(page.tunes) == 1:
        xlabel += '\n' + '   ·   '.join(panel.tails)
    axes[-1].set_xlabel(xlabel, fontsize=8)


def _styles(tunes):
    from colorsys import hsv_to_rgb
    from pipeline.plot.style import LABELS as ALIASES, TUNE_STYLES
    palette = [v[:2] for v in TUNE_STYLES.values()] + [('#00866a', 'v')]
    styles = {name: TUNE_STYLES[ALIASES[name]][:2] for name in tunes if name in ALIASES}
    unused = [style for style in palette if style not in styles.values()]
    for name in tunes:
        if name in styles:
            continue
        if unused:
            styles[name] = unused.pop(0)
        else:
            # Spread additional variants around the colour wheel in study order.
            i = len(styles) - len(palette)
            rgb = hsv_to_rgb((.78 + .618034 * i) % 1, .78, .68)
            color = '#' + ''.join(f'{round(255*c):02x}' for c in rgb)
            styles[name] = color, 'p<>h'[i % 4]
    return styles


def figure(page):
    """Use the paper width and markers with the actual sample and selection caption."""
    from matplotlib import rcParams
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    styles = page.styles()
    labels = [name + (' (ref.)' if name == page.reference else '') for name in page.tunes]
    cols = min(len(labels), max(1, 80//(max(map(len, labels))+4)))
    wrapped = [textwrap.fill(label, width=80//cols-4) for label in labels]
    if 'text.parse_math' not in rcParams:
        wrapped = [s.replace('$', r'\$') for s in wrapped]
    lines = ((len(labels)+cols-1)//cols) * max(s.count('\n')+1 for s in wrapped)
    caption = (f'{page.document["events_per_tune"]:,} events per tune   ·   {describe(page.document)}'
               f'   ·   Charged activity {eta_region(selection(page.document).activity)}')
    caption = textwrap.fill(caption, width=108)
    extra = .16*caption.count('\n')
    head = .92 + .17*lines + extra
    count = len(page.panels[0])
    rows = (count+1)//2
    width = 18 / 2.54
    heights = [1.7] + [.98]*len(page.comparisons())
    h = sum(heights)
    height = head + rows*(h+.95)+.23
    fig = Figure(figsize=(width, height))
    heading = page.title if page.profile is None else f'Profile {page.profile} · {page.title}'
    fig.text(.055, 1-.075/height, heading, fontsize=10, weight='bold', va='top')
    scope = ('Angular sums · 42 charm, 59 beauty partners' if page.profile is None else
             'Full balance · 61 charm, 59 beauty partners')
    for y, line in ((.29, caption), (.46+extra, scope+'   ·   Charged primaries exclude heavy flavour, pT > 0.15 GeV/c')):
        fig.text(.055, 1-y/height, line, fontsize=7.6, va='top')
    handles = [Line2D([], [], color=styles[t][0], marker=styles[t][1], markersize=3.6, ls='none', label=s)
               for t, s in zip(page.tunes, wrapped)]
    fig.legend(handles=handles, labels=wrapped, loc='upper left', bbox_to_anchor=(.045, 1-(.56+extra)/height),
               ncol=cols, handlelength=1, handletextpad=.35, columnspacing=1.15, frameon=False, fontsize=8.3)
    grid = fig.add_gridspec(rows, min(2, count), left=.106, right=.973, bottom=1.18/height,
                            top=1-head/height, hspace=.95/h, wspace=.36)
    for index in range(count):
        sub = grid[index].subgridspec(len(heights), 1, height_ratios=heights, hspace=0)
        axes = [fig.add_subplot(sub[i]) for i in range(len(heights))]
        _plot_panel(page, index, axes, styles)
    fig.text(.055, .08/height, 'Filled ± 1 SE   ·   Open = withheld or zero spread   ·   Diamond = flagged'
             '   ·   × absent support   ·   Foot tick = undefined', fontsize=7.6)
    return fig


def renderer():
    import matplotlib
    from pipeline.plot.style import PUBLICATION_STYLE, TUNE_STYLES
    paths = ['config/plot.json', 'config/heavy-catalog.json', *(f'config/{name}' for name in RECIPES),
             'pipeline/reduce/projection.py', 'pipeline/reduce/baryon_meson_comparison.py',
             'pipeline/plot/style.py', 'pipeline/plot/images.py', 'pipeline/plot/files.py',
             'pipeline/plot/study.py', 'pipeline/plot/study_views.py', 'pipeline/analyze/selection.py',
             *(f'pipeline/reduce/balance/{name}.py' for name in ('compare', 'controls',
                'projection_compare', 'projections', 'estimator', 'sample', 'observables', 'analysis', 'catalog'))]
    style = {key: matplotlib.rcParams[key] for key in (*PUBLICATION_STYLE, 'text.parse_math')
             if key in matplotlib.rcParams}
    return dict(matplotlib=matplotlib.__version__, style=style, tune_styles=TUNE_STYLES,
                sources={path: digest(ROOT/path) for path in paths})


def verify_figures(output, pin, study_sha256=None):
    """Verify the pinned receipt and exact image inventory, independently of today's renderer."""
    from pipeline.plot import images
    from pipeline.study import read
    root = Path(output)
    if root.is_symlink():
        raise ValueError('invalid figure directory')
    if (root/'figures').is_dir():
        root = root/'figures'
        if root.is_symlink():
            raise ValueError('invalid figure directory')
    record = read(root/'manifest.json', pin)
    if (record['schema'] != SCHEMA or record['state'] != 'COMPLETE' or
            record['image_layout'] != images.IMAGE_LAYOUT or not record['image_pairs'] or
            not re.fullmatch('[a-f0-9]{64}', record['study_sha256']) or
            (study_sha256 is not None and study_sha256 != record['study_sha256'])):
        raise ValueError('invalid figure receipt or different study')
    images.verify_png_export(record['png_export'])
    sources = record['renderer']['sources']
    # v2 receipts from the previous layout still bind the original source path.
    renderers = {'pipeline/plot/study.py', 'pipeline/epjc/study_plot.py'}
    required = {'pipeline/plot/style.py', 'config/plot.json'}
    if (not isinstance(sources, dict) or not required <= sources.keys() or
            len(renderers.intersection(sources)) != 1 or
            not all(re.fullmatch('[a-f0-9]{64}', value) for value in sources.values())):
        raise ValueError('invalid renderer provenance')
    expected = {'manifest.json', *images.IMAGE_LAYOUT.values()}
    if any((root/folder).is_symlink() for folder in images.IMAGE_LAYOUT.values()):
        raise ValueError('invalid image directory')
    for pair in record['image_pairs']:
        stem = pair['stem']
        tunes = pair['tunes']
        if (not re.fullmatch('[a-z0-9-]+', stem) or not tunes or len(tunes) != len(set(tunes))
                or pair['tune'] != (tunes[0] if len(tunes) == 1 else None)
                or (pair['reference'] is not None and (pair['reference'] not in tunes or len(tunes) < 2))):
            raise ValueError('invalid page identity')
        for ext, folder in images.IMAGE_LAYOUT.items():
            member = f'{folder}/{stem}.{ext}'
            path = root/member
            if (pair[ext] != member or member in expected or path.is_symlink() or not path.is_file()
                    or digest(path) != pair[ext+'_sha256']):
                raise ValueError('invalid or changed figure ' + member)
            expected.add(member)
    if {p.relative_to(root).as_posix() for p in root.rglob('*')} != expected:
        raise ValueError('unexpected figure members')
    return record


def render_figures(staged, selected, study_sha256):
    from pipeline.plot import images
    root = staged/'figures'
    for folder in images.IMAGE_LAYOUT.values():
        (root/folder).mkdir(parents=True)
    pairs = []
    manifest = dict(schema=SCHEMA, state='COMPLETE', renderer=renderer(), study_sha256=study_sha256,
                    image_layout=images.IMAGE_LAYOUT, image_pairs=pairs,
                    png_export=images.png_export_runtime(images.pdf_export_runtime()))
    for page in selected:
        pdf = Path('pdfs')/(page.stem+'.pdf')
        png = Path('pngs')/(page.stem+'.png')
        fig = figure(page)
        fig.savefig(root/pdf, metadata={'CreationDate': None, 'ModDate': None})
        fig.clear()
        images.verify_pdf_fonts(root/pdf)
        images.rasterize_pdf(root/pdf, root/png)
        pairs.append(dict(page.metadata(), tune_styles=page.styles(), pdf=pdf.as_posix(), png=png.as_posix(),
                          pdf_sha256=digest(root/pdf), png_sha256=digest(root/png)))
    path = root/'manifest.json'
    path.write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    pin = digest(path)
    verify_figures(staged, pin, study_sha256)
    return pin


def render(directory, record, output, *, study_sha256=None, pages=None, tunes=None, profiles=None,
           reference=None, all_pages=False):
    from matplotlib import rc_context, rcParams
    from matplotlib.backends.backend_pdf import PdfPages
    from pipeline.plot.style import PUBLICATION_STYLE

    directory, output = Path(directory), Path(output)
    pdf = output.suffix.lower() == '.pdf'
    if output.exists() or output.is_symlink() or directory.resolve() in output.resolve().parents:
        target = 'PDF' if pdf else 'figure directory'
        raise ValueError(f'Choose a new {target} outside the verified study directory')
    summary = pdf and pages is None and not all_pages
    selected = catalogue(directory, record, pages=pages, tunes=tunes, profiles=profiles,
                         reference=reference, summary=summary)
    style = dict(PUBLICATION_STYLE)
    if 'text.parse_math' in rcParams:
        style['text.parse_math'] = False
    with rc_context(style), tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        if pdf:
            staged = Path(tmp)/'study.pdf'
            with PdfPages(staged, metadata={'CreationDate': None, 'ModDate': None}) as document:
                for page in selected:
                    fig = figure(page)
                    document.savefig(fig)
                    fig.clear()
            os.link(staged, output)
            return None
        pin = render_figures(Path(tmp), selected, study_sha256 or digest(directory/'manifest.json'))
        output.mkdir()
        try:
            (Path(tmp)/'figures').rename(output/'figures')
        except OSError:
            if not any(output.iterdir()):
                output.rmdir()
            raise
        return pin
