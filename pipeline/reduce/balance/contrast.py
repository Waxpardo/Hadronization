"""Paired changes in closure and baryonic share between acceptance profiles."""
import argparse
import csv
import gzip
import json
from pathlib import Path

from .controls import _catalog
from .estimator import K, Series, pair_support, result


def difference(left, right):
    """Subtract paired block deletions before computing the jackknife error."""
    def values(row):
        if not row['uncertainty_status'].startswith('AVAILABLE'):
            raise ValueError('No paired error for unavailable input')
        if len(row['delete_one']) != K:
            raise ValueError('Incomplete deletion domain')
        return (row['center'], *row['delete_one'])
    delta = [a-b for a,b in zip(values(left), values(right))]
    return result(Series(delta[0],tuple(delta[1:])))


def keyed(rows):
    groups = {(r['tune'],r['class_id'],r['trigger_pdg']):r for r in rows}
    if len(groups) != len(rows) or len(groups) != 144:
        raise ValueError('Incomplete acceptance domain')
    return groups


def supported_totals(rows, charges):
    """Only multiply-heavy pairs can shift unrestricted number closure."""
    return {(r['tune'], r['class_id'], r['trigger_pdg']) for r in rows
            if charges[r['trigger_pdg']][r['associate_pdg']] > 1
            and pair_support(r['blocks_os_ss_trigger']) == 'POPULATED'}


def contrasts(baseline, controls):
    for name in ('class_boundaries','class_boundary_deletions'):
        if controls[name] != baseline[name]:
            raise ValueError('Inconsistent activity selection')
    profiles = controls['profiles']
    groups = [keyed(baseline['observables'])] + [
        keyed(profiles[i]['observables']) for i in ('1','2')]
    charge = [keyed(profiles[i]['charge_weighted_sum']) for i in ('1','2')]
    _, charges = _catalog()
    support = [supported_totals(profiles[i]['partners'], charges) for i in ('1','2')]
    for key in sorted(groups[0]):
        row = dict(zip(('tune','class_id','trigger_pdg'),key))
        def add(name, estimate):
            row[name] = estimate['center']
            row[name+'_se'] = estimate['standard_error']
        for field in ('total','baryon_fraction'):
            series = [g[key][field] for g in groups]
            for i,estimate in enumerate(series):
                add(f'{field}_{i}',estimate)
            for i,j in ((1,0),(2,1),(2,0)):
                add(f'{field}_{i}_minus_{j}',difference(series[i],series[j]))
        for i,g in enumerate(charge,1):
            add(f'charge_{i}',g[key]['total'])
            if key not in support[i-1]:
                row[f'total_{i}_se'] = None
                row['total_2_minus_1_se'] = None
        yield row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('baseline','controls','output'):
        parser.add_argument(name,type=Path)
    args = parser.parse_args()
    def read(path):
        with (gzip.open if path.suffix == '.gz' else open)(path,'rt') as stream:
            return json.load(stream)
    rows = list(contrasts(read(args.baseline),read(args.controls)))
    with args.output.open('x',newline='') as stream:
        writer = csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == '__main__':
    main()
