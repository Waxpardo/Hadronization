"""Replay the accepted merged campaign and compare scientific and drawing records."""
import gzip
import json
from pathlib import Path
import tempfile

from pipeline.locations import _verify_execution_attestations
from pipeline.results import SavedResults
from .study import stage
from .workflow import ROOT, INPUT, PAGES, TABLES, digest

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
            if path == new and info['balance']['pages'] != list(PAGES):
                raise ValueError('unexpected balance page domain')
            for name in info['balance']['pages']:
                key = 'pdfs/'+name, 'pngs/'+Path(name).stem+'.png'
                if key not in result or not all((path/item).is_file() for item in key):
                    raise ValueError('incomplete balance page domain')
                result.pop(key)
        elif require_balance and path == new:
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
    """Rebuild both supplemental pages from the same verified parent as the core pages."""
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
        stage('epjc-balance', '--numerical-dir', numerical, '--numerical-sha', nsha,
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
