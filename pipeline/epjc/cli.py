"""Public CLI for the published EPJC balancing-yield calculation."""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from pipeline.epjc.analysis import build
from pipeline.epjc.published import read_published
from pipeline.results import open_results

ROOT=Path(__file__).resolve().parents[2]


def main(argv=None):
    p=argparse.ArgumentParser(prog='hadronization epjc-balance',description='Compute signed balancing yields and joint block-deletion ratios from the published sample.')
    p.add_argument('--results',default='published')
    p.add_argument('--result-manifest-sha256')
    p.add_argument('--mixed-input',type=Path)
    p.add_argument('--mixed-sha256')
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args(argv)
    try:
        saved=open_results(args.results,args.result_manifest_sha256)
        saved.guard_write_destinations(args.output)
        if args.output.is_symlink() or args.output.exists() or not args.output.parent.is_dir():
            raise ValueError('output must be a fresh file in an existing directory')
        data=read_published(saved.file('numerical/numerics.root'))
        output=build(data,ROOT/'config/heavy-catalog.json',ROOT/'config/trigger-comparison.json',args.mixed_input,args.mixed_sha256)
        output['source']['result_manifest_sha256']=saved.manifest_sha
        output['source']['implementation_sha256']={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in ('hadronization','pipeline/epjc/estimator.py','pipeline/epjc/published.py','pipeline/epjc/supplement.py','pipeline/epjc/analysis.py','pipeline/epjc/cli.py')}
        encoded=json.dumps(output,sort_keys=True,allow_nan=False,separators=(',',':'))+'\n'
        with args.output.open('x',encoding='utf-8') as f:
            f.write(encoded);f.flush();os.fsync(f.fileno())
        print(json.dumps({'schema':output['schema'],'mode':output['mode'],'output':str(args.output),'groups':len(output['observables']),'comparisons':len(output['comparisons'])}))
        return 0
    except (OSError,ValueError,TypeError,KeyError,ImportError) as e:
        print('ERROR: '+str(e),file=sys.stderr);return 2


if __name__=='__main__':
    sys.exit(main())
