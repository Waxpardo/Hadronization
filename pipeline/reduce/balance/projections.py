"""Reduce block-resolved paper projection counts from the optional scanner sidecar."""
import argparse
import csv
import json
import os
import tempfile
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path

from pipeline.reduce.projection import G9_PT_EDGES, paper_baryon_meson_channels, root_uniform_edges, uniform_edges
from pipeline.reduce import baryon_meson_comparison as original
from pipeline.reduce.family import CATALOG_SHA256
from .estimator import K, Series, ratio, result, with_support
from .sample import boundaries, boundary_reasons, classify, fixed_edges
from pipeline.analyze.selection import check_recipes, Selection, read_header
from pipeline.files import ROOT, sha as digest

HEADER = ['tune', 'block', 'kind', 'trigger', 'associate', 'bin', 'count']
CONFIG = json.loads((ROOT/'config/analysis.json').read_text())
SPECTRA = CONFIG['g9_species_pdgs']
REFERENCES = dict(CONFIG['correlations']['identities'])
RATIOS = paper_baryon_meson_channels(CONFIG, CONFIG['paper_defaults']['charm_meson_pdg'])
RATIO_SPECIES = {t: set() for t in REFERENCES}
for trigger, baryon, meson in RATIOS:
    RATIO_SPECIES[trigger].update((baryon, -baryon, meson, -meson))
REGISTRY = json.loads((ROOT/'config/analysis-individual-species.json').read_text()
                      )['pair_query_registry']['associate_pdgs']
_, DOMAINS, MEMBERS, _, _ = original.membership(
    dict(heavy_catalog_sha256=CATALOG_SHA256,
         signed_fine_species=sorted(set(REGISTRY['charm'] + REGISTRY['beauty']))),
    json.loads(original.RECIPE.read_text()))
KINDS = {member['os_pdg']: member['kind'] for member in MEMBERS}
AXES = dict(pt=G9_PT_EDGES)
for axis in ('eta', 'phi', 'dphi'):
    edges = uniform_edges if axis == 'dphi' else root_uniform_edges
    AXES[axis] = list(map(float.fromhex, edges(CONFIG['axes'][axis])))
BLOCKS = range(1, K+1)
ZERO = (0,) * K


def admissible(kind, trigger, associate, bin_id, windows=Selection()):
    if kind in windows.marginals:
        return trigger == associate == 0 and 0 <= bin_id < 4096
    if kind in ('pt', 'eta', 'phi'):
        return (trigger == 0 and associate in SPECTRA and
                0 <= bin_id < bin_count(kind, windows))
    if trigger not in REFERENCES:
        return False
    if kind == 'trigger':
        return associate == bin_id == 0
    if kind in ('os', 'ss'):
        return associate in (0, REFERENCES[trigger], -trigger) and 0 <= bin_id < 100
    if kind == 'fine_pair':
        return bin_id == 0 and (associate in DOMAINS[trigger] or -associate in DOMAINS[trigger])
    if kind == 'ratio_pair':
        return associate in RATIO_SPECIES[trigger] and 0 <= bin_id < 4096
    return False


def bin_count(axis, windows):
    # The two explicit tails preserve the published 100 finite bins.
    return len(AXES[axis])-1 + (axis=='pt') + 2*(axis=='eta' and windows.eta_flow)


def read_cells(rows, windows=Selection()):
    cells = defaultdict(lambda: [0]*K)
    for row in rows:
        if len(row) != len(HEADER):
            raise ValueError('invalid projection row width')
        _, block, kind, trigger, associate, bin_id, count = row
        b, t, a, i, n = map(int, (block, trigger, associate, bin_id, count))
        if b not in BLOCKS or not 0 < n < 2**64 or not admissible(kind, t, a, i, windows):
            raise ValueError('invalid projection cell')
        values = cells[kind, t, a, i]
        if values[b-1]:
            raise ValueError('duplicate projection cell')
        values[b-1] = n
    return dict(cells)


def complements(values):
    total = sum(values)
    return (total, *(total-n for n in values))


