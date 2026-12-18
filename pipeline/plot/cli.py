"""One page selection interface for saved ROOT packages and verified studies."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from pipeline.dataset import ROOT, sha
from pipeline.results import open_results
from pipeline.epjc.controls import PROFILES
from .files import page_stem


def page_option(cmd):
    cmd.add_argument('--page', action='append', type=page_stem, metavar='STEM',
                     help='exact stem or filename, repeatable')


def study_filters(cmd):
    cmd.add_argument('--tune', action='append', metavar='NAME', help='select a study tune, repeatable')
    cmd.add_argument('--profile', type=int, choices=PROFILES, action='append',
                     help='restrict to a balance profile, repeatable. Omits independent projections')
    cmd.add_argument('--reference', help='selected tune to subtract on overlays')


def render_study(directory, record, pin, output, *, legacy=False, **selectors):
    from pipeline.epjc.study_plot import render
    try:
        result = render(directory, record, output, study_sha256=pin, **selectors)
    except ModuleNotFoundError as exc:
        if exc.name != 'matplotlib':
            raise
        raise ValueError('study plot requires Matplotlib. Use the verified directory on a plotting host.') from exc
    if result:
        print('Verified figure manifest SHA256' if legacy else 'Figure manifest SHA256', result)


def study_views(args, directory, record, *, legacy=False):
    """Use one selection for both public commands and the legacy summary."""
    from pipeline.epjc.study_plot import catalogue
    filters = dict(tunes=args.tune, profiles=args.profile, reference=args.reference,
                   pages=getattr(args, 'page', None))
    if args.list:
        rows = [page.metadata() for page in catalogue(directory, record, **filters)]
        if legacy:
            for row in rows:
                print(row['stem'], json.dumps(row, ensure_ascii=False), sep='\t')
        else:
            print(json.dumps(rows, indent=2))
    else:
        render_study(directory, record, args.sha256, args.output, legacy=legacy,
                     all_pages=args.all_pages, **filters)



def parser():
    top = argparse.ArgumentParser(prog='hadronization plot',
        description='List, render or verify paper and tune-study figures.',
        epilog='Low-level commands: render-cold, verify-render-cold, verify-historical, verify-review-packet.')
    sub = top.add_subparsers(dest='action', required=True)
    for action in ('list', 'render', 'verify'):
        cmd = sub.add_parser(action)
        cmd.add_argument('--results', default='published', help='published or a study or package directory')
        cmd.add_argument('--sha256', '--result-manifest-sha256', help='trusted input manifest digest')
        cmd.add_argument('--plot-config', type=Path, help='ROOT presentation settings')
        if action == 'verify':
            cmd.add_argument('directory', type=Path, help='directory emitted by plot render')
            cmd.add_argument('--figure-sha', required=True, help='rendered manifest SHA-256')
        else:
            study_filters(cmd)
            cmd.set_defaults(list=action == 'list', all_pages=True)
        if action == 'list':
            cmd.add_argument('--legacy-roles', action='store_true', help='group the signed paper pages together')
        if action == 'render':
            cmd.add_argument('--output', required=True, type=Path)
            page_option(cmd)
            cmd.add_argument('--role', action='append', help='ROOT role including all of its pages')
        if action != 'list':
            cmd.add_argument('--work-dir', type=Path, help='optional reusable ROOT build directory')
    return top


def study_plot(args, record):
    if args.plot_config or getattr(args, 'role', None) or getattr(args, 'work_dir', None):
        raise ValueError('study figures use --page with the paper theme, without ROOT role or build options')
    if getattr(args, 'legacy_roles', False):
        raise ValueError('--legacy-roles applies to saved paper figures only')
    if args.action == 'verify':
        from pipeline.epjc.study_plot import verify_figures
        receipt = verify_figures(args.directory, args.figure_sha, args.sha256)
        print('Verified figure pairs', len(receipt['image_pairs']))
    else:
        study_views(args, Path(args.results), record)


def saved_plot(args, saved):
    from pipeline.epjc.workflow import ROLE
    if any(getattr(args, field, None) for field in ('tune', 'profile', 'reference')):
        raise ValueError('tune, profile and reference selection require a tune study')
    if args.action == 'list':
        if hasattr(saved, 'role_listing'):
            roles = saved.role_listing(style=args.plot_config)
        else:
            roles = saved.figure_roles(legacy=args.legacy_roles)
        print(json.dumps(roles, indent=2, sort_keys=True))
        return
    verifying = args.action == 'verify'
    destination = args.directory if verifying else args.output
    task = 'verify-render-cold' if verifying else 'render-cold'
    cmd = [sys.executable, '-B', str(ROOT/'pipeline/plot/run.py'), task,
           '--results', args.results, '--output', str(destination)]
    if args.sha256:
        cmd.extend(['--result-manifest-sha256', args.sha256])
    if args.plot_config:
        cmd.extend(['--plot-config', str(args.plot_config)])
    if verifying:
        cmd.extend(['--expected-manifest-sha256', args.figure_sha])
    else:
        if args.page and args.role:
            raise ValueError('use --page or --role, not both')
        pages = args.page or []
        if args.role:
            roles = saved.roles() if not hasattr(saved, 'role_listing') else {}
            singles = {Path(p).stem: p for p in roles.get(ROLE, [])}
            if any(role in singles for role in args.role):
                for role in args.role:
                    if role not in singles and role not in roles:
                        raise ValueError('unknown figure role '+role)
                    pages.extend([singles[role]] if role in singles else roles[role])
            else:
                for role in args.role:
                    cmd.extend(['--role', role])
        for page in pages:
            cmd.extend(['--page', page])
    with TemporaryDirectory(prefix='hadronization-') as tmp:
        status = subprocess.run(cmd + ['--work-dir', str(args.work_dir or tmp)]).returncode
    if not status and not verifying:
        print('Figure manifest SHA256', sha(destination/'manifest.json'))
    return status


def main(argv):
    from pipeline.epjc import study
    top = parser()
    args = top.parse_args(argv)
    try:
        if args.results != 'published' and not (Path(args.results)/'definition.json').exists():
            if not args.sha256:
                raise ValueError('supply --sha256 from the verified run for external results')
            directory = Path(args.results)
            metadata = study.read(directory/'manifest.json', args.sha256)
            if metadata['schema'] in (study.SCHEMA, 'hadronization_study_v1'):
                return study_plot(args, study.verify(directory, args.sha256))
        return saved_plot(args, open_results(args.results, args.sha256))
    except (ValueError, ImportError, OSError, KeyError, TypeError, RuntimeError) as exc:
        top.error(str(exc))
