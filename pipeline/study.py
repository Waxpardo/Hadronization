"""Run equal-exposure heavy-flavour analyses from authenticated samples."""
import argparse
from collections import Counter
import csv
import hashlib
import json
import platform
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile

from pipeline.analyze.selection import Selection, options, selection, check_recipes, read_header, RECIPES
from pipeline.dataset import check_digest
from pipeline.reduce.balance.sample import analyse, fixed_edges
from pipeline.reduce.balance.compare import validated_estimates, write_csv
from pipeline.files import ROOT, sha as digest, unique_mapping
from pipeline.plot.cli import page_option, study_filters, study_views, render_study
from pipeline.reduce.balance.controls import PROFILES
from pipeline.reduce.balance.estimator import K

SCHEMA = 'hadronization_tune_study_v2'


def provenance():
    # Limit numerical identity to the intake, scan, reductions and contrast exports.
    check_recipes()
    sources = [ROOT/'pipeline'/path for path in (
        'query/model.py', 'query/support.py', 'generate/independent.py', 'generate/submit.py',
        'dataset.py', 'files.py', 'locations.py', 'generate/physics.hpp', 'generate/study_contract.hpp',
        'analyze/intake.py', 'analyze/intake.cpp', 'reduce/projection.py',
        'reduce/baryon_meson_comparison.py', 'reduce/family.py', 'study.py',
        'analyze/acceptance.cpp', 'analyze/selection.py', 'analyze/scan.py',
        *(f'reduce/balance/{name}.py' for name in ('analysis', 'compare', 'controls', 'estimator',
            'projections', 'projection_compare', 'sample', 'catalog', 'observables')))]
    sources.extend(ROOT/'config'/name for name in (
        'study.json', 'heavy-catalog.json', 'heavy-hadron-classification.json'))
    return dict(python=platform.python_version(),
                root=subprocess.check_output(['root-config','--version'],text=True).strip(),
                recipes=RECIPES.copy(),
                sources={str(p.relative_to(ROOT)):digest(p) for p in sources})


def read(path, pin):
    if path.is_symlink():
        raise ValueError(f'invalid study symlink {path}')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != pin:
        raise ValueError(f'input digest mismatch for {path}')
    return json.loads(raw, object_pairs_hook=unique_mapping)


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
    from pipeline.analyze.scan import published_shards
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


def check_windows(document, requested, profile=None):
    """Custom charged intervals share a field name. Compare the actual bounds."""
    if profile is None:
        if selection(document) != requested:
            raise ValueError('projection windows differ from request')
        return
    expected = requested.profile(profile)
    # Original scans omitted the default window metadata even for profiles 1 and 2.
    actual = selection(document) if 'selection' in document else Selection().profile(profile)
    if (actual != expected or document['acceptance'] != expected.name()
            or document['activity'] != expected.field):
        raise ValueError(f'balance windows differ from request for profile {profile}')


def check_member(document, path, manifest, windows, profile=None):
    """Bind each reduction to its own count stream and the study exposure."""
    check_windows(document, windows, profile)
    if profile is None:
        schema = 'hadronization_sample_projections_v1'
        field, pin = 'projections_sha256', manifest['projection_counts_sha256']
    else:
        schema = 'hadronization_sample_balance_v1'
        field, pin = 'counts_sha256', manifest['counts_sha256']
        if document.get('profile', profile) != profile:
            raise ValueError(f'{path.name} profile differs')
    if document.get('schema') != schema:
        raise ValueError(f'{path.name} schema differs')
    check_digest(pin, field)
    if document.get(field) != pin:
        raise ValueError(f'{path.name} {field} differs')
    tunes = document['tunes']
    names = manifest['tunes']
    if (not isinstance(tunes, dict) or not tunes or not isinstance(names, list)
            or len(tunes) != len(names) or tunes.keys() != set(names)):
        raise ValueError(f'{path.name} tune domain differs')
    size = document['events_per_tune']
    if (type(size) is not int or size < 1 or type(manifest['events_per_tune']) is not int
            or size != manifest['events_per_tune']):
        raise ValueError(f'{path.name} events_per_tune differs')
    cuts = document.get('fixed_nch')
    if cuts != manifest.get('fixed_nch'):
        raise ValueError(f'{path.name} fixed_nch differs')
    edges = [fixed_edges(cuts)] * (K + 1) if cuts is not None else None
    for tune, data in tunes.items():
        blocks = data['block_events']
        if len(blocks) != K or any(type(n) is not int or n < 0 for n in blocks) or sum(blocks) != size:
            raise ValueError(f'{path.name} block exposure differs for {tune}')
        if edges is not None and list(map(tuple, data['thresholds'])) != edges:
            raise ValueError(f'{path.name} fixed thresholds differ for {tune}')


