"""Addressable views of saved study estimates. No plotting dependencies."""
from collections import defaultdict
from dataclasses import dataclass, field

from pipeline.reduce.balance.compare import Identity, validated_estimates
from pipeline.reduce.balance.observables import SECTORS, V1_GROUPS, hadron_kind
from pipeline.analyze.selection import selection

METRICS = (
    ('a-full-balance', 'Full integrated balance', 'total', 'Integrated balance S', 1),
    ('a-closure-deficit', 'Closure deficit', 'epsilon', 'Closure deficit ε', 0),
    ('b-displayed-sum', 'Balance in displayed channels', 'displayed_sum', 'Displayed yield / trigger', None),
    ('b-displayed-fraction', 'Fraction of the full balance in displayed channels',
     'displayed_fraction', 'Displayed fraction', None),
    ('c-baryon-fraction', 'Integrated baryonic fraction', 'baryon_fraction', 'Baryonic fraction', None),
    ('c-meson-fraction', 'Integrated mesonic fraction', 'meson_fraction', 'Mesonic fraction', None),
)
RATIO_PLOTS = {
    'K_raw': ('raw', 'Raw trigger ratios'),
    'K_corrected': ('corrected', 'Closure-corrected trigger ratios'),
}


@dataclass
class Panel:
    title: str
    ylabel: str
    axis: str = 'activity'
    guide: float = None
    points: dict = field(default_factory=dict)
    labels: tuple = ()
    tails: list = field(default_factory=list)
    table: str = None


def eta_region(window):
    if window in ('all', None):
        return 'all η'
    if isinstance(window, tuple):
        low, high = (str(x).removesuffix('.0') for x in window)
        return f'|η| ≤ {high}' if window[0] == -window[1] else f'{low} ≤ η ≤ {high}'
    return f'|η| ≤ {window}'


def categories(title, label, points, guide=None):
    labels = sorted(points, key=abs)
    return Panel(title, label, 'Associate PDG', guide,
                 {i: points[p] for i, p in enumerate(labels)}, tuple(map(str, labels)))


def _points(document, tune, displayed):
    data = document['tunes'][tune]
    if 'schema' in document:
        for _, key, value in validated_estimates(dict(document, tunes={tune: data})):
            yield key, value
        return

    # Compact legacy summaries contain only plotted fields and no full domain.
    for row in data['observables']:
        for name, metric in V1_GROUPS.items():
            if name in row:
                key = Identity(metric.table, name, row['class_id'], row.get('sector', ''), row['trigger_pdg'])
                yield key, row[name]
    for row in data.get('charge_weighted_sum', ()):
        yield Identity('A', 'charge_weighted_sum', row['class_id'], '', row['trigger_pdg']), row['total']
    support = {}
    for row in data.get('partners', ()):
        t, p, c = row['trigger_pdg'], row['associate_pdg'], row['class_id']
        support[t, p, c] = row['support_status']
        if p in displayed[t]:
            yield Identity('C', 'fraction', c, '', t, p), dict(row['fraction'], support_status=support[t, p, c])
    for row in data.get('corrections', ()):
        sector = row['sector']
        yield Identity('D', 'C', row['class_id'], sector, SECTORS[sector][0]), row['C']
    for row in data['comparisons']:
        sector, c = row['sector'], row['class_id']
        b, m = SECTORS[sector]
        p, q = row['baryon_associate_pdg'], row['meson_associate_pdg']
        if p in displayed[b] and q in displayed[m]:
            for name in RATIO_PLOTS:
                key = Identity('D', name, c, sector, b, p, m, q)
                yield key, dict(row[name], support_status=support.get((b, p, c)))


def balance_views(document, tune):
    """Keep the signed partner identity, including conjugate beauty channels."""
    displayed = {r['trigger_pdg']: r.get('displayed_associate_pdgs', ())
                 for r in document['tunes'][tune]['observables'] if r['class_id'] == 0}
    triggers = sorted(displayed)
    groups = defaultdict(lambda: defaultdict(dict))
    partners = defaultdict(dict)
    corrections = defaultdict(dict)
    ratios = defaultdict(lambda: defaultdict(dict))
    for key, value in _points(document, tune, displayed):
        name, c, t, p = key.observable, key.class_id, key.trigger_pdg, key.associate_pdg
        if name == 'C':
            corrections[key.sector][c] = value
        elif p is None:
            groups[name][t][c] = value
        elif name == 'fraction' and p in displayed[t]:
            partners[t, p][c] = value
        elif name in RATIO_PLOTS:
            q = key.meson_associate_pdg
            if p in displayed[t] and q in displayed[key.meson_trigger_pdg]:
                ratios[name][t, p, q][c] = value

    overview = []
    for name, title, metric, ylabel, guide in METRICS:
        panels = []
        for t, points in sorted(groups[metric].items()):
            panel = Panel(f'Trigger PDG {t}', ylabel, guide=guide, points=points)
            panels.append(panel)
            if metric == 'baryon_fraction' and t in (421, 521):
                overview.append(panel)
        if panels:
            yield name, title, panels

    charge = groups['charge_weighted_sum']
    if charge:
        yield 'a-charge-weighted', 'Charge-weighted balance', [
            Panel(f'Trigger PDG {t}', 'Charge-weighted sum', guide=1, points=points)
            for t, points in sorted(charge.items())]

    if partners:
        pooled = []
        for t in triggers:
            samples = {p: pts[0] for (trigger, p), pts in partners.items() if trigger == t and 0 in pts}
            if samples:
                pooled.append(categories(f'Trigger PDG {t}', 'Channel fraction', samples))
            for kind, subset in channel_groups(samples):
                panels = [Panel(f'Associate PDG {p}', 'Channel fraction', points=partners[t, p])
                          for p in subset if len(partners[t, p]) > 1]
                if panels:
                    yield f'c-channels-{t}-{kind}', f'Channel fractions · trigger PDG {t}', panels
        if pooled:
            yield 'c-channel-fractions', 'Displayed channel fractions · pooled activity', pooled

    if corrections:
        yield 'd-closure-correction', 'Baryon-to-meson trigger closure correction', [
            Panel(sector.capitalize(), 'Correction C', guide=1, points=points)
            for sector, points in corrections.items()]

    for metric, (tag, title) in RATIO_PLOTS.items():
        pooled = []
        for sector, (b, m) in SECTORS.items():
            channels = {p: (q, pts) for (t, p, q), pts in ratios[metric].items() if t == b}
            if not channels:
                continue
            label = f'K ({tag})'
            caption = f'{sector.capitalize()} · triggers {b} / {m}'
            pooled.append(categories(caption, label, {p: pts[0] for p, (_, pts) in channels.items()}, 1))
            for kind, subset in channel_groups(channels):
                panels = []
                for p in subset:
                    q, pts = channels[p]
                    panel = Panel(f'Associates {p} / {q}', label, guide=1, points=pts)
                    if len(pts) > 1:
                        panels.append(panel)
                    if abs(p) == b and tag == 'corrected':
                        overview.append(panel)
                if panels:
                    yield f'd-{tag}-ratios-{sector}-{kind}', f'{title} · triggers {b} / {m}', panels
        if pooled:
            yield f'd-{tag}-ratios', title + ' · pooled activity · baryon-side associate', pooled
    if overview:
        yield 'overview', 'Baryonic fractions and corrected Λ-partner ratios', overview


