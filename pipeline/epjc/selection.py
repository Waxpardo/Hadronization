"""Closed heavy-hadron eta intervals and stored charged-activity estimators."""
from dataclasses import dataclass
import math
from typing import Optional, Tuple

Window = Optional[Tuple[float, float]]
PAPER = (-4., 4.)


def window(text):
    """Accept a symmetric bound, a signed interval or unrestricted coverage."""
    if text == 'all':
        return None
    if ':' in text:
        lo, hi = map(float, text.split(':'))
    else:
        hi = float(text)
        lo = -hi
    if not (math.isfinite(lo) and math.isfinite(hi) and lo < hi):
        raise ValueError('expected positive eta bound, LOW:HIGH or all')
    return lo, hi


def label(bounds):
    if bounds is None:
        return 'all'
    return ':'.join(str(x) for x in bounds)


def options(parser):
    for name in ('trigger','associate'):
        parser.add_argument('--'+name+'-eta', default=PAPER, type=window, metavar='MAX|LOW:HIGH|all',
                            help='closed '+name+' η interval, default |η| ≤ 4')
    parser.add_argument('--activity-eta', type=int, choices=(1,4), default=4,
                        help='stored charged multiplicity |η| bound, default 4')


@dataclass(frozen=True)
class Selection:
    trigger: Window = PAPER
    associate: Window = PAPER
    activity: int = 4

    @classmethod
    def from_args(cls, args):
        return cls(args.trigger_eta, args.associate_eta, args.activity_eta)

    @property
    def field(self):
        return 'a15_eta'+str(self.activity)

    @property
    def eta_flow(self):
        return self.trigger is None or self.trigger[0] < -4 or self.trigger[1] > 4

    def profile(self, index):
        return Selection(None if index == 2 else self.trigger,
                         None if index else self.associate, self.activity)

    def name(self):
        return {(PAPER, PAPER):'both_eta4', (PAPER, None):'associate_unlimited',
                (None, None):'both_unlimited'}.get((self.trigger, self.associate),
                f'trigger={label(self.trigger)};associate={label(self.associate)}')

    def cli(self):
        return ['--trigger-eta='+label(self.trigger), '--associate-eta='+label(self.associate),
                '--activity-eta', str(self.activity)]

    def scanner(self):
        if self == Selection():
            return []
        bounds = [str(x) for pair in (self.trigger, self.associate)
                  for x in (pair or (-math.inf, math.inf))]
        return ['--windows', *bounds, str(self.activity)]

    def metadata(self):
        return dict(trigger_eta=label(self.trigger), associate_eta=label(self.associate),
                    activity_eta=self.activity)


def selection(data):
    if 'selection' not in data:
        return Selection()
    s = data['selection']
    if type(s['activity_eta']) is not int or s['activity_eta'] not in (1,4):
        raise ValueError('unsupported activity selection')
    return Selection(window(s['trigger_eta']), window(s['associate_eta']), s['activity_eta'])


def read_header(reader, header):
    row = next(reader, None)
    if row == header:
        return Selection()
    if not row or len(row)!=6 or row[0]!='#windows' or row[-1] not in ('1','4') or next(reader,None)!=header:
        raise ValueError('invalid scan metadata or header')

    def decode(pair):
        return None if pair == ['-inf','inf'] else window(':'.join(pair))
    return Selection(decode(row[1:3]), decode(row[3:5]), int(row[5]))


# Fixed species and axes implemented in acceptance.cpp. A new tune requires
# no changes here. A new observable recipe needs matching binning code.
RECIPES = {
    'analysis.json': 'e959e00f8f8c7ced7aa6ec07dbe0e2b19b5bc30aab6ec4defb1df31319085ff8',
    'analysis-individual-species.json': 'b597b82623795351c109602e224cfef4b62a8ea67915a04d6219e4dbeea4afb4',
    'trigger-comparison.json': '5cab11e2b74038b5c166edae63221389a2d971ecadf74064f254d1a9f0c90bb8',
    'baryon-meson-comparison.json': '7e3ea7d65dbe5467010a5231624d0176561ec2587f9c3766c64cad3cef95d2aa',
}


def check_recipes():
    from .workflow import ROOT, digest
    for name, expected in RECIPES.items():
        if digest(ROOT/'config'/name) != expected:
            raise ValueError(f'{name} does not match the compiled observable definitions')