def verified_manifest(directory, pin):
    """Check every member's identity before opening any selected result."""
    manifest = read(directory / 'manifest.json', pin)
    files = inventory(directory)
    profiles = manifest['profiles']
    if manifest['files'] != files or not profiles:
        raise ValueError('invalid or changed study')
    if len(set(profiles)) != len(profiles) or any(i not in PROFILES for i in profiles):
        raise ValueError('invalid or duplicate profile')
    required = {f'balance-{i}.json' for i in profiles}
    include_csv = manifest.get('include_csv', True)
    if type(include_csv) is not bool:
        raise ValueError('invalid study CSV policy')
    if include_csv:
        required.update(f'balance-{i}.csv' for i in profiles)
    if manifest['schema'] == 'hadronization_study_v1':
        if not include_csv or not required <= files.keys():
            raise ValueError('missing profile')
        return manifest
    if manifest['schema'] != SCHEMA:
        raise ValueError('invalid study schema')

    required.add('input.json')
    if manifest['input_kind'] == 'raw':
        required.add('analyzed.json')
    projections = manifest['projection_counts_sha256'] is not None
    if projections:
        required.add('projections.json')
        if include_csv and manifest['reference'] is not None:
            required.add('projection-comparisons.csv')
    if required != files.keys():
        raise ValueError('study members differ from request')
    if (files['input.json'] != manifest['input_sha256']
            or files.get('analyzed.json', files['input.json']) != manifest['analyzed_sha256']):
        raise ValueError('inconsistent input provenance')

    reference = manifest['reference']
    if reference is not None and (reference not in manifest['tunes'] or len(manifest['tunes']) < 2):
        raise ValueError('a comparison needs at least two tunes and a known reference')
    return manifest


def read_member(path, manifest, profile=None):
    """Load only the requested projection or balance, checking the bytes actually used."""
    document = read(path, manifest['files'][path.name])
    if manifest['schema'] == SCHEMA:
        check_member(document, path, manifest, selection(manifest), profile)
    return document


def verify(directory, pin):
    manifest = verified_manifest(directory, pin)
    if manifest['schema'] != SCHEMA:
        return manifest
    for profile in manifest['profiles']:
        balance = read_member(directory / f'balance-{profile}.json', manifest, profile)
        for _ in validated_estimates(balance, manifest['reference']):
            pass
        del balance
    if 'projections.json' in manifest['files']:
        from pipeline.reduce.balance.projection_compare import validated_tables
        projections = read_member(directory / 'projections.json', manifest)
        for data in projections['tunes'].values():
            validated_tables(projections, data)
    return manifest


def stage(*args):
    subprocess.run([sys.executable, '-B', str(ROOT / 'hadronization'), *map(str, args)],
                   check=True, cwd=ROOT)


