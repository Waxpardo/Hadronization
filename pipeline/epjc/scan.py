"""Build the acceptance counter and scan authenticated HF_RUN3_V1 shards."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from .workflow import ROOT, digest


def inputs(base, pilot):
    inventory = ROOT/'data/analyzed-inventory.json'
    pins = json.loads((ROOT/'data/bulk-storage.json').read_text())['inventory_pins']
    if digest(inventory) != pins['data/analyzed-inventory.json']:
        raise ValueError('Analyzed inventory differs')
    records = json.loads(inventory.read_text())['files']
    if [s['ordinal'] for s in records] != list(range(323)):
        raise ValueError('Shard coverage differs')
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('analyzed', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--pilot', action='store_true', help='First shard only, for technical checks')
    args = parser.parse_args()
    output = args.output.absolute()
    if (output.is_symlink() or output.exists() or ROOT in output.resolve().parents
            or args.analyzed.resolve() in output.resolve().parents):
        parser.error('Output must be new and outside the checkout and input directory')
    with tempfile.TemporaryDirectory() as tmp:
        binary = str(Path(tmp)/'counter')
        flags = shlex.split(subprocess.check_output(['root-config','--cflags','--libs'],text=True))
        subprocess.run([os.environ.get('CXX','c++'),'-O2',str(ROOT/'pipeline/epjc/acceptance.cpp'),
                        *flags, '-o',binary],check=True)
        paths = inputs(args.analyzed, args.pilot)
        subprocess.run([binary,str(output),*paths],check=True)
        print(json.dumps(dict(pilot=args.pilot, shards=len(paths),sha256=digest(output))))


if __name__ == '__main__':
    main()
