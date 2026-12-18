"""Full-flavour numerical companion and figure pairs for the accepted campaign."""
import argparse
import csv
import gzip
import io
import json
from pathlib import Path
import tempfile

from pipeline.dataset import ROOT, sha as digest
from pipeline.plot import run as plot
from .presentation import PAPER_PLOTS, write_plots
from .tables import table_rows
from .standardize import rows as standardized

ROLE = 'balancing.full_flavour'
INPUT = 'balance.json.gz'
TABLES = ('closure', 'partners', 'corrections', 'ratios', 'activity_ratios', 'standardized')
PAGES = tuple('balancing.' + name + '.pdf' for name in PAPER_PLOTS)
SOURCES = ('presentation', 'tables', 'workflow', 'standardize', 'estimator', 'projection_compare',
           'controls', 'inference', 'analysis', 'selection', 'supplement', 'observables')


def select_pages(pages=None):
    """Use the live catalogue only for a new render."""
    requested = PAGES if pages is None else tuple(pages)
    if not requested or len(set(requested)) != len(requested) or set(requested) - set(PAGES):
        raise ValueError('unknown, duplicate or empty balance page selection')
    return requested


def source_pins():
    pins = {k: digest(ROOT/'pipeline/epjc'/(k+'.py')) for k in SOURCES}
    for module in ('style', 'images', 'files'):
        pins[module] = digest(ROOT/'pipeline/plot'/(module+'.py'))
    pins['plot_config'] = digest(ROOT/'config/plot.json')
    return pins


def encode(rows, name):
    out = io.StringIO(newline='')
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator='\r\n' if name == 'standardized' else '\n')
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode('utf-8')


def read(path, pin, root_sha=None):
    plot.regular_file(path, 'full-flavour balance')
    content = path.read_bytes()
    if plot.sha_bytes(content) != pin:
        raise ValueError('Balance digest mismatch')
    if path.suffix == '.gz':
        content = gzip.decompress(content)
    data = json.loads(content)
    source = data['source']
    if root_sha and source['root_sha256'] != root_sha:
        raise ValueError('Balance and numerical ROOT have different parents')
    tables = table_rows(data)
    tables['standardized'] = standardized(data)
    return content, source, tables


def binding(folder, source, pages=None):
    return dict(path=INPUT, sha256=digest(folder/INPUT), role=ROLE, pages=list(select_pages(pages)),
                root_sha256=source['root_sha256'],
                numerical_package_manifest_sha256=source['numerical_package_manifest_sha256'],
                science_content_sha256=source['science_content_sha256'],
                tables={k: digest(folder/'tables'/(k+'.csv')) for k in TABLES},
                source_sha256=source_pins())


def verify_members(folder, record, root_sha, numerical_sha=None, *, archived=False):
    """Recreate numerical tables from the bound counts, including ratio deletions."""
    _, source, tables = read(folder/INPUT, record['sha256'], root_sha)
    if numerical_sha is not None and source['numerical_package_manifest_sha256'] != numerical_sha:
        raise ValueError('Balance and reduction package pins differ')
    pages = record['pages']
    if archived:
        # The caller authenticated this exact archived receipt, including its renderer.
        expected = binding(folder, source)
        expected.update(pages=pages, source_sha256=record['source_sha256'])
    else:
        expected = binding(folder, source, pages)
    if expected != record:
        raise ValueError('Full-flavour figure binding differs')
    for name in TABLES:
        if (folder/'tables'/(name+'.csv')).read_bytes() != encode(tables[name], name):
            raise ValueError('Balance table differs from its numerical input: '+name)
    for page in pages:
        for ext, sub in plot.IMAGE_LAYOUT.items():
            plot.regular_file(folder/sub/(Path(page).stem+'.'+ext), 'full-flavour figure')


