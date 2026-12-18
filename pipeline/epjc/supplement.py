"""Validate the independently supplied mixed charm/beauty block counts."""
import csv
import hashlib
import itertools
import json
from pathlib import Path

from .observables import SECTORS

PIN = '6ab8fa981509fb304ffc4e8a657db976dc9d549db38da787307a6c7e2d9c2080'
CATALOG_PIN = '2d358f9e0a724602cf467c7d67df5e33d083f3d18196d60202fc450e5aba9433'
HEADER = ['tune','block','class_id','trigger_pdg','associate_pdg','pair_os','pair_ss','trigger']
TUNES = ('MONASH', 'JUNCTIONS', 'CLOSEPACKING')


def _states(path):
    blob = Path(path).read_bytes()
    if hashlib.sha256(blob).hexdigest() != CATALOG_PIN:
        raise ValueError('heavy catalog pin differs')
    return json.loads(blob)['states']


def catalog(path):
    """Opposite-flavour PDGs and absolute heavy charges for both trigger signs."""
    states = {s['pdg']: s for s in _states(path)}
    partners = {}
    for sector, triggers in SECTORS.items():
        quark = 'nc' if sector == 'charm' else 'nb'
        charge = {pdg: s[quark] - s[quark+'bar'] for pdg, s in states.items()}
        for trigger in triggers:
            partners[trigger] = {pdg: abs(q) for pdg, q in charge.items() if q * charge[trigger] < 0}
    return states, partners


def mixed_species(catalog):
    result = sorted(s['pdg'] for s in _states(catalog)
                    if (s['nc']-s['ncbar']) < 0 and (s['nb']-s['nbbar']) != 0)
    if len(result) != 19 or len(set(result)) != 19:
        raise ValueError('mixed charm domain differs')
    return result


def read_mixed(path, supplied_sha256, catalog, expected_triggers):
    """Require exact pinned bytes, complete source domain, and matching T."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('mixed input must be a regular file')
    raw = path.read_bytes()
    if supplied_sha256 != PIN or hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError('mixed input pin differs')
    text = raw.decode('utf-8')
    if '\r' in text or not text.endswith('\n'):
        raise ValueError('mixed input must use LF and a final newline')
    reader = csv.reader(text.splitlines())
    if next(reader, None) != HEADER:
        raise ValueError('mixed input header differs')
    species = mixed_species(catalog)
    domain = set(itertools.product(TUNES, range(1,11), range(12), (421,4122), species))
    rows = {}
    for row in reader:
        if len(row) != len(HEADER):
            raise ValueError('mixed row width differs')
        tune = row[0]
        try:
            vals = [int(x) for x in row[1:]]
        except ValueError as exc:
            raise ValueError('mixed integer differs') from exc
        if any(str(v) != token for v, token in zip(vals, row[1:])):
            raise ValueError('mixed integer spelling differs')
        block, cls, trigger, associate, os_count, ss_count, triggers = vals
        key = (tune, block, cls, trigger, associate)
        if key not in domain or key in rows or min(os_count, ss_count, triggers) < 0:
            raise ValueError('mixed domain, duplicate or count differs')
        if (tune, block, cls, trigger) not in expected_triggers or triggers != expected_triggers[tune, block, cls, trigger]:
            raise ValueError('mixed trigger count differs from published data')
        rows[key] = (os_count, ss_count, triggers)
    if set(rows) != domain:
        raise ValueError('mixed input has missing domain rows')
    return rows