def check_scan(counts, sidecar, windows):
    """Compare original blocks before the projection export drops trigger deletions."""
    from pipeline.reduce.balance import projections, sample

    def rows(path, header):
        with path.open(encoding='utf8', newline='') as stream:
            reader = csv.reader(stream, delimiter='\t', quoting=csv.QUOTE_NONE)
            if read_header(reader, header) != windows:
                raise ValueError(f'{path.name} windows differ from request')
            yield from reader

    # Profile 0 always shares both cuts. The fine registry assigns mixed
    # charm/beauty states to beauty, whereas balance also counts them for charm.
    shared = {(t, sign*a) for t, pdgs in projections.DOMAINS.items()
              for a in pdgs for sign in (-1, 1)}
    expected = Counter()
    activity = Counter()
    for tune, block, profile, nch, trigger, associate, count in rows(counts, sample.HEADER):
        if profile != '0':
            continue
        b, t, a, n = map(int, (block, trigger, associate, count))
        if t and (not a or (t, a) in shared):
            expected[tune, b, t, a] += n
        # Event counts (t = a = 0) and signed P8 pairs retain the selected Nch bin.
        if t == a == 0 or a in projections.RATIO_SPECIES.get(t, ()):
            activity[tune, b, t, a, int(nch)] += n

    actual = Counter()
    marginal = windows.marginal
    for tune, block, kind, trigger, associate, bin_id, count in rows(sidecar, projections.HEADER):
        if kind in ('trigger', 'fine_pair'):
            actual[tune, int(block), int(trigger), int(associate)] += int(count)
        elif kind in (marginal, 'ratio_pair'):
            key = tune, int(block), int(trigger), int(associate), int(bin_id)
            if activity.pop(key, 0) != int(count):
                raise ValueError(f'projection and balance {kind} activity differs for {key}')
    if any(activity.values()):
        raise ValueError('projection missing event or signed pair activity counts')
    if actual != expected:
        raise ValueError('projection and balance signed pair or trigger blocks differ')
    return actual


def cross_check(balance, projections, scan_counts):
    """Join independent projection and signed-count paths at common observables."""
    windows = selection(projections)
    if set(projections['tunes']) != set(balance['tunes']):
        raise ValueError('projection tune domain differs')
    for tune, data in balance['tunes'].items():
        other = projections['tunes'][tune]
        if data['block_events'] != other['block_events']:
            raise ValueError(f'{tune} projection block_events differs')
        for field in ('thresholds', 'boundary_reasons'):
            rows = [None if row is None else list(row) for row in data[field]]
            if rows != other[field]:
                raise ValueError(f'{tune} projection {field} differs')
        if sum(data['block_events']) != balance['events_per_tune']:
            raise ValueError('wrong block exposure')
        if balance['acceptance'] != windows.name():
            continue
        check_channels(tune, data['partners'], other['correlations'], scan_counts, windows)


def check_channels(tune, partners, correlations, scan_counts, windows):
    """Integrate each identified angular component at the center and every deletion."""
    from pipeline.reduce.balance.projection_compare import index_table
    from pipeline.reduce.balance.projections import BLOCKS, DOMAINS, complements

    by_channel = {}
    for row in partners:
        t, a = row['trigger_pdg'], row['associate_pdg']
        if row['class_id'] or a not in DOMAINS[t]:
            continue
        blocks = row['blocks_os_ss_trigger']
        expected = [[scan_counts[tune, b, t, p] for p in (a, -a, 0)] for b in BLOCKS]
        if (t, a) in by_channel or blocks != expected:
            raise ValueError(f'{tune} signed pair or trigger blocks differ for {(t, a)}')
        by_channel[t, a] = blocks
    if by_channel.keys() != {(t, a) for t, pdgs in DOMAINS.items() for a in pdgs}:
        raise ValueError(f'{tune} missing signed balance channel')

    angular = {}
    for (t, a, component, _), point in index_table('correlations', correlations, windows).items():
        if not a:  # The summed angular and full-flavour domains differ.
            continue
        if point['denominator'] != sum(b[2] for b in by_channel[t, a]):
            raise ValueError(f'{tune} inconsistent angular exposure for {(t, a)}')
        counts = (point['numerator'], *point['numerator_delete_one'])
        if len(counts) != 1 + len(BLOCKS):
            raise ValueError(f'{tune} incomplete angular deletions for {(t, a, component)}')
        angular.setdefault((t, a, component), []).append(counts)
    for (t, a, component), bins in angular.items():
        os, ss, _ = zip(*by_channel[t, a])
        values = {'OS': os, 'SS': ss, 'OS_MINUS_SS': tuple(o-s for o, s in zip(os, ss))}
        if tuple(map(sum, zip(*bins))) != complements(values[component]):
            raise ValueError(f'{tune} integrated angular {component} differs for {(t, a)}')