def estimate(numerator, denominator, support, reasons, width=1.):
    def series(values):
        return Series(values[0], tuple(values[1:]),
                      uncertainty_status='WITHHELD_INPUT' if reasons else 'AVAILABLE',
                      reasons=tuple(reasons))
    den = series(denominator)
    r = ratio(series(numerator), den, screen=den)
    if width != 1.:
        r = Series(None if r.center is None else r.center / width,
                   tuple(None if x is None else x / width for x in r.leaves),
                   r.center_status, r.uncertainty_status, r.reasons)
    status = 'ABSENT' if not support else 'CANCELLED' if numerator[0] == 0 else 'OBSERVED'
    return dict(numerator=numerator[0], denominator=denominator[0],
                numerator_delete_one=list(numerator[1:]), support_count=support,
                support_status=status, **with_support(result(r), status))


def reduce_tune(cells, cuts=None, windows=Selection()):
    def vector(kind, trigger=0, associate=0, bin_id=0):
        return cells.get((kind, trigger, associate, bin_id), ZERO)

    def total(kind, a=0):
        vectors = [v for (k, _, pdg, _), v in cells.items() if k == kind and pdg == a]
        return tuple(map(sum, zip(*vectors))) if vectors else ZERO

    exposure = total('eta4')
    if not sum(exposure) or any(total(k) != exposure for k in windows.marginals):
        raise ValueError('activity marginals disagree or exposure missing')
    events = {(b, i): v[b-1] for (k, _, _, i), v in cells.items()
              if k == windows.marginal for b in BLOCKS if v[b-1]}
    for (kind, t, _, i), values in cells.items():
        for b, n in zip(BLOCKS, values):
            if n and (not exposure[b-1] or
                      (kind in ('os', 'ss', 'ratio_pair', 'fine_pair') and not vector('trigger', t)[b-1]) or
                      (kind == 'ratio_pair' and not events.get((b, i)))):
                raise ValueError('missing event or trigger exposure for projection')
    reasons = ['UNEQUAL_OR_EMPTY_BLOCKS'] if len(set(exposure)) != 1 else []
    output = dict(block_events=exposure, multiplicity=[], spectra=[], correlations=[],
                  baryon_meson=[], summed_baryon_meson=[])
    for kind in windows.marginals:
        # Integer bins above the last observation share the same exact zero count.
        last = max(i for k, _, _, i in cells if k == kind)
        for i in range(last+1):
            v = complements(vector(kind, bin_id=i))
            output['multiplicity'].append(dict(activity='a15_'+kind, bin=i,
                **estimate(v, complements(exposure), v[0], reasons)))
    for a in SPECTRA:
        counts = total('pt', a)
        for axis in ('pt', 'eta', 'phi'):
            if total(axis, a) != counts:
                raise ValueError('signed spectrum marginals disagree')
            for i in range(bin_count(axis, windows)):
                v = complements(vector(axis, associate=a, bin_id=i))
                output['spectra'].append(dict(pdg=a, axis=axis, bin=i,
                    **estimate(v, complements(counts), v[0], reasons)))
    for t, ref in REFERENCES.items():
        den = complements(vector('trigger', t))
        for a in sorted({0, ref, -t}):
            if a:
                for sign, pdg in [('os', a), ('ss', -a)]:
                    marginal = tuple(map(sum, zip(*(vector(sign, t, a, i) for i in range(100)))))
                    if marginal != tuple(vector('fine_pair', t, pdg)):
                        raise ValueError('identified angular and fine-species counts disagree')
            for i, (low, high) in enumerate(zip(AXES['dphi'], AXES['dphi'][1:])):
                os_counts = complements(vector('os', t, a, i))
                ss_counts = complements(vector('ss', t, a, i))
                net = tuple(o-s for o,s in zip(os_counts, ss_counts))
                for component, v, support in [('OS', os_counts, os_counts[0]),
                                              ('SS', ss_counts, ss_counts[0]),
                                              ('OS_MINUS_SS', net, os_counts[0]+ss_counts[0])]:
                    output['correlations'].append(dict(trigger=t, os_associate=a, bin=i,
                        component=component, **estimate(v, den, support, reasons, high-low)))

    for t, pdgs in DOMAINS.items():
        parents = {}
        for sign, multiplier in [('os', 1), ('ss', -1)]:
            for kind in ('baryon', 'meson'):
                by_species = [vector('fine_pair', t, multiplier*pdg)
                              for pdg in pdgs if KINDS[pdg] == kind]
                parents[kind, sign] = complements(tuple(map(sum, zip(*by_species))))
            angular = tuple(map(sum, zip(*(vector(sign, t, 0, i) for i in range(100)))))
            if any(x != y+z for x,y,z in zip(complements(angular),
                    parents['baryon',sign], parents['meson',sign])):
                raise ValueError('summed angular and signed fine-species counts disagree')

        def signed(kind):
            return tuple(o-s for o,s in zip(parents[kind,'os'], parents[kind,'ss']))
        b, m = signed('baryon'), signed('meson')
        triggers = complements(vector('trigger', t))
        sb = parents['baryon','os'][0] + parents['baryon','ss'][0]
        sm = parents['meson','os'][0] + parents['meson','ss'][0]
        for quantity, num, den, support in (
                ('baryon_yield', b, triggers, sb), ('meson_yield', m, triggers, sm),
                ('baryon_to_meson', b, m, sb),
                ('meson_minus_baryon', tuple(x-y for x,y in zip(m,b)), triggers, sb+sm)):
            output['summed_baryon_meson'].append(dict(trigger=t, quantity=quantity,
                **estimate(num, den, support, reasons)))

    edges = ([boundaries(events, omit) for omit in range(K+1)] if cuts is None
             else [fixed_edges(cuts)] * (K+1))
    output['thresholds'] = edges
    counts = [Counter() for _ in edges]
    for (kind, t, a, i), values in cells.items():
        if kind != 'ratio_pair':
            continue
        for omit, n in enumerate(complements(values)):
            if edges[omit] is not None:
                counts[omit][0, t, a] += n
                counts[omit][classify(i, edges[omit]), t, a] += n
    for t, species in RATIO_SPECIES.items():
        for pdg in species:
            fine = complements(vector('fine_pair', t, pdg))
            if any(c[0, t, pdg] != n for c,n in zip(counts, fine)):
                raise ValueError('P8 activity counts and fine-species counts disagree')
    flags = boundary_reasons(events, edges, cuts)
    output['boundary_reasons'] = flags
    for cls, class_reasons in enumerate(flags):
        failures = reasons + list(class_reasons)
        for t, a, ref in RATIOS:
            def net(pdg):
                return [c[cls,t,pdg]-c[cls,t,-pdg] for c in counts]
            support = counts[0][cls,t,a]+counts[0][cls,t,-a]
            output['baryon_meson'].append(dict(class_id=cls, trigger=t, os_baryon=a,
                os_meson=ref, **estimate(net(a), net(ref), support, failures)))
    return output


