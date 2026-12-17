"""Public CLI for the published EPJC balancing-yield calculation."""
import argparse
import hashlib
import json
import os
import sys
from tempfile import TemporaryDirectory
from pathlib import Path

from pipeline.epjc.analysis import build
from pipeline.epjc.extract_mixed import extract
from pipeline.epjc.published import read_fresh, read_published
from pipeline.epjc.supplement import PIN
from pipeline.results import open_results

ROOT=Path(__file__).resolve().parents[2]


def main(argv=None):
    p=argparse.ArgumentParser(prog='hadronization epjc-balance',description='Compute signed balancing yields and joint block-deletion ratios.')
    p.add_argument('--results')
    p.add_argument('--result-manifest-sha256')
    p.add_argument('--mixed-input',type=Path)
    p.add_argument('--mixed-sha256')
    p.add_argument('--numerical-dir', type=Path)
    p.add_argument('--numerical-sha', help='independent SHA-256 of package-manifest.json')
    p.add_argument('--merged-index', type=Path)
    p.add_argument('--merged-sha', help='independent SHA-256 of the merged index')
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args(argv)
    fresh_options = (args.numerical_dir, args.numerical_sha, args.merged_index, args.merged_sha)
    fresh = any(option is not None for option in fresh_options)
    if fresh and any(option is None for option in fresh_options):
        p.error('fresh mode requires --numerical-dir, --numerical-sha, --merged-index and --merged-sha')
    if fresh and any(option is not None for option in
                     (args.results, args.result_manifest_sha256, args.mixed_input, args.mixed_sha256)):
        p.error('fresh mode cannot be combined with results or mixed-input options')
    catalog = ROOT / 'config/heavy-catalog.json'
    recipe = ROOT / 'config/trigger-comparison.json'
    try:
        if args.output.is_symlink() or args.output.exists() or not args.output.parent.is_dir():
            raise ValueError('output must be a fresh file in an existing directory')
        if fresh:
            destination = args.output.resolve()
            for parent in (args.numerical_dir, args.merged_index.parent):
                if parent.resolve() in destination.parents:
                    raise ValueError('output is inside a protected fresh parent directory')
            data, value = read_fresh(args.numerical_dir, args.numerical_sha, args.merged_sha)
            with TemporaryDirectory(prefix='epjc-balance-') as scratch:
                mixed = extract(Path(scratch), args.merged_index, args.merged_sha, value)
                output = build(data, catalog, recipe, mixed, PIN)
            output['source'].update(numerical_package_manifest_sha256=args.numerical_sha,
                                    merged_index_sha256=args.merged_sha,
                                    scientific_request_sha256=value['scientific_request_sha256'])
        else:
            saved = open_results(args.results if args.results is not None else 'published',
                                 args.result_manifest_sha256)
            saved.guard_write_destinations(args.output)
            data = read_published(saved.file('numerical/numerics.root'))
            output = build(data, catalog, recipe, args.mixed_input, args.mixed_sha256)
            output['source']['result_manifest_sha256'] = saved.manifest_sha
        output['source']['implementation_sha256']={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in ('hadronization','pipeline/epjc/estimator.py','pipeline/epjc/published.py','pipeline/epjc/supplement.py','pipeline/epjc/analysis.py','pipeline/epjc/cli.py')}
        if fresh:
            name = 'pipeline/epjc/extract_mixed.py'
            output['source']['implementation_sha256'][name] = hashlib.sha256(
                (ROOT / name).read_bytes()).hexdigest()
        encoded=json.dumps(output,sort_keys=True,allow_nan=False,separators=(',',':'))+'\n'
        with args.output.open('x',encoding='utf-8') as f:
            f.write(encoded);f.flush();os.fsync(f.fileno())
        print(json.dumps({'schema':output['schema'],'mode':output['mode'],'output':str(args.output),'groups':len(output['observables']),'comparisons':len(output['comparisons'])}))
        return 0
    except (OSError,ValueError,TypeError,KeyError,ImportError) as e:
        print('ERROR: '+str(e),file=sys.stderr);return 2


if __name__=='__main__':
    sys.exit(main())
