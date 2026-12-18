"""Paper typography and marker conventions shared by Matplotlib views."""
import json
from pathlib import Path

PLOT_CONFIG = Path(__file__).resolve().parents[2] / 'config/plot.json'

PUBLICATION_STYLE = {
    'font.size': 8.8, 'font.family': 'sans-serif',
    'font.sans-serif': ['Helvetica', 'Liberation Sans', 'Arial', 'DejaVu Sans'],
    'mathtext.fontset': 'custom', 'mathtext.rm': 'sans', 'mathtext.it': 'sans:italic',
    'mathtext.bf': 'sans:bold',
    'text.usetex': False, 'pdf.fonttype': 42, 'axes.linewidth': .65, 'axes.grid': False,
    'axes.spines.top': True, 'axes.spines.right': True, 'savefig.bbox': None,
}
MARKERS = {'filled_circle': 'o', 'filled_square': 's', 'filled_up_triangle': '^'}
LABELS = {'MONASH': 'Monash', 'JUNCTIONS': 'SJ', 'CLOSEPACKING': 'CP'}


def paper_styles():
    config = json.loads(PLOT_CONFIG.read_bytes())
    offsets = config['layout']['categorical_tune_dodge']['upper']
    tunes = config['style_identities']['tunes']
    return {LABELS[t['id']]: (t['color'], MARKERS[t['marker']], offsets[t['id']])
            for t in tunes}


TUNE_STYLES = paper_styles()
