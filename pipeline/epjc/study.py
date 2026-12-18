"""Run equal-exposure heavy-flavour analyses from authenticated samples."""
import argparse
import json
import platform
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile

from .selection import Selection, options, selection, check_recipes, RECIPES
from .sample import analyse, fixed_edges
from pipeline.dataset import ROOT, sha as digest, unique_mapping
from .controls import PROFILES

SCHEMA = 'hadronization_tune_study_v2'


def provenance():
    # Limit numerical identity to the intake, scan, reductions and contrast exports.
    sources = [ROOT/'pipeline'/path for path in (
        'dataset.py', 'generate/physics.hpp', 'generate/study_contract.hpp',
        'analyze/intake.py', 'analyze/intake.cpp', 'reduce/projection.py',
        'reduce/baryon_meson_comparison.py', 'reduce/family.py', 'epjc/acceptance.cpp',
        *(f'epjc/{name}.py' for name in ('study', 'analysis', 'compare', 'controls', 'estimator',
                                        'projections', 'projection_compare', 'sample', 'scan',
                                        'selection', 'supplement')))]
    return dict(python=platform.python_version(),
                root=subprocess.check_output(['root-config','--version'],text=True).strip(),
                recipes=RECIPES,
                sources={str(p.relative_to(ROOT)):digest(p) for p in sources})


def read(path, pin):
    if path.is_symlink() or digest(path) != pin:
        raise ValueError(f'input digest mismatch for {path}')
    return json.loads(path.read_bytes(), object_pairs_hook=unique_mapping)


def independent_manifest(source, pin):
    """Bridge a completed, pinned independent sample to ordinary raw intake."""
    from pipeline import dataset
    definition, _ = dataset.read_definition(source, pin)
    path = dataset.artifact_path(source, 'receipts/generate.json')
    receipt_sha = digest(path)
    if dataset.stage_status(source, pin, through='generate')['generate']['state'] != 'valid':
        raise ValueError('expected complete verified independent generation')
    receipt = read(path, receipt_sha)
    ordinals = {r['name']: r['ordinal'] for r in definition['tunes']}
    return dict(tunes=list(ordinals), definition_sha256=pin, generation_sha256=receipt_sha,
                files=[dict(tune=s['tune'], tune_ordinal=ordinals[s['tune']], path=s['raw_path'],
                            sha256=receipt['artifacts'][s['raw_path']], events=s['successful_events'])
                       for s in definition['sources']])


def published_manifest():
    """Bridge the immutable accepted v7 ledger to ordinary raw intake."""
    path = ROOT / 'data/raw_manifest.jsonl'
    pin = '5f354cbc9e0bdfb7ead07adb341d74e4c98f14709d873f8f247585912e2df247'
    if digest(path) != pin:
        raise ValueError('accepted raw ledger differs')
    sources = [json.loads(line) for line in path.read_text().splitlines()]
    return dict(tunes=list(dict.fromkeys(s['tune'] for s in sources)),
                files=[dict(tune=s['tune'], path=s['raw_storage_key'], sha256=s['raw_sha256'],
                            events=s['successful_events'], block=s['block']) for s in sources])


def published_analyzed():
    """Use the accepted ROOT shard hashes with the generic analyzed reader."""
    from .scan import published_shards
    return dict(tunes=['MONASH', 'JUNCTIONS', 'CLOSEPACKING'],
                expected_events_per_tune=100_000_000, block_rule='fixed',
                files=[dict(path=r['root']['name'], sha256=r['root']['sha256'])
                       for r in published_shards()])


def inventory(directory):
    files = {}
    for file in directory.iterdir():
        if file.is_symlink() or not file.is_file() or not file.stat().st_size:
            raise ValueError(f'invalid study member {file.name}')
        if file.name != 'manifest.json':
            files[file.name] = digest(file)
    return files


def verify(directory, pin):
    manifest = read(directory / 'manifest.json', pin)
    if (manifest['schema'] not in (SCHEMA, 'hadronization_study_v1') or manifest['files'] != inventory(directory)
            or not manifest['profiles']):
        raise ValueError('invalid or changed study')
    if manifest['schema'] == SCHEMA:
        selection(manifest)
        required = {'input.json'}
        if manifest['input_kind'] == 'raw':
            required.add('analyzed.json')
        if manifest['projection_counts_sha256'] is not None:
            required.add('projections.json')
            if manifest['reference'] is not None:
                required.add('projection-comparisons.csv')
        for profile in manifest['profiles']:
            required.update((f'balance-{profile}.csv', f'balance-{profile}.json'))
        if (required != manifest['files'].keys()
                or len(set(manifest['profiles'])) != len(manifest['profiles'])):
            raise ValueError('study members differ from request')
        if (manifest['files'].get('input.json') != manifest['input_sha256']
                or manifest['files'].get('analyzed.json', manifest['input_sha256']) != manifest['analyzed_sha256']):
            raise ValueError('inconsistent input provenance')
    for profile in manifest['profiles']:
        if profile not in PROFILES:
            raise ValueError('invalid profile')
        for suffix in ('json', 'csv'):
            if f'balance-{profile}.{suffix}' not in manifest['files']:
                raise ValueError('missing profile')
    return manifest


