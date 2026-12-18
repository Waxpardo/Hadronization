"""Compare the archived figure companion payloads against finite balance counts.

Usage: python3 balance_original.py FIGURES_DIR BALANCE_JSON_GZ
Reads the compact published companion ROOT files with uproot or PyROOT.
"""
import argparse
from collections import defaultdict
from fractions import Fraction
import gzip
import hashlib
import itertools
import json
import math
from pathlib import Path

TUNES = ('MONASH', 'JUNCTIONS', 'CLOSEPACKING')
TRIGGERS = (421, 4122, 521, 5122)
DISPLAY = {421: (-421, -411, -431, -4122, -4212, -4112, -4222),
           521: (-521, -511, -531, -541, 5122, 5222, 5212, 5112)}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def payload(figures, stem, manifest):
    path = figures / (stem+'.root')
    pin = manifest[stem.replace('-', '_')]
    require(path.name == pin['path'] and hashlib.sha256(path.read_bytes()).hexdigest()
            == pin['sha256'], f'{stem}: figure manifest SHA mismatch')
    try:
        import uproot
    except ImportError:
        import ROOT
        root = ROOT.TFile.Open(str(path), 'READ')
        try:
            raw, saved = [str(root.Get(k).GetString()) for k in ('payload', 'value_sha256')]
        finally:
            root.Close()
    else:
        with uproot.open(path) as root:
            raw, saved = [str(root[k]) for k in ('payload', 'value_sha256')]
    require(hashlib.sha256(raw.encode('ascii')).hexdigest() == saved,
            f'{stem}: embedded value SHA mismatch')
    return json.loads(raw)


def index(rows, fields):
    result = {}
    for row in rows:
        key = tuple(row[f] for f in fields)
        require(key not in result, f'duplicate {key}')
        result[key] = row
    return result


def series(blocks, calc):
    columns = list(zip(*blocks))
    require(len(blocks) == 10, 'missing block')
    total = tuple(map(sum, columns))
    return [calc(*total)] + [calc(*(t-x for t,x in zip(total,b))) for b in blocks]


def covariance(a, b):
    x, y = a[1:], b[1:]
    mx, my = sum(x)/10, sum(y)/10
    return Fraction(9,10)*sum((i-mx)*(j-my) for i,j in zip(x,y))


