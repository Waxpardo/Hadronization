"""Full-flavour numerical companion and figure pairs for the accepted campaign."""
import csv
import gzip
import io
import json
from pathlib import Path
import re
import subprocess
import tempfile

from pipeline.files import ROOT, sha as digest, unique_mapping
from pipeline.results import PAPER_PAGES, RENDER_PAGES
from pipeline.plot import run as plot
from pipeline.plot.balance_views import BALANCE_PLOTS, CHANNELS, corrected_value, write_plots
from pipeline.reduce.balance.tables import ALIASES, table_rows
from pipeline.reduce.balance.standardize import rows as standardized

ROLE = 'balancing.full_flavour'
INPUT = 'balance.json.gz'
TABLES = ('closure', 'partners', 'corrections', 'ratios', 'activity_ratios', 'standardized')
PAGES = tuple('balancing.' + name + '.pdf' for name in BALANCE_PLOTS)
SOURCES = ('tables', 'standardize', 'estimator', 'projection_compare', 'controls',
           'inference', 'analysis', 'catalog', 'observables', 'published')


def select_pages(pages=None):
    """Check the fixed default or an explicit selection against the live recipes."""
    requested = RENDER_PAGES if pages is None else tuple(pages)
    if not requested or len(set(requested)) != len(requested) or set(requested) - set(PAGES):
        raise ValueError('unknown, duplicate or empty balance page selection')
    return requested


def source_pins():
    pins = {name: digest(ROOT/'pipeline/reduce/balance'/(name+'.py')) for name in SOURCES}
    pins['selection'] = digest(ROOT/'pipeline/analyze/selection.py')
    for module in ('style', 'images', 'files', 'balance', 'balance_views'):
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
    data = json.loads(content, object_pairs_hook=unique_mapping)
    source = data['source']
    if root_sha and source['root_sha256'] != root_sha:
        raise ValueError('Balance and numerical ROOT have different parents')
    tables = table_rows(data)
    tables['standardized'] = standardized(data)
    return content, source, tables


def binding(folder, source, pages=None, *, archived_sources=None):
    if archived_sources is None:
        pages = select_pages(pages)
        sources = source_pins()
    else:
        # The trusted historic receipt identifies its own renderer.
        pages, sources = PAPER_PAGES, archived_sources
    return dict(path=INPUT, sha256=digest(folder/INPUT), role=ROLE, pages=list(pages),
                root_sha256=source['root_sha256'],
                numerical_package_manifest_sha256=source['numerical_package_manifest_sha256'],
                science_content_sha256=source['science_content_sha256'],
                tables={k: digest(folder/'tables'/(k+'.csv')) for k in TABLES},
                source_sha256=sources)


def verify_trigger_table(pdf, sector, ratios):
    """Compare the printed pooled values and errors in reading order, even after resealing."""
    try:
        text = subprocess.check_output(['pdftotext', '-layout', '-enc', 'UTF-8', str(pdf), '-'],
                                       encoding='utf-8')
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(f'Cannot read {pdf.name} with pdftotext') from error
    # Poppler may split superscripts from the rest of a particle name.
    header, _, body = ' '.join(text.split()).partition(' '.join(ALIASES.values()))
    title = '/D0triggers' if sector == 'charm' else '/B+triggers'
    number = r'-?\d+(?:\.\d+)?'
    cells = re.findall(rf'(?<!\S)(?:undefined|{number} (?:± {number}|\(no SE\)|\(zero spread\)))(?!\S)', body)
    rows = {(abs(r['os_meson_pdg']), r['tune']): r for r in ratios
            if r['sector'] == sector and r['class_id'] == 0 and r['displayed']}
    expected = [corrected_value(rows[pdg, tune]) for pdg in CHANNELS[sector] for tune in ALIASES.values()]
    if title not in header.replace(' ', '') or cells != expected:
        raise ValueError('Trigger table PDF differs from its numerical input: ' + pdf.name)


def verify_members(folder, record, root_sha, numerical_sha=None, *, collection_sha=None, archived=False):
    """Recreate numerical tables from the bound counts, including ratio deletions."""
    _, source, tables = read(folder/INPUT, record['sha256'], root_sha)
    if numerical_sha is not None and source['numerical_package_manifest_sha256'] != numerical_sha:
        raise ValueError('Balance and reduction package pins differ')
    if collection_sha is not None:
        from pipeline.reduce.balance.published import PUBLISHED_MERGE
        if source.get('merged_index_sha256', PUBLISHED_MERGE) != collection_sha:
            raise ValueError('Balance and reduction collection pins differ')
    pages = record['pages']
    expected = binding(folder, source, pages, archived_sources=record['source_sha256'] if archived else None)
    if expected != record:
        raise ValueError('Full-flavour figure binding differs')
    for name in TABLES:
        if (folder/'tables'/(name+'.csv')).read_bytes() != encode(tables[name], name):
            raise ValueError('Balance table differs from its numerical input: '+name)
    for page in pages:
        for ext, sub in plot.IMAGE_LAYOUT.items():
            plot.regular_file(folder/sub/(Path(page).stem+'.'+ext), 'full-flavour figure')
    for sector in CHANNELS:
        page = f'balancing.trigger-table-{sector}.pdf'
        if page in pages:
            verify_trigger_table(folder/'pdfs'/page, sector, tables['ratios'])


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
    record = json.loads(file.read_bytes(), object_pairs_hook=unique_mapping)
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