def stage(*args):
    subprocess.run([sys.executable, '-B', str(ROOT / 'hadronization'), *map(str, args)],
                   check=True, cwd=ROOT)


def cross_check(balance, projections):
    """Join independent projection and signed-count paths at common observables."""
    if set(projections['tunes']) != set(balance['tunes']):
        raise ValueError('projection tune domain differs')
    for tune, data in balance['tunes'].items():
        other = projections['tunes'][tune]
        for field in ('block_events', 'thresholds', 'boundary_reasons'):
            if data[field] != other[field]:
                raise ValueError(f'{tune} projection {field} differs')
        if sum(data['block_events']) != balance['events_per_tune']:
            raise ValueError('wrong block exposure')
        if balance['acceptance'] != selection(projections).name():
            continue
        by_channel = {(p['trigger_pdg'], p['associate_pdg']): p['blocks_os_ss_trigger']
                      for p in data['partners'] if p['class_id'] == 0}
        angular = {}
        for point in other['correlations']:
            if not point['os_associate'] or point['component'] != 'OS_MINUS_SS':
                continue
            key = point['trigger'], point['os_associate']
            if point['denominator'] != sum(b[2] for b in by_channel[key]):
                raise ValueError(f'{tune} inconsistent angular exposure for {key}')
            angular[key] = angular.get(key, 0) + point['numerator']
        if not angular:
            raise ValueError('missing identified angular projections')
        for key, net in angular.items():
            if net != sum(os - ss for os, ss, _ in by_channel[key]):
                raise ValueError(f'{tune} integrated angular yield differs for {key}')


