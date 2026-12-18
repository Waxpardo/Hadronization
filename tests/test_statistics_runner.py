"""Typed request to authenticated native diagnostic query mapping."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from pipeline.reduce import native_runner


class NativeRunnerMapping(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_projection_interface import ProjectionInterfaceContract
        cls.fixture=ProjectionInterfaceContract()
        cls.fixture.setUpClass()

    def setUp(self):
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base=Path(self.temporary.name)

    def test_exact_natural_point_query_is_bound_to_A_science_and_axes(self):
        request=self.fixture.request()
        source=SimpleNamespace(expected_sha256='a'*64,index={
            'scientific_identity_sha256':request.to_dict()['bindings'][
                'expected_source_content_sha256'],
            'analysis_sha256':request.to_dict()['bindings']['analysis_config_sha256']})
        path=self.base/'points.tsv'
        receipt=native_runner.native_point_query(request,source,path)
        rows=path.read_text().splitlines()
        self.assertEqual(receipt['points'],len(request.expected_point_keys))
        self.assertEqual(len([row for row in rows if row.startswith('POINT\t')]),
                         len(request.expected_point_keys))
        self.assertEqual(rows[1].split('\t'),['BIND','a'*64,
            source.index['scientific_identity_sha256'],
            source.index['analysis_sha256']])
        self.assertTrue(any(row.split('\t')[2]=='spectra.signed_heavy'
                            for row in rows if row.startswith('POINT\t')))
        self.assertTrue(any(row.split('\t')[2]=='accounting.natural_final_heavy'
                            for row in rows if row.startswith('POINT\t')))
        with self.assertRaises(FileExistsError):
            native_runner.native_point_query(request,source,path)
        source.index['scientific_identity_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'scientific identity differs'):
            native_runner.native_point_query(request,source,self.base/'wrong.tsv')

    def test_diagnostic_stream_checks_point_masks_and_ordered_families(self):
        request, _, _ = self.fixture.result_fixture()
        value = request.to_dict()
        family = native_runner.p.digest(value['sources']['members'])
        lines = ['hadronization_native_engine_diagnostic_v2',
                 f'BIND\t{request.request_sha256}\t{request.scientific_request_sha256}']
        # A zero-spread point, a finite but withheld estimate, and an undefined one.
        for point, (status, uncertainty, reason) in enumerate((
                ('AVAILABLE', 'AVAILABLE_ZERO_DISPERSION', '-'),
                ('AVAILABLE', 'WITHHELD_UNCERTAINTY', 'CLASS_BOUNDARY_UNSTABLE'),
                ('UNDEFINED', 'WITHHELD_UNCERTAINTY', 'UNDEFINED_CENTER'))):
            active = uncertainty != 'WITHHELD_UNCERTAINTY'
            center = '-' if status == 'UNDEFINED' else '0x1p+0'
            diagnostic = '-' if status == 'UNDEFINED' else '0x0p+0'
            error = diagnostic if active else '-'
            leaves = ';'.join([center] * 10)
            lines.append(f'R\t{point}\t{status}\t{center}\t{uncertainty}\t{error}\t{error}\t'
                         f'{leaves}\t-\t{reason}\t{diagnostic}')
            for block in range(1, 11):
                lines.append(f'F\t{point}\tMONASH\t{family}\t{block}\t{int(active)}\t'
                             f'{center}\t{center}\t{error}')
        for klass in sorted(value['classes'], key=lambda item: item['id']):
            for omit in range(11):
                lines.append(f"Q\tMONASH\t{family}\t{klass['id']}\t{omit}\tRESOLVED\t0\t0\t0\t0x1p+0")
        lines.append('END')
        path = self.base / 'diagnostic.tsv'

        def verify(records):
            path.write_text('\n'.join(records) + '\n')
            return native_runner.verify_native_diagnostic_stream(path, request)

        self.assertEqual(verify(lines), dict(
            points=3, factors=30, boundaries=11 * len(value['classes']),
            available_errors=1, withheld_errors=2))
        for prefix, column, replacement, message in (
                ('BIND', 1, '0' * 64, 'request identity'),
                ('R\t1', 5, '0x0p+0', 'center/error mask'),
                ('R\t1', 6, '0x0p+0', 'center/error mask'),
                ('R\t1', 10, 'nan', 'nonfinite'),
                ('R\t0', 10, '0x1p+0', 'variance/status'),
                ('R\t0', 4, 'AVAILABLE', 'variance/status'),
                ('R\t0', 8, '0x1p+0', 'foreign reference'),
                (f'F\t1\tMONASH\t{family}\t5', 3, '0' * 64, 'identity differs'),
                (f'F\t0\tMONASH\t{family}\t5', 7, '-', 'leaf/validity')):
            with self.subTest(prefix=prefix, column=column):
                changed = lines.copy()
                index = next(i for i, line in enumerate(lines) if line.startswith(prefix + '\t'))
                fields = changed[index].split('\t')
                fields[column] = replacement
                changed[index] = '\t'.join(fields)
                with self.assertRaisesRegex(ValueError, message):
                    verify(changed)
        with self.assertRaisesRegex(ValueError, 'identity differs'):
            verify([line for line in lines if not line.startswith(f'F\t1\tMONASH\t{family}\t5\t')])
        with self.assertRaisesRegex(ValueError, 'trailing/foreign'):
            verify(lines[:-1])

    def test_block_primitive_reader_requires_every_bound_additive_component(self):
        request,_,_=self.fixture.result_fixture()
        family=native_runner.p.digest(request.to_dict()['sources']['members'])
        moments={('MONASH',block):SimpleNamespace(events=20,sumw=20.)
                 for block in range(1,11)}
        lines=['hadronization_native_block_primitives_v1',
            'BIND\t{}\t{}'.format(request.request_sha256,
                                    request.scientific_request_sha256)]
        for point in range(len(request.expected_point_keys)):
            for block in range(1,11):
                lines.append('B\t{}\tMONASH\t{}\t{}\t20\tAVAILABLE\t'
                    'pair_os;pair_ss;trigger\t0x0p+0;0x0p+0;0x1p+0'.format(
                        point,family,block))
        lines.append('END')
        path=self.base/'blocks.tsv'
        path.write_text('\n'.join(lines)+'\n')
        self.assertEqual(native_runner.verify_native_block_primitives_stream(
            path,request,moments),dict(rows=30,unresolved=0))
        path.write_text('\n'.join(line for line in lines if not line.startswith(
            'B\t1\tMONASH\t'+family+'\t5\t'))+'\n')
        with self.assertRaisesRegex(ValueError,'identity differs'):
            native_runner.verify_native_block_primitives_stream(path,request,moments)
        path.write_text('\n'.join(line.replace('pair_os;pair_ss;trigger',
            'pair_os;trigger;pair_ss') if line.startswith('B\t1\t') else line
            for line in lines)+'\n')
        with self.assertRaisesRegex(ValueError,'semantic domain differs'):
            native_runner.verify_native_block_primitives_stream(path,request,moments)

    def test_denominator_reader_requires_ordered_K10_parent_values(self):
        request,_,_=self.fixture.result_fixture()
        lines=['hadronization_native_denominator_parents_v1',
            'BIND\t{}\t{}'.format(request.request_sha256,
                                    request.scientific_request_sha256)]
        for point in range(len(request.expected_point_keys)):
            lines.append('D\t{}\ttrigger\t1\tAVAILABLE\t0xap+0\t{}\t{}'.format(
                point,';'.join(['AVAILABLE']*10),';'.join(['0x9p+0']*10)))
        lines.append('END')
        path=self.base/'denominators.tsv'
        path.write_text('\n'.join(lines)+'\n')
        self.assertEqual(native_runner.verify_native_denominator_stream(
            path,request,{}),dict(rows=3,undefined=0,unstable=0))
        path.write_text('\n'.join(line for line in lines if not line.startswith(
            'D\t1\t'))+'\n')
        with self.assertRaisesRegex(ValueError,'semantic parent order differs'):
            native_runner.verify_native_denominator_stream(path,request,{})
        path.write_text('\n'.join(line.replace('AVAILABLE\t0xap+0',
            'UNDEFINED\t0xap+0') if line.startswith('D\t1\t') else line
            for line in lines)+'\n')
        with self.assertRaisesRegex(ValueError,'status/value mask differs'):
            native_runner.verify_native_denominator_stream(path,request,{})

    def test_denominator_parent_is_bound_to_observed_block_primitives(self):
        request,_,_=self.fixture.result_fixture()
        family=native_runner.p.digest(request.to_dict()['sources']['members'])
        blocks=self.base/'observed-blocks.tsv'
        block_lines=['hadronization_native_block_primitives_v1',
            'BIND\t{}\t{}'.format(request.request_sha256,
                                    request.scientific_request_sha256)]
        denominators=self.base/'observed-denominators.tsv'
        denominator_lines=['hadronization_native_denominator_parents_v1',
            'BIND\t{}\t{}'.format(request.request_sha256,
                                    request.scientific_request_sha256)]
        for point in range(len(request.expected_point_keys)):
            for block in range(1,11):
                block_lines.append('B\t{}\tMONASH\t{}\t{}\t20\tAVAILABLE\t'
                    'pair_os;pair_ss;trigger\t0x0p+0;0x0p+0;0x1p+0'.format(
                        point,family,block))
            denominator_lines.append('D\t{}\ttrigger\t1\tAVAILABLE\t'
                '0x1.4p+3\t{}\t{}'.format(point,';'.join(['AVAILABLE']*10),
                                            ';'.join(['0x1.2p+3']*10)))
        blocks.write_text('\n'.join(block_lines+['END'])+'\n')
        denominators.write_text('\n'.join(denominator_lines+['END'])+'\n')
        self.assertEqual(native_runner.verify_native_denominator_stream(
            denominators,request,{},blocks)['rows'],3)
        denominator_lines[3]=denominator_lines[3].replace('0x1.4p+3','0x1.6p+3')
        denominators.write_text('\n'.join(denominator_lines+['END'])+'\n')
        with self.assertRaisesRegex(ValueError,'pooled primitive algebra differs'):
            native_runner.verify_native_denominator_stream(
                denominators,request,{},blocks)


if __name__=='__main__':unittest.main()