def write_document(stream, output, pin, cuts=None):
    check_recipes()
    reader = csv.reader(stream, delimiter='\t', quoting=csv.QUOTE_NONE)
    windows = read_header(reader, HEADER)
    header = dict(schema='hadronization_sample_projections_v1', projections_sha256=pin,
                  axes=AXES, fixed_nch=cuts)
    if windows != Selection():
        header['selection'] = windows.metadata()
    output.write(json.dumps(header, separators=(',', ':'))[:-1] + ',"tunes":{')
    seen = set()
    size = None
    for tune, rows in groupby(reader, key=lambda r: r[0] if r else ''):
        if not tune.strip() or tune in seen:
            raise ValueError('invalid or noncontiguous projection tune')
        data = reduce_tune(read_cells(rows, windows), cuts, windows)
        total = sum(data['block_events'])
        if size is not None and total != size:
            raise ValueError('unequal tune exposure')
        if seen:
            output.write(',')
        seen.add(tune)
        output.write(json.dumps(tune) + ':')
        json.dump(data, output, allow_nan=False, separators=(',', ':'))
        del data
        size = total
    if not seen:
        raise ValueError('missing projection tunes')
    output.write('},"events_per_tune":' + str(size) + '}\n')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='hadronization projections', description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--fixed-nch', type=int, nargs=10, metavar='N',
                        help='Ten common increasing charged-count thresholds for P8 classes')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.output.exists() or args.output.is_symlink() or ROOT in args.output.resolve().parents:
            raise ValueError('choose a new output outside the checkout')
        if digest(args.input) != args.sha256:
            raise ValueError('projection sidecar digest mismatch')
        with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
            staged = Path(tmp)/'output'
            with args.input.open(encoding='utf8', newline='') as stream, staged.open('w') as out:
                write_document(stream, out, args.sha256, args.fixed_nch)
            os.link(staged, args.output)
        print(digest(args.output), args.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == '__main__':
    main()