def run(args):
    dest = args.output.absolute()
    windows = Selection.from_args(args)
    check_recipes()
    if args.fixed_nch is not None:
        fixed_edges(args.fixed_nch)
    source = (args.raw or args.analyzed).resolve(strict=True)
    if (not source.is_dir() or dest.exists() or dest.is_symlink()
            or ROOT in dest.resolve().parents or source in dest.resolve().parents):
        raise ValueError('choose a new output outside the checkout and input directory')
    if args.figures is not None:
        output = args.figures
        if (output.exists() or output.is_symlink() or not output.parent.is_dir()
                or output.resolve() == dest.resolve() or ROOT in output.resolve().parents
                or source in output.resolve().parents or dest.resolve() in output.resolve().parents):
            raise ValueError('choose a new figure output outside the checkout, input and numerical study')
    if args.definition_sha:
        if not args.raw or args.manifest or args.sha256 or args.published:
            raise ValueError('use --definition-sha with only --raw SAMPLE_DIRECTORY')
        definition = independent_manifest(source, args.definition_sha)
    elif args.published:
        if args.manifest or args.sha256:
            raise ValueError('--published uses the accepted ledger or inventory')
        if windows.activity not in (1, 4):
            raise ValueError('accepted sample stores only |eta| <= 1 and 4 charged counts. '
                             'Other activity windows require complete per-event charged inputs')
        definition = published_manifest() if args.raw else published_analyzed()
    else:
        if not args.manifest or not args.sha256:
            raise ValueError('provide --manifest and its trusted --sha256')
        definition = read(args.manifest, args.sha256)
    if args.reference is not None and (args.reference not in definition['tunes'] or len(definition['tunes'])<2):
        raise ValueError('a comparison needs at least two tunes and a known reference')
    if args.events_per_tune is not None and (not args.raw or args.events_per_tune < 1):
        raise ValueError('positive prefix lengths apply to raw inputs only')
    if len(set(args.profiles)) != len(args.profiles):
        raise ValueError('duplicate profile')
    print('Study selection', json.dumps(dict(
        projections=None if args.balance_only else windows.metadata(),
        balance={i: windows.profile(i).metadata() for i in args.profiles},
        tunes=definition['tunes'], reference=args.reference)), flush=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp)
        product = work / 'product'
        product.mkdir()
        manifest = product / 'input.json'
        if args.published or args.definition_sha:
            manifest.write_text(json.dumps(definition, sort_keys=True))
        else:
            manifest.write_bytes(args.manifest.read_bytes())
            if digest(manifest) != args.sha256:
                raise ValueError('input manifest changed')
        initial_pin = digest(manifest)
        if args.raw:
            analyzed = work / 'analyzed'
            extra = ['--events-per-tune', args.events_per_tune] if args.events_per_tune else []
            stage('intake', '--raw', source, '--manifest', manifest, '--manifest-sha',
                  initial_pin, '--output', analyzed, '--activity-eta='+windows.activity_label, *extra)
            source, manifest = analyzed, analyzed / 'manifest.json'
            shutil.copyfile(manifest,product/'analyzed.json')
            print('Analyzed bytes', sum(p.stat().st_size for p in source.iterdir()), flush=True)
        info = read(manifest, digest(manifest))
        tunes, size = info['tunes'], info['expected_events_per_tune']
        if tunes != definition['tunes'] or (args.events_per_tune and args.events_per_tune != size):
            raise ValueError('intake returned a different sample')
        counts = work / 'counts.tsv'
        sidecar = work / 'projections.tsv'
        stage('balance-scan', source, counts, '--manifest', manifest, '--manifest-sha',
              digest(manifest), *windows.cli(), *([] if args.balance_only else ['--projections', sidecar]))
        count_pin = digest(counts)
        if not args.balance_only:
            stage('projections', '--input', sidecar, '--sha256', digest(sidecar),
                  '--output', product / 'projections.json',
                  *(['--fixed-nch', *args.fixed_nch] if args.fixed_nch else []))
            projections = json.loads((product/'projections.json').read_bytes())
            if selection(projections) != windows:
                raise ValueError('scanner projection windows differ from request')
            if args.reference:
                from .projection_compare import export
                export(projections, args.reference, product / 'projection-comparisons.csv')
        for profile in args.profiles:
            parent = product / f'balance-{profile}.json'
            with counts.open(encoding='utf8',newline='') as stream:
                balance = analyse(stream, tunes, size, profile, args.fixed_nch)
            if profile == args.profiles[0]:
                for name, sample in balance['tunes'].items():
                    if len(set(sample['block_events'])) != 1:
                        print(f'Warning: {name} has unequal blocks. Jackknife errors are withheld.',
                              file=sys.stderr)
            balance['counts_sha256'] = count_pin
            with parent.open('x') as stream:
                json.dump(balance, stream, separators=(',', ':'), allow_nan=False)
            if (balance['acceptance'] != windows.profile(profile).name()
                    or balance['activity'] != windows.field):
                raise ValueError('scanner balance windows differ from request')
            if not args.balance_only:
                cross_check(json.loads(parent.read_bytes()), projections)
            del balance
            stage('compare', '--balance', parent, '--sha256', digest(parent),
                  '--output', parent.with_suffix('.csv'),
                  *(['--reference='+args.reference] if args.reference else []))
        record = dict(schema=SCHEMA, software=provenance(), input_sha256=initial_pin, analyzed_sha256=digest(manifest),
                      counts_sha256=count_pin, tunes=tunes, events_per_tune=size,
                      selection=windows.metadata(), reference=args.reference, profiles=args.profiles, fixed_nch=args.fixed_nch,
                      block_rule=info.get('block_rule', 'fixed'),
                      projection_counts_sha256=None if args.balance_only else digest(sidecar),
                      events_requested=args.events_per_tune, published=args.published,
                      input_kind='raw' if args.raw else 'analyzed',
                      files=inventory(product))
        target = product / 'manifest.json'
        target.write_text(json.dumps(record, indent=2, sort_keys=True))
        pin = digest(target)
        record = verify(product, pin)
        product.rename(dest)
        print('Verified study manifest SHA256', pin, flush=True)
    if args.figures is not None:
        save_plots(dest, record, pin, args.figures, pages=args.pages, all_pages=True)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='hadronization study', description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    run_cmd = sub.add_parser('run', help='build a portable study from a raw or analyzed sample',
        description='Compare equal accepted event counts per tune. Use ten equal blocks for errors.',
        epilog='For the fixed paper replay use ./hadronization run --paper --help.')
    options(run_cmd)
    source = run_cmd.add_mutually_exclusive_group(required=True)
    source.add_argument('--raw', type=Path)
    source.add_argument('--analyzed', type=Path)
    run_cmd.add_argument('--manifest', type=Path)
    run_cmd.add_argument('--sha256')
    run_cmd.add_argument('--definition-sha', help='trusted definition SHA256 for --raw SAMPLE_DIRECTORY')
    run_cmd.add_argument('--published', action='store_true', help='use bundled accepted raw ledger or analyzed inventory')
    run_cmd.add_argument('--events-per-tune', type=int, help='equal raw prefix for a technical study')
    run_cmd.add_argument('--reference')
    run_cmd.add_argument('--profiles', type=int, choices=PROFILES, nargs='+', default=[0],
        help='balance windows: 0 requested, 1 all associates, 2 both all. Projections use requested cuts.')
    run_cmd.add_argument('--balance-only', action='store_true')
    run_cmd.add_argument('--fixed-nch', type=int, nargs=10, metavar='N')
    run_cmd.add_argument('--output', type=Path, required=True)
    run_cmd.add_argument('--figures', type=Path, help='render all or selected pages to a separate new directory or .pdf after verification')
    run_cmd.add_argument('--page', dest='pages', metavar='STEM', action='append',
                         help='exact figure stem, repeatable with --figures')
    figures = sub.add_parser('verify-figures', help='verify a paired figure directory and its receipt')
    figures.add_argument('directory', type=Path)
    figures.add_argument('--sha256', required=True, help='trusted figures/manifest.json SHA-256')
    figures.add_argument('--study-sha256', help='also require this input study digest')
    for name in ('verify', 'inspect', 'plot', 'contrasts'):
        cmd = sub.add_parser(name)
        cmd.add_argument('directory', type=Path)
        cmd.add_argument('--sha256', required=True, help='trusted numerical study manifest digest')
        if name == 'contrasts':
            cmd.add_argument('--reference', required=True)
            cmd.add_argument('--output', type=Path, required=True)
        elif name == 'plot':
            plot_options(cmd)
    args = parser.parse_args(argv)
    try:
        if args.command == 'run':
            if args.pages is not None and args.figures is None:
                raise ValueError('--page needs --figures')
            if args.pages and len(args.pages) != len(set(args.pages)):
                raise ValueError('duplicate page')
            run(args)
        elif args.command == 'verify-figures':
            from .study_plot import verify_figures
            receipt = verify_figures(args.directory, args.sha256, args.study_sha256)
            print('Verified figure pairs', len(receipt['image_pairs']), 'for study', receipt['study_sha256'])
        else:
            record = verify(args.directory, args.sha256)
            if args.command == 'contrasts':
                from .projection_compare import export
                if args.directory.resolve() in args.output.resolve().parents:
                    raise ValueError('choose an output outside the verified study')
                key = 'projections.json'
                export(read(args.directory / key, record['files'][key]), args.reference, args.output)
            elif args.command == 'inspect':
                print(json.dumps(record, indent=2))
            elif args.command == 'plot':
                plot(args, record)
            else:
                print('Verified study', args.sha256)
    except (ValueError, TypeError, KeyError, OSError, subprocess.CalledProcessError) as e:
        parser.error(str(e))
    return 0


