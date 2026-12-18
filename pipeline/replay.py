"""Replay the accepted merged campaign and compare scientific and drawing records."""
import argparse
import gzip
import json
from pathlib import Path
import tempfile

from pipeline.locations import _verify_execution_attestations
from pipeline.results import SavedResults
from pipeline.study import stage
from pipeline.plot.balance import ROOT, INPUT, PAGES, TABLES, build, digest, verify

KEYS = ('campaign_state', 'source_ledger_status', 'scientific_request_sha256',
        'science_content_sha256', 'class_boundary_deletions', 'points',
        'covariance_groups', 'support_diagnostic_receipts', 'collection_index_sha256')


def load(path):
    return json.loads(path.read_bytes())


def check_numerical(expected, directory):
    actual = load(directory / 'report.json')
    different = [key for key in KEYS if expected[key] != actual[key]]
    if different:
        raise ValueError('numerical replay differs in ' + ', '.join(different))
    if digest(directory/'numerics.root') != actual['root']['root_sha256']:
        raise ValueError('fresh numerical ROOT digest differs')
    return actual


def check_figures(old, new, *, require_balance=False):
    def pages(path):
        info = load(path/'manifest.json')
        rows = info['image_pairs']
        result = {(r['pdf'], r['png']): r for r in rows}
        if info['state'] != 'COMPLETE' or len(result) != len(rows):
            raise ValueError('incomplete historical page domain')
        if 'balance' in info:
            if (path == new or require_balance) and info['balance']['pages'] != list(PAGES):
                raise ValueError('unexpected balance page domain')
            for name in info['balance']['pages']:
                key = 'pdfs/'+name, 'pngs/'+Path(name).stem+'.png'
                if key not in result or not all((path/item).is_file() for item in key):
                    raise ValueError('incomplete balance page domain')
                result.pop(key)
        elif require_balance:
            raise ValueError('missing balance figure binding')
        if len(result) != 71:
            raise ValueError('incomplete historical page domain')
        return result

    before, after = pages(old), pages(new)
    if before.keys() != after.keys():
        raise ValueError('paper image identities differ')
    with gzip.open(old/'drawing-record.tsv.gz') as ref, gzip.open(new/'drawing-record.tsv.gz') as fresh:
        # The header binds the ROOT serialization. Require identical drawing commands.
        if ref.readline().split(b'\t')[0] != fresh.readline().split(b'\t')[0] or ref.read() != fresh.read():
            raise ValueError('paper drawing plan differs')
    return {kind: sum(digest(old/r[kind]) == digest(new/r[kind]) for r in before.values())
            for kind in ('pdf','png')}


def check_comparisons(published, fresh):
    """Check numerical content even for channels and covariances absent from the plots."""
    from pipeline.reduce import baryon_meson_comparison, trigger_comparison

    def read(folder, name):
        manifest = load(folder / 'manifest.json')
        path = folder / (name + '-comparison.root')
        if name == 'trigger':
            return trigger_comparison.read(path, manifest['trigger_comparison']['sha256'])
        source = manifest['source_sha256']['pipeline/reduce/baryon_meson_comparison.py']
        return baryon_meson_comparison.read(path, manifest['baryon_meson_comparison']['sha256'],
                                            historical_derivation_sha=source)

    for name in ('trigger', 'baryon-meson'):
        before, after = read(published, name), read(fresh, name)
        fields = ['points', 'covariance']
        if name == 'baryon-meson':
            fields.extend(['membership', 'block_primitives'])
        for field in fields:
            if before[field] != after[field]:
                raise ValueError(f'{name} comparison differs in {field}')
    table = 'baryon-meson-comparison.csv'
    if digest(published / table) != digest(fresh / table):
        raise ValueError(f'comparison table differs in {table}')


