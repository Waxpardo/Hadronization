import gzip
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pipeline.reduce.balance.controls import BLOCK_EVENTS, BLOCKS, HEADER, _catalog, build, main, read_counts
from pipeline.reduce.balance.catalog import TUNES


class ControlsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        states, partners = _catalog()
        cls.pdg = next(p for p, weight in partners[421].items()
                       if weight > 1 and states[p]['nb'] != states[p]['nbbar'])
        cls.weight = partners[421][cls.pdg]
        bounds, deletions, observables = [], [], []
        ranges = [(0, 4095), (99, 4095), (90, 98)]
        ranges.extend((low, low + 9) for low in range(80, -1, -10))
        lines = ['\t'.join(HEADER)]
        for tune in TUNES:
            for class_id, (low, high) in enumerate(ranges):
                bounds.append(dict(tune_id=tune, class_id=class_id, boundary_status='RESOLVED',
                                   actual_integer_low=low, actual_integer_high=high, empty=False))
                deletions.extend(dict(tune_id=tune, class_id=class_id, omitted_block=i,
                                      status='RESOLVED', low=low, high=high, empty=False)
                                 for i in range(11))
                for trigger, species in partners.items():
                    populated = tune == TUNES[0] and class_id in (0, 1) and trigger == 421
                    observables.append(dict(tune=tune, class_id=class_id, trigger_pdg=trigger,
                                            displayed_associate_pdgs=[next(iter(species))],
                                            species=[
                                                dict(associate_pdg=p, blocks_os_ss_trigger=[
                                                    [b if p == cls.pdg and populated else 0, 0,
                                                     10 if populated else 0] for b in BLOCKS])
                                                for p in species]))
            for block in BLOCKS:
                for profile in range(3):
                    lines.extend(f'{tune}\t{block}\t{profile}\t{n}\t0\t0\t{BLOCK_EVENTS // 100}'
                                 for n in range(100))
                    if tune == TUNES[0]:
                        prefix = f'{tune}\t{block}\t{profile}\t99\t421\t'
                        lines.append(prefix + f'0\t{20 if profile == 2 else 10}')
                        lines.append(prefix + f'{cls.pdg}\t{block * (profile + 1)}')
        cls.tsv = '\n'.join(lines) + '\n'
        cls.baseline = dict(schema='hadronization_epjc_balance_v1', mode='full_flavour',
                            class_boundaries=bounds, class_boundary_deletions=deletions,
                            observables=observables)

    def test_profiles_and_joint_weighted_leaves(self):
        with TemporaryDirectory(prefix='balance-controls-', dir='/tmp') as scratch:
            counts = Path(scratch) / 'counts.tsv'
            baseline = Path(scratch) / 'baseline.json.gz'
            output = Path(scratch) / 'controls.json'
            counts.write_text(self.tsv)
            with gzip.open(baseline, 'wt') as stream:
                json.dump(self.baseline, stream)
            self.assertEqual(main([str(counts), str(baseline), str(output)]), 0)
            out = json.loads(output.read_text())
        for profile, den in ((1, 10), (2, 20)):
            rows = out['profiles'][str(profile)]
            tables = ('observables', 'partners', 'corrections', 'comparisons')
            self.assertEqual([len(rows[key]) for key in tables], [144, 8640, 72, 4320])
            target = next(r for r in rows['observables'] if (r['tune'], r['class_id'], r['trigger_pdg'])
                          == (TUNES[0], 1, 421))
            self.assertEqual(target['total']['delete_one'],
                             [(55 - b) * (profile + 1) / (9 * den) for b in BLOCKS])
            weighted = next(r for r in rows['charge_weighted_sum']
                            if (r['tune'], r['class_id'], r['trigger_pdg']) == (TUNES[0], 1, 421))
            self.assertEqual(weighted['total']['center'], 55 * (profile + 1) * self.weight / (10 * den))

    def test_rejects_profile_zero_pair_mismatch(self):
        bad = self.tsv.replace(f'\t0\t99\t421\t{self.pdg}\t1\n',
                               f'\t0\t99\t421\t{self.pdg}\t2\n', 1)
        with self.assertRaisesRegex(ValueError, 'profile 0 OS/SS/trigger'):
            build(io.StringIO(bad), self.baseline)

    def test_rejects_event_mismatch_and_duplicates(self):
        bad = self.tsv.replace('\t1\t0\t0\t0\t100000\n', '\t1\t0\t0\t0\t100001\n', 1)
        with self.assertRaisesRegex(ValueError, 'event histogram differs'):
            build(io.StringIO(bad), self.baseline)
        lines = self.tsv.splitlines()
        with self.assertRaisesRegex(ValueError, 'duplicates'):
            read_counts(io.StringIO('\n'.join([lines[0], lines[1], lines[1]])), _catalog()[0])

    def test_accepts_open_heavy_associate_outside_trigger_sector(self):
        header = '\t'.join(HEADER)
        row = 'MONASH\t1\t0\t99\t421\t-521\t4'
        _, counts = read_counts(io.StringIO(f'{header}\n{row}'), {-521})
        self.assertEqual(sum(counts.values()), 4)
        with self.assertRaisesRegex(ValueError, 'invalid signed channel'):
            read_counts(io.StringIO(f'{header}\n{row.replace("-521", "999999")}'), {-521})
        with self.assertRaisesRegex(ValueError, 'invalid signed channel'):
            read_counts(io.StringIO(f'{header}\n{row.replace("421", "-421")}'), {-521})
