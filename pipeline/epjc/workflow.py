"""Portable, standalone paper package. Only build needs plotting and TeX."""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from . import paper

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = 'hf_paper_supplement_v1'
REQUIRED = {'balance.json.gz', 'supplement.pdf', 'supplement.tex', 'suggested-results.tex',
            'plots/integrated.pdf', 'plots/baryon-evolution.pdf', 'plots/trigger-ratio.pdf',
            'tables/partners.csv', 'tables/closure.csv', 'tables/corrections.csv', 'tables/ratios.csv'}


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def inventory(root):
    files = {}
    for path in root.rglob('*'):
        if path.is_symlink():
            raise ValueError('Unexpected symlink: '+str(path))
        if path.is_dir() or path == root/'manifest.json':
            continue
        if not path.is_file() or not path.stat().st_size:
            raise ValueError('Invalid member: '+str(path))
        files[path.relative_to(root).as_posix()] = digest(path)
    if not REQUIRED.issubset(files):
        raise ValueError('Incomplete supplement: '+str(REQUIRED - files.keys()))
    return files


def verify(root, pin):
    manifest = root/'manifest.json'
    if root.is_symlink() or manifest.is_symlink() or digest(manifest) != pin:
        raise ValueError('Untrusted paper manifest')
    data = json.loads(manifest.read_text())
    if data['schema'] != SCHEMA or data['files'] != inventory(root):
        raise ValueError('Paper package differs from the manifest')
    with gzip.open(root/'balance.json.gz') as f:
        result = json.load(f)
    if result['mode'] != 'full_flavour' or result['source'] != data['source']:
        raise ValueError('Incorrect balance provenance')


def diagnostics(product, data, args):
    """Produce matched exploratory comparisons from the same signed counts."""
    from .standardize import rows

    def write(name, records):
        with (product/'tables'/name).open('x', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(records[0]))
            writer.writeheader()
            writer.writerows(records)

    write('standardized.csv', rows(data))
    if not (args.study or args.controls):
        return
    from .inference import infer
    from .control_plot import write_controls
    if args.study:
        from .controls import from_study
        controls = from_study(data, args.study, args.control_sha)
    else:
        if args.controls.is_symlink() or digest(args.controls) != args.control_sha:
            raise ValueError('controls digest mismatch')
        with gzip.open(args.controls, 'rt') as stream:
            controls = json.load(stream)
    write('inference.csv', list(infer(data, controls)))
    with gzip.GzipFile(str(product/'controls.json.gz'), 'xb', mtime=0) as stream:
        stream.write(json.dumps(controls, separators=(',', ':'), sort_keys=True,
                                allow_nan=False).encode())
    import matplotlib
    matplotlib.use('Agg')
    write_controls(product/'tables/inference.csv', product/'plots')


def build(args):
    dest = args.output.absolute()
    if dest.exists() or dest.is_symlink() or ROOT in dest.resolve().parents:
        raise ValueError('Choose a fresh output directory outside the checkout')
    with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
        work = Path(scratch)
        parent = work/'balance.json'
        if args.action == 'run':
            cmd = [sys.executable, '-B', str(ROOT/'hadronization'), 'epjc-balance',
                   '--output', str(parent)]
            for name in ('numerical_dir', 'numerical_sha', 'merged_index', 'merged_sha'):
                cmd.extend(['--'+name.replace('_','-'), str(getattr(args,name))])
            subprocess.run(cmd, cwd=ROOT, check=True)
        else:
            if digest(args.balance) != args.sha256:
                raise ValueError('Balance digest mismatch')
            reader = gzip.open if args.balance.suffix == '.gz' else open
            with reader(args.balance,'rb') as f:
                parent.write_bytes(f.read())
        data = json.loads(parent.read_bytes())
        if data['mode'] != 'full_flavour':
            raise ValueError('Full flavour including mixed channels is required')
        product = work/'product'
        subprocess.run([sys.executable, '-B', '-m', 'pipeline.epjc.presentation',
                        str(parent), str(product)], cwd=ROOT, check=True)
        diagnostics(product, data, args)
        paper.build(product)
        with gzip.GzipFile(str(product/'balance.json.gz'), 'xb', mtime=0) as f:
            f.write(parent.read_bytes())
        manifest = product/'manifest.json'
        manifest.write_text(json.dumps(dict(schema=SCHEMA, source=data['source'],
                                             files=inventory(product)), sort_keys=True, indent=2))
        pin = digest(manifest)
        verify(product, pin)
        product.rename(dest)
        print('Verified supplement manifest SHA256', pin)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='hadronization paper')
    sub = parser.add_subparsers(dest='action', required=True)
    replay = sub.add_parser('reproduce', help='replay the retained paper and derive full A-D')
    replay.add_argument('--output', required=True, type=Path)
    replay.add_argument('--numerical-dir', type=lambda s: Path(s).absolute())
    replay.add_argument('--numerical-sha')
    replay.add_argument('--compute-only', action='store_true', help='leave TeX compilation for paper build')
    run = sub.add_parser('run', help='derive from an authenticated reduction and merge')
    for name in ('numerical-dir','merged-index'):
        run.add_argument('--'+name, type=lambda s: Path(s).absolute(), required=True)
    for name in ('numerical-sha','merged-sha'):
        run.add_argument('--'+name, required=True)
    build_cmd = sub.add_parser('build', help='render from an authenticated full balance JSON')
    build_cmd.add_argument('--balance', type=Path, required=True)
    build_cmd.add_argument('--sha256', required=True)
    for command in (run,build_cmd):
        command.add_argument('--output', type=Path, required=True)
    for command in (replay, run, build_cmd):
        controls = command.add_mutually_exclusive_group()
        controls.add_argument('--study', type=lambda s: Path(s).absolute(),
                              help='verified default study with all three profiles')
        controls.add_argument('--controls', type=lambda s: Path(s).absolute(),
                              help='rebuild from a saved controls.json.gz')
        command.add_argument('--control-sha', help='trusted study manifest or controls SHA256')
    check = sub.add_parser('verify')
    check.add_argument('directory', type=Path)
    check.add_argument('--manifest-sha', required=True)
    args = parser.parse_args(argv)
    if args.action != 'verify':
        supplied = bool(args.study or args.controls)
        if supplied != bool(args.control_sha) or (supplied and getattr(args, 'compute_only', False)):
            parser.error('pair --study or --controls with --control-sha for a rendered supplement')
    if args.action == 'reproduce':
        from .replay import reproduce
        reproduce(args)
    elif args.action == 'verify':
        verify(args.directory, args.manifest_sha)
        print('Paper package verified')
    else:
        build(args)
    return 0
