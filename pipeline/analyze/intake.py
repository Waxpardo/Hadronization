"""Project authenticated raw-v7 ROOT files for acceptance and diagnostic scans."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

from pipeline.analyze.selection import activity_window
from pipeline.files import ROOT, sha as digest, unique_mapping


def plan(document, raw, requested):
    tunes, files = document['tunes'], document['files']
    if (not isinstance(tunes, list) or not tunes
            or any(not isinstance(t, str) or not t.strip() or any(ord(c) < 32 for c in t)
                   for t in tunes) or len(set(tunes)) != len(tunes)):
        raise ValueError('Invalid tune list')
    if not isinstance(files, list) or not files or any(not isinstance(f, dict) for f in files):
        raise ValueError('Expected file records')
    fixed = any('block' in f for f in files)
    totals = Counter()
    seen_paths, seen_hashes = set(), set()
    rows = []
    for f in files:
        tune, events, pin, name = (f[k] for k in ('tune', 'events', 'sha256', 'path'))
        if (tune not in tunes or type(events) is not int or not 0 < events <= 2**20
                or not isinstance(pin, str) or not re.fullmatch('[0-9a-f]{64}', pin)
                or not isinstance(name, str) or any(ord(c) < 32 for c in name)):
            raise ValueError('Invalid raw file record')
        ordinal = f.get('tune_ordinal', tunes.index(tune))
        if type(ordinal) is not int or not 0 <= ordinal <= 3:
            raise ValueError('Raw v7 tune_ordinal must be an integer in 0..3')
        path = raw / name
        if (Path(name).is_absolute() or '..' in Path(name).parts or path.is_symlink()
                or raw not in path.resolve().parents or path.resolve() in seen_paths
                or pin in seen_hashes):
            raise ValueError('Unsafe or duplicated raw source')
        seen_paths.add(path.resolve())
        seen_hashes.add(pin)
        if fixed and (type(f.get('block')) is not int or not 1 <= f['block'] <= 10):
            raise ValueError('Supply a block in 1..10 for every raw file')
        rows.append((path, f, totals[tune]))
        totals[tune] += events
    target = totals[tunes[0]] if requested is None else requested
    if (not 0 < target < 2**64 or any(totals[t] < target for t in tunes)
            or (requested is None and any(totals[t] != target for t in tunes))):
        raise ValueError('Requested equal positive exposure is unavailable')
    if not fixed and target > 1_000_000_000:
        raise ValueError('Supply fixed block assignments for exposure above the ordinal schema limit')
    return tunes, target, fixed, [(p, f, start) for p, f, start in rows if start < target]


def convert(args):
    activity = getattr(args, 'activity_eta', 4)
    extra = []
    if activity == 'all':
        extra = ['all']
    elif isinstance(activity, tuple) and len(activity) == 2:
        extra = list(map(str, activity))
    elif activity not in (1, 4):
        raise ValueError('Invalid charged activity window')
    data = args.manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != args.manifest_sha:
        raise ValueError('Raw manifest digest differs')
    document = json.loads(data, object_pairs_hook=unique_mapping)
    raw, output = args.raw.resolve(), args.output.absolute()
    if (output.exists() or output.is_symlink() or ROOT in output.resolve().parents
            or raw in output.resolve().parents):
        raise ValueError('Output must be new and outside raw directory and checkout')
    tunes, target, fixed, rows = plan(document, raw, args.events_per_tune)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        binary = Path(tmp) / 'convert'
        flags = shlex.split(subprocess.check_output(['root-config', '--cflags', '--libs'], text=True))
        subprocess.run([os.environ.get('CXX', 'c++'), '-O2', str(Path(__file__).with_suffix('.cpp')),
                        *flags, '-o', str(binary)], check=True)
        stage = Path(tmp) / 'analyzed'
        stage.mkdir()
        files, sources, first_ids, seeds = [], set(), set(), set()
        campaigns, campaign_ordinals = {}, {}
        raw_tunes, raw_ordinals = {}, {}
        for path, record, start in rows:
            before = path.stat()
            if not path.is_file() or digest(path) != record['sha256']:
                raise ValueError('Raw input digest differs: ' + str(path))
            count = min(record['events'], target - start)
            tune = record['tune']
            tune_index = tunes.index(tune)
            ordinal = record.get('tune_ordinal', tune_index)
            name = f'shard-{len(files):06}.root'
            result = subprocess.check_output([
                str(binary), str(path), str(stage/name), tune, str(record['events']), str(count),
                str(tune_index), str(0 if fixed else start+1), str(record.get('block', 0)), str(ordinal),
                *extra
            ], text=True)
            after = path.stat()
            if (before.st_dev, before.st_ino, before.st_ctime_ns) != (
                    after.st_dev, after.st_ino, after.st_ctime_ns):
                raise ValueError('Raw source changed during intake')
            values = result.rstrip('\n').split('\n')
            source = values.pop() if extra else None
            first, logical, seed, campaign = values
            campaign_ordinal = int(first) >> 48
            if (campaigns.setdefault(campaign_ordinal, campaign) != campaign
                    or campaign_ordinals.setdefault(campaign, campaign_ordinal) != campaign_ordinal):
                raise ValueError('Inconsistent raw campaign name and ordinal')
            if (raw_tunes.setdefault((campaign, ordinal), tune) != tune
                    or raw_ordinals.setdefault((campaign, tune), ordinal) != ordinal):
                raise ValueError('Inconsistent raw tune name and ordinal within campaign')
            key = (campaign, tune, int(logical))
            if key in sources or first in first_ids:
                raise ValueError('Overlapping event IDs or repeated logical source')
            sources.add(key)
            first_ids.add(first)
            if seed != '-':
                if seed in seeds:
                    raise ValueError(f'Repeated raw seed {seed} in {path}')
                seeds.add(seed)
            files.append(dict(path=name, sha256=digest(stage/name), raw_sha256=record['sha256'],
                              selected_events=count))
            if extra:
                files[-1]['activity_source'] = source
        manifest = dict(tunes=tunes, expected_events_per_tune=target, files=files,
                        block_rule='fixed' if fixed else 'event_ordinal',
                        raw_manifest_sha256=args.manifest_sha)
        if extra:
            manifest['activity_eta'] = ':'.join(extra)
        (stage/'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        pin = digest(stage/'manifest.json')
        stage.rename(output)
    print(json.dumps(dict(manifest=str(output/'manifest.json'), sha256=pin)))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="hadronization intake", description=__doc__)
    parser.add_argument('--raw', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--manifest-sha', required=True)
    parser.add_argument('--events-per-tune', type=int)
    parser.add_argument('--activity-eta', type=activity_window, default=4, metavar='MAX|LOW:HIGH|all',
                        help='charged activity window, requires stored counts or complete audit rows')
    try:
        convert(parser.parse_args(argv))
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