def inputs(args, windows):
    dest = args.output.absolute()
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
    if args.reference is not None and (args.reference not in definition['tunes'] or len(definition['tunes']) < 2):
        raise ValueError('a comparison needs at least two tunes and a known reference')
    if args.events_per_tune is not None and (not args.raw or args.events_per_tune < 1):
        raise ValueError('positive prefix lengths apply to raw inputs only')
    if len(set(args.profiles)) != len(args.profiles):
        raise ValueError('duplicate profile')
    return source, definition


def scan(args, windows, source, definition, work, product):
    """Keep raw input, analyzed rows and the accepted scan in one temporary workspace."""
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
    analyzed_pin = digest(manifest)
    info = read(manifest, analyzed_pin)
    tunes, size = info['tunes'], info['expected_events_per_tune']
    if tunes != definition['tunes'] or (args.events_per_tune and args.events_per_tune != size):
        raise ValueError('intake returned a different sample')
    extra = [] if args.balance_only else ['--projections', work / 'projections.tsv']
    stage('balance-scan', source, work / 'counts.tsv', '--manifest', manifest,
          '--manifest-sha', analyzed_pin, *windows.cli(), *extra)
    return info, initial_pin, analyzed_pin


def reduce_counts(args, windows, work, product, record):
    """Use the common scanner output for independent projection and balance checks."""
    counts = work / 'counts.tsv'
    sidecar = work / 'projections.tsv'
    tunes, size, files = record['tunes'], record['events_per_tune'], record['files']
    record['counts_sha256'] = digest(counts)
    record['projection_counts_sha256'] = None
    if not args.balance_only:
        from pipeline.reduce.balance.projection_compare import export
        projection_pin = record['projection_counts_sha256'] = digest(sidecar)
        scan_counts = check_scan(counts, sidecar, windows)
        stage('projections', '--input', sidecar, '--sha256', projection_pin,
              '--output', product / 'projections.json',
              *(['--fixed-nch', *args.fixed_nch] if args.fixed_nch else []))
        path = product/'projections.json'
        raw = path.read_bytes()
        files[path.name] = hashlib.sha256(raw).hexdigest()
        projections = json.loads(raw, object_pairs_hook=unique_mapping)
        del raw
        check_member(projections, path, record, windows)
        destination = product / 'projection-comparisons.csv' if args.reference and args.include_csv else None
        export(projections, args.reference, destination)
        if destination:
            files[destination.name] = digest(destination)
    for profile in args.profiles:
        parent = product / f'balance-{profile}.json'
        with counts.open(encoding='utf8',newline='') as stream:
            balance = analyse(stream, tunes, size, profile, args.fixed_nch, requested=windows)
        if profile == args.profiles[0]:
            for name, sample in balance['tunes'].items():
                if len(set(sample['block_events'])) != 1:
                    print(f'Warning: {name} has unequal blocks. Jackknife errors are withheld.',
                          file=sys.stderr)
        balance['counts_sha256'] = record['counts_sha256']
        check_member(balance, parent, record, windows, profile)
        if not args.balance_only:
            cross_check(balance, projections, scan_counts)
        raw = json.dumps(balance, separators=(',', ':'), allow_nan=False).encode()
        files[parent.name] = hashlib.sha256(raw).hexdigest()
        parent.write_bytes(raw)
        del raw
        if args.include_csv:
            destination = parent.with_suffix('.csv')
            write_csv(balance, files[parent.name], destination, args.reference)
            files[destination.name] = digest(destination)
        else:
            for _ in validated_estimates(balance, args.reference):
                pass
        del balance


