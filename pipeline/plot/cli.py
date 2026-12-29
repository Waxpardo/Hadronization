"""One page selection interface for saved ROOT packages and verified studies."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from pipeline.files import ROOT, sha
from pipeline.results import open_results
from pipeline.reduce.balance.controls import PROFILES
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
    from pipeline.plot.study import render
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
    from pipeline.plot.study import catalogue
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
        description='List, render or verify reference and tune-study figures.',
        epilog='Low-level commands: render-cold, verify-render-cold, verify-historical, verify-review-packet.')
    sub = top.add_subparsers(dest='action', required=True)
    listing, drawing, verify = (sub.add_parser(action) for action in ('list', 'render', 'verify'))
    for cmd in (listing, drawing, verify):
        cmd.add_argument('--results', default='published', help='published or a study or package directory')
        cmd.add_argument('--sha256', '--result-manifest-sha256', help='trusted input manifest digest')
        cmd.add_argument('--plot-config', type=Path, help='ROOT presentation settings')
    for cmd in (listing, drawing):
        study_filters(cmd)
        cmd.set_defaults(list=cmd is listing, all_pages=True)
    listing.add_argument('--legacy-roles', action='store_true', help='group the signed reference pages together')
    drawing.add_argument('--output', required=True, type=Path)
    selection = drawing.add_mutually_exclusive_group()
    page_option(selection)
    selection.add_argument('--role', action='append', help='figure role from plot list, repeatable')
    verify.add_argument('directory', type=Path, help='directory emitted by plot render')
    verify.add_argument('--figure-sha', required=True, help='rendered manifest SHA-256')
    for cmd in (drawing, verify):
        cmd.add_argument('--work-dir', type=Path, help='optional reusable ROOT build directory')
    return top


def study_plot(args, record):
    if args.plot_config or getattr(args, 'role', None) or getattr(args, 'work_dir', None):
        raise ValueError('study figures use --page with the reference theme, without ROOT role or build options')
    if getattr(args, 'legacy_roles', False):
        raise ValueError('--legacy-roles applies to saved reference figures only')
    if args.action == 'verify':
        from pipeline.plot.study import verify_figures
        receipt = verify_figures(args.directory, args.figure_sha, args.sha256)
        print('Verified figure pairs', len(receipt['image_pairs']))
    else:
        study_views(args, Path(args.results), record)


def saved_plot(args):
    if any(getattr(args, field, None) for field in ('tune', 'profile', 'reference')):
        raise ValueError('tune, profile and reference selection require a tune study')
    if args.action == 'list':
        saved = open_results(args.results, args.sha256)
        if hasattr(saved, 'role_listing'):
            roles = saved.role_listing(style=args.plot_config)
        else:
            if args.plot_config:
                raise ValueError('the saved page list is fixed. Use --plot-config with plot render')
            roles = saved.figure_roles(legacy=args.legacy_roles, live=True)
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
        option, selection = ('--role', args.role) if args.role else ('--page', args.page)
        for value in selection or ():
            cmd.extend([option, value])
    with TemporaryDirectory(prefix='hadronization-') as tmp:
        status = subprocess.run(cmd + ['--work-dir', str(args.work_dir or tmp)]).returncode
    if not status and not verifying:
        print('Figure manifest SHA256', sha(destination/'manifest.json'))
    return status


def main(argv):
    from pipeline import study
    top = parser()
    args = top.parse_args(argv)
    try:
        if args.results != 'published' and not (Path(args.results)/'definition.json').exists():
            if not args.sha256:
                raise ValueError('supply --sha256 from the verified run for external results')
            directory = Path(args.results)
            metadata = study.read(directory/'manifest.json', args.sha256)
            if metadata['schema'] in (study.SCHEMA, 'hadronization_study_v1'):
                check = study.verify if args.action == 'verify' else study.verified_manifest
                return study_plot(args, check(directory, args.sha256))
        return saved_plot(args)
    except (ValueError, ImportError, OSError, KeyError, TypeError, RuntimeError) as exc:
        top.error(str(exc))