def check_balance(published, fresh):
    """Match the measured quantities independently of runtime and parent file hashes."""
    with gzip.open(published/INPUT) as stream:
        expected = json.load(stream)
    with gzip.open(fresh/INPUT) as stream:
        actual = json.load(stream)
    # Ordered lists include signed PDGs, all class edges, blocks, leaves and flags.
    for field in expected:
        if field != 'source' and expected[field] != actual[field]:
            raise ValueError('balance replay differs in ' + field)
    for name in TABLES:
        table = Path('tables') / (name + '.csv')
        if digest(published/table) != digest(fresh/table):
            raise ValueError('balance table differs in ' + name)


def render_verified(numerical, report, published_figures, plot_config, work, figures, balance=None):
    """Build both comparison inputs from the same verified reduction as the other figures."""
    from pipeline.reduce.projection import digest as recipe_digest
    accepted = load(published_figures / 'manifest.json')
    parent = ['--numerics-root', numerical/'numerics.root',
              '--expected-root-sha256', report['root']['root_sha256'],
              '--expected-value-sha256', report['root']['value_sha256']]
    families = ['--family-products', numerical/'family-products',
                '--family-manifest-sha256', report['family_products']['manifest_sha256']]
    bindings = []
    for name, command, extra in [('trigger', 'compare-triggers', []),
                                 ('baryon-meson', 'compare-baryon-meson', families)]:
        recipe = ROOT / 'config' / (name+'-comparison.json')
        key = name.replace('-', '_') + '_comparison'
        if recipe_digest(load(recipe)) != accepted[key]['recipe_sha256']:
            raise ValueError('published recipe differs for ' + name)
        output = work / (name+'-comparison.root')
        stage('reduce', command, *parent, *extra, '--recipe', recipe,
              '--recipe-sha256', digest(recipe), '--work-root', work/name, '--output', output)
        bindings.extend(['--'+name+'-comparison-root', output,
                         '--expected-'+name+'-comparison-sha256', digest(output)])
    if balance is not None:
        bindings.extend(['--balance', balance, '--expected-balance-sha256', digest(balance)])
    stage('plot', 'render-cold', *parent, *bindings, *families,
          '--plot-config', plot_config, '--work-dir', work/'plot', '--output', figures)


def reproduce(args):
    saved = SavedResults('published')
    saved.verify_bytes()
    _verify_execution_attestations(saved)
    expected = load(saved.file('numerical/report.json'))
    pins = load(saved.file('numerical/package-manifest.json'))['execution_attestation']
    merge = next(r for r in pins if r['role'] == 'collection_index')
    out = args.output.absolute()
    if (out.exists() or out.is_symlink() or ROOT in out.resolve().parents or
            any(Path(r['locator']).parent.resolve() in out.resolve().parents for r in pins)):
        raise ValueError('choose a new external destination outside the data')
    if bool(args.numerical_dir) != bool(args.numerical_sha):
        raise ValueError('provide both the numerical directory and its trusted pin')
    out.mkdir()
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        for name in ('reduce', 'plot', 'verify'):
            (work/name).mkdir()
        numerical = args.numerical_dir or out/'numerical'
        if not args.numerical_dir:
            options = []
            for item in pins:
                key = '--' + item['role'].replace('_', '-')
                options.extend([key, item['locator'], key+'-sha', item['sha256']])
            stage('reduce', 'run', *options, '--analysis', ROOT/'config/analysis-individual-species.json',
                  '--analysis-sha', expected['analysis_sha256'], '--profile-id', 'inclusive',
                  '--work-root', work/'reduce', '--output-dir', numerical)
        nsha = args.numerical_sha or digest(numerical/'package-manifest.json')
        stage('reduce', 'verify', '--mode', 'portable', '--package-dir', numerical,
              '--package-manifest-sha', nsha)
        report = check_numerical(expected, numerical)
        for p in (saved.directory/'numerical/exports').iterdir():
            if p.name != 'receipt.json' and digest(p) != digest(numerical/'exports'/p.name):
                raise ValueError('published export differs for ' + p.name)
        balance = (out if args.compute_only else work)/'balance.json'
        stage('balance-root', '--numerical-dir', numerical, '--numerical-sha', nsha,
              '--merged-index', merge['locator'], '--merged-sha', merge['sha256'], '--output', balance)
        bsha = digest(balance)
        figures = work/'figures'
        plot_config = saved.file('config/plot.json')
        render_verified(numerical, report, saved.directory/'figures', plot_config, work, figures,
                        None if args.compute_only else balance)
        package = out/'paper'
        stage('package', 'build', '--numerical', numerical, '--numerical-manifest-sha256', nsha,
              '--figures', figures, '--figure-manifest-sha256', digest(figures/'manifest.json'),
              '--plot-config', plot_config, '--output', package)
        psha = digest(package/'manifest.json')
        stage('package', 'verify', '--package', package, '--manifest-sha256', psha,
              '--work-dir', work/'verify')
        check_comparisons(saved.directory/'figures', package/'figures')
        images = check_figures(saved.directory/'figures', package/'figures', require_balance=not args.compute_only)
        if not args.compute_only:
            check_balance(saved.directory/'figures', package/'figures')
            with gzip.open(package/'figures'/INPUT) as stream:
                if stream.read() != balance.read_bytes():
                    raise ValueError('packaged balance differs from computed result')
        receipt = dict(verified_package_sha256=psha, numerical_sha256=nsha, balance_sha256=bsha,
                       science_content_sha256=report['science_content_sha256'], points=report['points'],
                       identical_drawing_plans=71, byte_identical_images=images,
                       balance_image_pairs=0 if args.compute_only else len(PAGES),
                       balance_matches_archive=None if args.compute_only else True)
        (out/'replay.json').write_text(json.dumps(receipt, indent=2))
        print(json.dumps(receipt))