def valence(pdg, flavour):
    q1, q2, q3 = [abs(pdg)//p % 10 for p in (10,100,1000)]
    sign = 1 if pdg > 0 else -1
    if q3:
        return sign*(q1,q2,q3).count(flavour)
    return sign*(1 if q2 % 2 == 0 else -1)*(int(q2 == flavour)-int(q1 == flavour))


def check(baseline, ratios, aggregate):
    maxima = defaultdict(float)

    def near(field, saved, expected):
        value = float.fromhex(saved) if isinstance(saved,str) else saved
        diff = abs(value-float(expected))
        require(math.isclose(value,float(expected),rel_tol=1e-12,abs_tol=2e-16),
                f'{field} differs: {value} vs {float(expected)}')
        maxima[field] = max(maxima[field],diff)

    def check_point(p, s):
        var = covariance(s,s)
        require(p['value_status'] == 'AVAILABLE' and p['uncertainty_status'] ==
                ('AVAILABLE' if var else 'AVAILABLE_ZERO_DISPERSION') and not p['reasons'],
                'original uncertainty/value status differs')
        require(len(p['leaves']) == 10, 'original leaves incomplete')
        near('center',p['center'],s[0])
        for x,y in zip(p['leaves'],s[1:]):
            near('deletion',x,y)
        near('mean',p['leave_mean'],sum(s[1:])/10)
        near('variance',p['variance'],var)
        near('se',p['error'],math.sqrt(var))

    def check_cov(table, sequences):
        n = len(sequences)
        points = table['points']
        require(len(table['covariance']) == n and len(points) == n, 'covariance dimensions')
        for i, row in enumerate(table['covariance']):
            require(len(row) == n and points[i]['index'] == i, 'covariance order')
            for j, saved in enumerate(row):
                expected = (covariance(sequences[i],sequences[j])
                            if points[i]['tune'] == points[j]['tune'] else 0)
                near('covariance',saved,expected)

    groups = index((g for g in baseline['observables'] if g['class_id'] == 0),
                   ('tune','trigger_pdg'))
    require(set(groups) == set(itertools.product(TUNES,TRIGGERS)), 'integrated group domain')
    species = {key:{pdg:s['blocks_os_ss_trigger']
                    for (pdg,),s in index(row['species'],('associate_pdg',)).items()}
               for key,row in groups.items()}
    for table in (ratios,aggregate):
        require(table['parent_root_sha256'] == baseline['source']['root_sha256']
                and set(table['tunes']) == set(TUNES) and table['K'] == 10, 'source mismatch')
    ratio_rows = index((r for r in baseline['comparisons'] if r['class_id'] == 0),
                       ('tune','sector','meson_associate_pdg'))
    sequences = []
    expected_keys = {(t,d,a) for t in TUNES for d in DISPLAY for a in DISPLAY[d]}
    seen = set()
    for p in ratios['points']:
        t,d,a = p['tune'],p['denominator_trigger'],p['denominator_associate']
        key = (t,d,a)
        require(key in expected_keys and key not in seen, 'displayed ratio domain')
        seen.add(key)
        b, ba, sector = (4122,a,'charm') if d == 421 else (5122,-a,'beauty')
        require((p['numerator_trigger'],p['numerator_associate'],p['sector'],p['slot'])
                == (b,ba,sector,DISPLAY[d].index(a)+1), f'partner mismatch {key}')
        blocks = [(o-s,tr,bo-bs,bt) for (o,s,tr),(bo,bs,bt) in
                  zip(species[t,d][a],species[t,b][ba])]
        require(blocks == [tuple(map(float.fromhex,row)) for row in p['input_blocks']],
                f'raw K block inputs differ {key}')
        s = series(blocks,lambda m,mt,b,bt: Fraction(b*mt,m*bt))
        check_point(p,s)
        saved = ratio_rows[t,sector,a]['K_raw']
        require(saved['center_status'] == p['value_status'] and saved['uncertainty_status']
                == p['uncertainty_status'] and saved['reasons'] == p['reasons']
                and len(saved['delete_one']) == 10, 'balance K status/deletion domain')
        for x,y in zip([saved['center']]+saved['delete_one'],s):
            near('balance_K',x,y)
        near('balance_K_se',saved['standard_error'],math.sqrt(covariance(s,s)))
        sequences.append(s)
    require(seen == expected_keys, 'missing displayed ratio')
    check_cov(ratios,sequences)

    members = index(aggregate['membership'],('trigger_pdg','os_pdg'))
    archived_blocks = index(aggregate['block_primitives'],('tune','trigger_pdg','block'))
    require(len(members) == 2*(42+59) and len(archived_blocks) == 120, 'legacy domain')
    by_point = {}
    for (t,d), rows in species.items():
        charm = d in (421,4122)
        flavour = 4 if charm else 5
        legacy = [a for a in rows if not charm or not valence(a,5)]
        require(len(legacy) == (42 if charm else 59), 'legacy member count')
        counts = [dict(baryon_os=0,baryon_ss=0,meson_os=0,meson_ss=0) for _ in range(10)]
        exposure = None
        for a in legacy:
            rec = members[d,a]
            kind = 'baryon' if abs(a)//1000 % 10 else 'meson'
            require((rec['ss_pdg'],rec['kind'],rec['heavy_sign']) == (-a,kind,valence(a,flavour))
                    and valence(a,flavour)*valence(d,flavour)<0, 'legacy conjugation/kind')
            triples = rows[a]
            tr = [r[2] for r in triples]
            require(len(tr) == 10 and (exposure is None or tr == exposure), 'exposure disagreement')
            exposure = tr
            for c,(o,s,_) in zip(counts,triples):
                c[kind+'_os'] += o
                c[kind+'_ss'] += s
        blocks = []
        for i,c in enumerate(counts):
            c.update(baryon_net=c['baryon_os']-c['baryon_ss'],
                     meson_net=c['meson_os']-c['meson_ss'], trigger_count=exposure[i])
            rec = archived_blocks[t,d,i+1]
            require(all(rec[k] == v for k,v in c.items()), f'legacy block primitives {t,d,i+1}')
            blocks.append((c['baryon_net'],c['meson_net'],exposure[i]))
        for name,fn in [('Y_B',lambda b,m,t: Fraction(b,t)),('Y_M',lambda b,m,t: Fraction(m,t)),
                        ('R_BM',lambda b,m,t: Fraction(b,m)),('D',lambda b,m,t: Fraction(m-b,t))]:
            by_point[t,d,name] = series(blocks,fn)
    sequences = []
    for p in aggregate['points']:
        s = by_point.pop((p['tune'],p['trigger_pdg'],p['observable']))
        check_point(p,s)
        sequences.append(s)
    require(not by_point,'missing baryon/meson point')
    check_cov(aggregate,sequences)
    return dict(trigger_ratios=45, baryon_meson_groups=12, legacy_observables=48,
                trigger_covariance_cells=45**2, legacy_covariance_cells=48**2,
                original_block_rows=120, maximum_absolute_differences=dict(maxima))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('figures',type=Path)
    parser.add_argument('balance',type=Path)
    args = parser.parse_args()
    manifest = json.loads((args.figures/'manifest.json').read_text())
    with gzip.open(args.balance,'rt') as f:
        baseline = json.load(f)
    print(json.dumps(check(baseline,payload(args.figures,'trigger-comparison',manifest),
                           payload(args.figures,'baryon-meson-comparison',manifest)),
                     sort_keys=True))


if __name__ == '__main__':
    main()