def run(args):
    dest = args.output.absolute()
    windows = Selection.from_args(args)
    software = provenance()
    source, definition = inputs(args, windows)
    print('Study selection', json.dumps(dict(
        projections=None if args.balance_only else windows.metadata(),
        balance={i: windows.profile(i).metadata() for i in args.profiles},
        tunes=definition['tunes'], reference=args.reference)), flush=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp)
        product = work / 'product'
        product.mkdir()
        info, input_pin, analyzed_pin = scan(args, windows, source, definition, work, product)
        tunes, size = info['tunes'], info['expected_events_per_tune']
        record = dict(
            schema=SCHEMA, software=software, files={'input.json': input_pin},
            input_sha256=input_pin, analyzed_sha256=analyzed_pin,
            tunes=tunes, events_per_tune=size, reference=args.reference,
            selection=windows.metadata(), profiles=args.profiles, fixed_nch=args.fixed_nch,
            block_rule=info.get('block_rule', 'fixed'), events_requested=args.events_per_tune,
            published=args.published, input_kind='raw' if args.raw else 'analyzed',
            include_csv=args.include_csv)
        if args.raw:
            record['files']['analyzed.json'] = analyzed_pin
        reduce_counts(args, windows, work, product, record)
        target = product / 'manifest.json'
        target.write_text(json.dumps(record, indent=2, sort_keys=True))
        pin = digest(target)
        # The reductions above checked each table. Bind the exact validated
        # bytes to the staged inventory without parsing the same tables again.
        record = verified_manifest(product, pin)
        if provenance() != software:
            raise ValueError('study numerical dependencies changed during execution')
        product.rename(dest)
        print('Verified study manifest SHA256', pin, flush=True)
    if args.figures is not None:
        render_study(dest, record, pin, args.figures, pages=args.page, all_pages=True, legacy=True)


def main(argv=None, *, run_prog='hadronization study run'):
    parser = argparse.ArgumentParser(prog='hadronization study', description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    run_cmd = sub.add_parser('run', prog=run_prog, help='build a portable study from a raw or analyzed sample',
        description='Compare equal accepted event counts per tune. Use ten equal blocks for errors.',
        epilog='For the reference campaign use ./hadronization run --replay --help.')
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
    run_cmd.add_argument('--no-csv', dest='include_csv', action='store_false',
                         help='keep full JSON results and defer CSV exports to compare and study contrasts')
    run_cmd.add_argument('--fixed-nch', type=int, nargs=10, metavar='N')
    run_cmd.add_argument('--output', type=Path, required=True)
    run_cmd.add_argument('--figures', type=Path, help='render all or selected pages to a separate new directory or .pdf after verification')
    page_option(run_cmd)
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
            if args.page is not None and args.figures is None:
                raise ValueError('--page needs --figures')
            if args.page and len(args.page) != len(set(args.page)):
                raise ValueError('duplicate page')
            run(args)
        elif args.command == 'verify-figures':
            from pipeline.plot.study import verify_figures
            receipt = verify_figures(args.directory, args.sha256, args.study_sha256)
            print('Verified figure pairs', len(receipt['image_pairs']), 'for study', receipt['study_sha256'])
        elif args.command == 'contrasts':
            from pipeline.reduce.balance.projection_compare import export
            if args.directory.resolve() in args.output.resolve().parents:
                raise ValueError('choose an output outside the verified study')
            record = verified_manifest(args.directory, args.sha256)
            if 'projections.json' not in record['files']:
                raise ValueError('contrasts require projections. Run the study without --balance-only')
            projections = read_member(args.directory/'projections.json', record)
            export(projections, args.reference, args.output)
        else:
            check = verified_manifest if args.command == 'plot' else verify
            record = check(args.directory, args.sha256)
            if args.command == 'inspect':
                print(json.dumps(record, indent=2))
            elif args.command == 'plot':
                if args.all_pages and (args.list or args.output.suffix.lower() != '.pdf'):
                    raise ValueError('--all-pages applies to a single PDF')
                study_views(args, args.directory, record, legacy=True)
            else:
                print('Verified study', args.sha256)
    except (ValueError, TypeError, KeyError, OSError, subprocess.CalledProcessError) as e:
        sub.choices[args.command].error(str(e))
    return 0


def plot_options(cmd):
    """Register the same selectors for callers that already dispatch by result kind."""
    action = cmd.add_mutually_exclusive_group(required=True)
    action.add_argument('--list', action='store_true', help='list exact page stems and panel contents')
    action.add_argument('--output', type=Path, help='new figure directory or legacy .pdf summary unless --page or --all-pages is set')
    page = cmd.add_mutually_exclusive_group()
    page_option(page)
    page.add_argument('--all-pages', action='store_true', help='include the full catalogue in a single PDF')
    study_filters(cmd)