def main(argv=None):
    parser = argparse.ArgumentParser(prog='hadronization reference')
    sub = parser.add_subparsers(dest='action', required=True)
    replay = sub.add_parser('reproduce', help='reduce, render and verify the reference campaign')
    replay.add_argument('--numerical-dir', type=lambda s: Path(s).absolute())
    replay.add_argument('--numerical-sha')
    replay.add_argument('--compute-only', action='store_true', help='stop after computing the balance and historic plots')
    run = sub.add_parser('run', help='derive A–D from an authenticated reduction and merge')
    for name in ('numerical-dir','merged-index'):
        run.add_argument('--'+name, type=lambda s: Path(s).absolute(), required=True)
    for name in ('numerical-sha','merged-sha'):
        run.add_argument('--'+name, required=True)
    draw = sub.add_parser('build', help='render the balance role from saved numerical results')
    draw.add_argument('--balance', type=Path)
    draw.add_argument('--sha256')
    draw.add_argument('--page', action='append', help='exact PDF page name or stem, repeatable')
    for command in (replay, run, draw):
        command.add_argument('--output', type=Path, required=True)
    check = sub.add_parser('verify')
    check.add_argument('directory', type=Path)
    check.add_argument('--manifest-sha', required=True)
    args = parser.parse_args(argv)
    if args.action == 'build':
        pages = [Path(p).stem+'.pdf' if p.endswith(('.pdf', '.png')) else p+'.pdf'
                 for p in args.page] if args.page else None
    if args.action == 'reproduce':
        reproduce(args)
    elif args.action == 'verify':
        verify(args.directory, args.manifest_sha)
        print('Balance figure package verified')
    elif args.action == 'run':
        with tempfile.TemporaryDirectory() as scratch:
            parent = Path(scratch)/'balance.json'
            stage('balance-root', '--numerical-dir', args.numerical_dir, '--numerical-sha', args.numerical_sha,
                  '--merged-index', args.merged_index, '--merged-sha', args.merged_sha, '--output', parent)
            build(parent, digest(parent), args.output)
    elif bool(args.balance) != bool(args.sha256):
        parser.error('pair --balance with --sha256')
    elif args.balance:
        build(args.balance, args.sha256, args.output, pages=pages)
    else:
        saved = SavedResults()
        saved.guard_write_destinations(args.output)
        path = saved.file('figures/'+INPUT)
        build(path, digest(path), args.output, saved.manifest['files']['numerical/numerics.root']['sha256'], pages)
    return 0
