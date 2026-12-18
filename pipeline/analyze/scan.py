"""Count acceptance profiles in authenticated analyzed ROOT shards.

A custom JSON manifest contains an ordered "tunes" array of unique names (its
indices are the ROOT tune IDs), "expected_events_per_tune" (a positive integer
common to all tunes), and "files" (a list of objects with "path" and "sha256").
File paths are relative to the analyzed directory. The manifest digest is the
SHA-256 of its exact JSON bytes. Optional "block_rule" defaults to "fixed".
Use "event_ordinal" for v2 analyzed inputs with tune-local ordinal assignments.
"""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
import re
from pathlib import Path
import shlex
import subprocess
import tempfile

from pipeline.analyze.selection import check_recipes, Selection, options
from pipeline.dataset import ROOT, sha as digest, unique_mapping


def published_shards():
    inventory = ROOT/'data/analyzed-inventory.json'
    pins = json.loads((ROOT/'data/bulk-storage.json').read_text())['inventory_pins']
    if digest(inventory) != pins['data/analyzed-inventory.json']:
        raise ValueError('Analyzed inventory differs')
    records = json.loads(inventory.read_text())['files']
    if [s['ordinal'] for s in records] != list(range(323)):
        raise ValueError('Shard coverage differs')
    return records


def inputs(base, pilot):
    records = published_shards()
    paths = []
    for shard in (records[:1] if pilot else records):
        for role in ('receipt','root'):
            spec = shard[role]
            path = base/spec['name']
            if (path.parent != base or path.is_symlink() or path.stat().st_size != spec['bytes']
                    or digest(path) != spec['sha256']):
                raise ValueError('Input differs: '+str(path))
        paths.append(str(path))
    return paths


def manifest_inputs(base, manifest, manifest_sha):
    data = manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != manifest_sha:
        raise ValueError('Analyzed manifest digest differs')
    document = json.loads(data, object_pairs_hook=unique_mapping)
    if not isinstance(document, dict):
        raise ValueError('Analyzed manifest must be an object')
    tunes = document.get('tunes')
    expected = document.get('expected_events_per_tune')
    files = document.get('files')
    rule = document.get('block_rule', 'fixed')
    if (not isinstance(tunes, list) or not tunes
            or any(not isinstance(name, str) or not name.strip()
                   or any(ord(c) < 32 for c in name) for name in tunes)
            or len(set(tunes)) != len(tunes)):
        raise ValueError('Expected unique, nonempty tune names without control characters')
    if type(expected) is not int or not 0 < expected < 2**64:
        raise ValueError('Expected events per tune must be a positive unsigned 64-bit integer')
    if rule not in ('fixed', 'event_ordinal'):
        raise ValueError('Unknown block_rule')
    if rule == 'event_ordinal' and expected > 1_000_000_000:
        raise ValueError('Expected ordinal exposure exceeds analyzed schema limit')
    if not isinstance(files, list) or not files:
        raise ValueError('Expected a nonempty files list')

    base = base.resolve()
    if any(ord(c) < 32 for c in str(base)):
        raise ValueError('Analyzed directory path contains a control character')
    paths = []
    seen = set()
    for record in files:
        if not isinstance(record, dict):
            raise ValueError('Invalid analyzed file record')
        name, pin = record.get('path'), record.get('sha256')
        if (not isinstance(name, str) or any(ord(c) < 32 for c in name)
                or not isinstance(pin, str) or not re.fullmatch(r'[a-f0-9]{64}', pin)):
            raise ValueError('Invalid analyzed path or SHA-256')
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Analyzed paths must stay within the input directory')
        path = base / relative
        resolved = path.resolve()
        if (path.is_symlink() or base not in resolved.parents or resolved in seen
                or not path.is_file() or any(ord(c) < 32 for c in str(resolved))):
            raise ValueError('Unsafe, missing or duplicate analyzed path: ' + name)
        if digest(path) != pin:
            raise ValueError('Input digest differs: ' + name)
        seen.add(resolved)
        paths.append(str(resolved))
    return tunes, expected, rule, paths


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('analyzed', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--projections', type=Path, help='Write block-resolved paper projection counts')
    parser.add_argument('--pilot', action='store_true', help='First shard only, for technical checks')
    parser.add_argument('--manifest', type=Path, help='Custom analyzed input JSON manifest')
    parser.add_argument('--manifest-sha', help='SHA-256 of the exact manifest bytes')
    options(parser)
    args = parser.parse_args(argv)
    if (args.manifest is None) != (args.manifest_sha is None):
        parser.error('--manifest and --manifest-sha must be supplied together')
    if args.pilot and args.manifest is not None:
        parser.error('--pilot is only available for the pinned inventory')
    try:
        check_recipes()
    except ValueError as error:
        parser.error(str(error))
    output = args.output.absolute()
    outputs = [output]
    if args.projections is not None:
        outputs.append(args.projections.absolute())
    if len(set(path.resolve() for path in outputs)) != len(outputs):
        parser.error('Counts and projections must be distinct')
    for path in outputs:
        if (path.is_symlink() or path.exists() or ROOT in path.resolve().parents
                or args.analyzed.resolve() in path.resolve().parents):
            parser.error('Output must be new and outside the checkout and input directory')
    if args.manifest is not None:
        try:
            tunes, expected, rule, paths = manifest_inputs(args.analyzed, args.manifest, args.manifest_sha)
        except (OSError, ValueError) as error:
            parser.error(str(error))
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as files:
        binary = str(Path(tmp)/'counter')
        flags = shlex.split(subprocess.check_output(['root-config','--cflags','--libs'],text=True))
        subprocess.run([os.environ.get('CXX','c++'),'-O2',str(ROOT/'pipeline/analyze/acceptance.cpp'),
                        *flags, '-o',binary],check=True)
        staged = [Path(files.enter_context(tempfile.TemporaryDirectory(dir=path.parent))) / 'output'
                  for path in outputs]
        command = [binary, str(staged[0])]
        if args.projections is not None:
            command.extend(['--projections', str(staged[1])])
        cuts = Selection.from_args(args)
        command.extend(cuts.scanner())
        if args.manifest is None:
            paths = inputs(args.analyzed, args.pilot)
            subprocess.run([*command, *paths], check=True)
        else:
            input_list = Path(tmp) / 'inputs'
            input_list.write_text('\n'.join([str(expected), str(len(tunes)), rule, *tunes, *paths]) + '\n',
                                  encoding='utf-8')
            result = subprocess.run([*command, '--input-list', str(input_list)])
            if result.returncode:
                parser.exit(result.returncode)
        with ExitStack() as rollback:
            for source, target in zip(staged, outputs):
                os.link(source, target)
                rollback.callback(target.unlink)
            rollback.pop_all()
        receipt = dict(selection=cuts.metadata(), pilot=args.pilot, shards=len(paths), sha256=digest(output))
        if args.projections is not None:
            receipt['projections_sha256'] = digest(outputs[1])
        if args.manifest is not None:
            receipt['manifest_sha256'] = args.manifest_sha
        print(json.dumps(receipt))


if __name__ == '__main__':
    main()