def plot_options(cmd):
    """Register the same selectors for callers that already dispatch by result kind."""
    action = cmd.add_mutually_exclusive_group(required=True)
    action.add_argument('--list', action='store_true', help='list exact page stems and panel contents')
    action.add_argument('--output', type=Path, help='new figure directory or legacy .pdf summary unless --page or --all-pages is set')
    page = cmd.add_mutually_exclusive_group()
    page.add_argument('--page', dest='pages', action='append', metavar='STEM',
                      help='exact page stem from --list, repeatable for either output format')
    page.add_argument('--all-pages', action='store_true', help='include the full catalogue in a single PDF')
    cmd.add_argument('--tune', dest='tunes', action='append', metavar='NAME',
                     help='select a manifest tune, repeat to compare')
    cmd.add_argument('--profile', dest='profiles', type=int, choices=PROFILES, action='append',
                     help='restrict to a balance profile, repeatable. Omits profile-independent projections')
    cmd.add_argument('--reference', help='selected tune to subtract on overlays. Defaults to the study reference')


def plot(args, record):
    from .study_plot import catalogue
    selectors = dict(pages=args.pages, tunes=args.tunes, profiles=args.profiles, reference=args.reference)
    if args.all_pages and (args.list or args.output.suffix.lower() != '.pdf'):
        raise ValueError('--all-pages applies to a single PDF')
    if args.list:
        rows = [page.metadata() for page in catalogue(args.directory, record, **selectors)]
        for row in rows:
            print(row['stem'], json.dumps(row, ensure_ascii=False), sep='\t')
        return
    save_plots(args.directory, record, args.sha256, args.output, all_pages=args.all_pages, **selectors)


def save_plots(directory, record, study_sha256, output, **selectors):
    from .study_plot import render
    try:
        pin = render(directory, record, output, study_sha256=study_sha256, **selectors)
    except ModuleNotFoundError as exc:
        if exc.name != 'matplotlib':
            raise
        raise ValueError('study plot requires Matplotlib. Use the verified directory on a plotting host.') from exc
    if pin:
        print('Verified figure manifest SHA256', pin)