def channel_groups(channels):
    for kind in ('meson', 'baryon'):
        yield kind + 's', sorted((p for p in channels if hadron_kind(p) == kind), key=abs)


def projection_views(document, data):
    """Preserve the original page numbering, then append the other saved projections."""
    if 'schema' in document:
        from pipeline.reduce.balance.projection_compare import validated_tables
        data = {name: rows.values() for name, rows in validated_tables(document, data).items()}
    groups = defaultdict(dict)

    def add(table, group, title, ylabel, axis, x, point):
        panels = groups[group]
        if title not in panels:
            panels[title] = Panel(title, ylabel, axis, table=table)
        panels[title].points[x] = point

    for r in data['multiplicity']:
        eta = {'a15_eta1': 1, 'a15_eta4': 4}.get(r['activity'], selection(document).activity)
        add('multiplicity', 'projections', 'Charged primaries · ' + eta_region(eta), 'Probability per event',
            'Charged-primary count', r['bin'], r)
    for r in data['spectra']:
        axis, pdg, i = r['axis'], r['pdg'], r['bin']
        edges = document['axes'][axis]
        if i >= len(edges)-1:
            bound = 'pT > 7000 GeV/c' if axis == 'pt' else 'η < −4' if i == len(edges)-1 else 'η > 4'
            add('spectra', 'spectra-flow', bound, 'Fraction of species', 'Species PDG', pdg, r)
            if axis == 'eta':
                # Keep the tail probabilities in the compact summary as well as the flow page.
                value = '—' if r['center'] is None else f"{r['center']:.3g}"
                groups['projections'][f'Final spectrum · PDG {pdg}'].tails.append(f'{bound}  {value}')
            continue
        label = {'eta': 'Pseudorapidity η', 'phi': 'φ (rad)', 'pt': 'pT (GeV/c)'}[axis]
        add('spectra', 'projections' if axis == 'eta' else 'spectra-'+axis, f'Final spectrum · PDG {pdg}',
            'Fraction per bin', label, (edges[i]+edges[i+1])/2, r)
    for r in data['correlations']:
        t, a, component, i = r['trigger'], r['os_associate'], r['component'], r['bin']
        edges = document['axes']['dphi']
        group = {'OS': 'correlations-os', 'SS': 'correlations-ss',
                 'OS_MINUS_SS': 'correlations-os-minus-ss' if a else 'projections'}[component]
        partner = f'OS partner {a}' if a else '42 charm' if t in (421, 4122) else '59 beauty'
        label = component.replace('_MINUS_', '−')
        add('correlations', group, f'{label} · trigger {t} · {partner}', 'Pairs / trigger / rad', 'Δφ (rad)',
            (edges[i]+edges[i+1])/2, r)
    for r in data['baryon_meson']:
        add('baryon_meson', 'projections', f'Trigger {r["trigger"]} · {r["os_baryon"]} / {r["os_meson"]}',
            'Net baryon / meson', 'activity', r['class_id'], r)
    for r in data.get('summed_baryon_meson', ()):
        quantity = r['quantity'].replace('_', ' ').capitalize()
        label = 'Net ratio' if r['quantity'] == 'baryon_to_meson' else 'Net yield / trigger'
        add('summed_baryon_meson', 'summed-baryon-meson', quantity, label, 'Trigger PDG', r['trigger'], r)
    for group, panels in groups.items():
        items = list(panels.values())
        for p in items:
            if group in ('spectra-flow', 'summed-baryon-meson'):
                keys = sorted(p.points)
                p.labels = tuple(map(str, keys))
                p.points = {i: p.points[pdg] for i, pdg in enumerate(keys)}
        for i in range(0, len(items), 4):
            yield f'{group}-{i//4+1:02d}', 'Multiplicity, spectra and pair projections', items[i:i+4]