def render(folder, path, pin, root_sha=None, pages=None):
    """Only called inside a private staging directory. PNGs come from the final PDFs."""
    pages = select_pages(pages)
    names = tuple(Path(page).stem.removeprefix("balancing.") for page in pages)
    import matplotlib
    matplotlib.use('Agg')
    content, source, tables = read(path, pin, root_sha)
    with gzip.GzipFile(str(folder/INPUT), 'xb', mtime=0) as stream:
        stream.write(content)
    (folder/'tables').mkdir()
    for name in TABLES:
        (folder/'tables'/(name+'.csv')).write_bytes(encode(tables[name], name))
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        work = Path(tmp)
        write_plots(tables, work, names)
        if {p.stem for p in work.glob('*.pdf')} != set(names):
            raise ValueError('Full-flavour figure coverage differs')
        for stem, page in zip(names, pages):
            pdf = folder/'pdfs'/page
            if pdf.exists():
                raise ValueError('Figure name collision: '+page)
            (work/(stem+'.pdf')).rename(pdf)
            plot.verify_pdf_fonts(pdf)
            plot.rasterize_pdf(pdf, folder/'pngs'/(pdf.stem+'.png'))
    return binding(folder, source, pages)


def build(path, pin, output, root_sha=None, pages=None):
    """Render the A–D role independently, without opening ROOT or running a reduction."""
    plot.reject_symlink_components(output, 'balance output')
    output = output.absolute()
    if output.exists() or ROOT in output.resolve().parents:
        raise ValueError('choose a fresh destination outside the checkout')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)/'figures'
        for sub in plot.IMAGE_LAYOUT.values():
            (work/sub).mkdir(parents=True)
        info = render(work, path, pin, root_sha, pages)
        pdf = plot.pdf_export_runtime()
        manifest = dict(schema='hadronization_full_flavour_figures_v1', state='COMPLETE',
                        roles=[ROLE], balance=info, image_layout=plot.IMAGE_LAYOUT,
                        image_pairs=plot.image_pair_records(work), pdf_export=pdf,
                        png_export=plot.png_export_runtime(pdf),
                        files={p.relative_to(work).as_posix():digest(p)
                               for p in work.rglob('*') if p.is_file()})
        plot.atomic_json(work/'manifest.json', manifest)
        new_pin = digest(work/'manifest.json')
        verify(work, new_pin, root_sha)
        work.rename(output)
    print('Verified balance figure manifest SHA256', new_pin)


def verify(folder, pin, root_sha=None):
    file = folder/'manifest.json'
    if folder.is_symlink() or file.is_symlink() or digest(file) != pin:
        raise ValueError('Untrusted balance figure manifest')
    record = json.loads(file.read_bytes())
    pages = select_pages(record['balance']['pages'])
    expected = {INPUT, *('tables/'+n+'.csv' for n in TABLES)}
    expected.update(sub+'/'+Path(p).stem+'.'+ext for p in pages for ext,sub in plot.IMAGE_LAYOUT.items())
    plot.verify_nested_fileset(folder, sorted(expected | {'manifest.json'}), 'balance figures')
    if (record['schema'] != 'hadronization_full_flavour_figures_v1' or
            record['roles'] != [ROLE] or record['state'] != 'COMPLETE' or
            record['image_layout'] != plot.IMAGE_LAYOUT or
            record['files'] != {n:digest(folder/n) for n in expected} or
            record['image_pairs'] != plot.image_pair_records(folder)):
        raise ValueError('Balance figure inventory differs')
    plot.verify_png_export(record['png_export'])
    verify_members(folder, record['balance'], root_sha)
    plot.verify_page_images(folder, tempfile.gettempdir())


def main(argv=None):
    parser = argparse.ArgumentParser(prog='hadronization paper')
    sub = parser.add_subparsers(dest='action', required=True)
    replay = sub.add_parser('reproduce', help='reduce, render and verify the paper and full A–D results')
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
        from .replay import reproduce
        reproduce(args)
    elif args.action == 'verify':
        verify(args.directory, args.manifest_sha)
        print('Balance figure package verified')
    elif args.action == 'run':
        from .study import stage
        with tempfile.TemporaryDirectory() as scratch:
            parent = Path(scratch)/'balance.json'
            stage('epjc-balance', '--numerical-dir', args.numerical_dir, '--numerical-sha', args.numerical_sha,
                  '--merged-index', args.merged_index, '--merged-sha', args.merged_sha, '--output', parent)
            build(parent, digest(parent), args.output)
    elif bool(args.balance) != bool(args.sha256):
        parser.error('pair --balance with --sha256')
    elif args.balance:
        build(args.balance, args.sha256, args.output, pages=pages)
    else:
        from pipeline.results import SavedResults
        saved = SavedResults()
        saved.guard_write_destinations(args.output)
        path = saved.file('figures/'+INPUT)
        build(path, digest(path), args.output, saved.manifest['files']['numerical/numerics.root']['sha256'], pages)
    return 0
