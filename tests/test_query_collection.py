"""Cold locator and bounded physical merge tests on immutable TEST_ONLY ROOT bytes."""

import copy
import json
import math
from pathlib import Path
from unittest.mock import patch
import shutil
import tempfile
import unittest

from pipeline.query import collection, merge, support

ROOT_DIR = Path(__file__).resolve().parents[1]
FIXTURE = ROOT_DIR / "tests/fixtures/query_multitune"


class QueryCollectionContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            collection._root()
        except ImportError as error:
            raise unittest.SkipTest(str(error))
        cls.temporary = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temporary.name)
        cls.workspaces = sorted((FIXTURE / "queries").glob("shard-*"))
        cls.pins = [json.loads((ws / "manifest.json").read_text())["scientific_content_sha256"]
                    for ws in cls.workspaces]
        cls.sources = json.loads((FIXTURE / "expected-sources.json").read_text())
        cls.index_path = cls.base / "sharded.json"
        cls.sharded = collection.create(cls.workspaces, cls.pins, cls.sources,
                               cls.index_path, cls.base / "build", test_only=True)
        cls.merged_path = merge.merge(cls.index_path, support.sha_file(cls.index_path), cls.base / "merged")
        cls.merged = collection.read(cls.merged_path, support.sha_file(cls.merged_path))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_parallel_verification_preserves_order_and_rejects_wrong_pin(self):
        path = self.base / "parallel.json"
        collection.create(self.workspaces, self.pins, self.sources, path, self.base / "build",
                 test_only=True, jobs=2)
        self.assertEqual(path.read_bytes(), self.index_path.read_bytes())
        rejected = self.base / "wrong-pin.json"
        with self.assertRaisesRegex(ValueError, "trusted expected identity"):
            collection.create(self.workspaces, [*self.pins[:-1], "0" * 64], self.sources,
                     rejected, self.base / "build", test_only=True, jobs=2)
        self.assertFalse(rejected.exists())

    def test_ten_original_blocks_three_tunes_local_id_collision_and_streaming_support(self):
        index = collection.read(self.index_path, support.sha_file(self.index_path))
        self.assertEqual(index["layout"], "SHARDED")
        self.assertEqual(index["state"], "TEST_ONLY")
        self.assertEqual(len(index["sources"]), 30)
        for tune in index["tune_ordinals"]:
            self.assertEqual({x["block"] for x in index["sources"] if x["tune"] == tune},
                             set(range(1, 11)))
        ROOT = collection._root()
        local_ids = []
        for shard in index["shards"]:
            file = ROOT.TFile.Open(shard["query_root"]["path"])
            local_ids.append([int(row.source_id) for row in file.Get("sources")])
            file.Close()
        self.assertEqual(local_ids, [list(range(10))] * 3)
        self.assertEqual(len(list(collection.iter_support(index, "events"))), 90)
        self.assertEqual(len(list(collection.iter_support(index, "triggers"))), 150)
        self.assertEqual(index["scientific_identity_sha256"], self.merged["scientific_identity_sha256"])

    def test_native_parent_lineage_maps_exact_source_selection_on_both_layouts(self):
        sharded = collection.source_lineage(self.index_path, support.sha_file(self.index_path))
        merged = collection.source_lineage(self.merged_path, support.sha_file(self.merged_path))
        selection = sharded["source_selection"]
        self.assertEqual(sharded["schema"], "hadronization_query_collection_source_lineage_v1")
        self.assertEqual(selection, merged["source_selection"])
        self.assertEqual(len(selection["members"]), 30)
        self.assertEqual([member["source_id"] for member in selection["members"]], list(range(30)))
        self.assertEqual([count["count"] for count in selection["expected_events_by_tune"]], [30]*3)
        self.assertEqual(len(selection["provenance_parent_ids"]), 3)
        receipt = json.loads((self.workspaces[0] / "metadata.json").read_text())["input_receipt"]
        row = receipt["sources"][0]["manifest_row"]
        member = selection["members"][0]
        self.assertEqual(member["source_root_sha256"], row["raw_sha256"])
        self.assertEqual(member["receipt_sha256"], row["validation_receipt_sha256"])
        self.assertEqual(member["source_scientific_digest"],
                         support.sha_bytes(support.canonical(row).encode("ascii")))
        self.assertEqual(sharded["source_selection_digest_semantics"], "LEGACY_MANIFEST_ROW_SHA256")
        self.assertEqual(sharded["analyzed_source_scientific_content_digests"][0][
            "analyzed_source_scientific_digest"],
            receipt["scientific_identity"]["source_scientific_digests"][0])
        self.assertNotEqual(member["source_scientific_digest"],
                            sharded["analyzed_source_scientific_content_digests"][0][
                                "analyzed_source_scientific_digest"])
        self.assertEqual(sharded["accepted_raw_producer_commit"],
                         receipt["scientific_identity"]["lossless_dependency_identity"][
                             "accepted_raw_definition"]["producer_repository_commit"])
        one_tune = collection.source_lineage(self.merged_path, support.sha_file(self.merged_path), ["MONASH"])
        self.assertEqual(len(one_tune["source_selection"]["members"]), 10)
        with self.assertRaises(ValueError):
            collection.source_lineage(self.index_path, support.sha_file(self.index_path), ["FOREIGN"])

    def test_admission_closure_preserves_test_only_and_refuses_subset_or_ledger(self):
        expected_path = FIXTURE / "expected-sources.json"
        expected_sha = support.sha_file(expected_path)
        for path in (self.index_path, self.merged_path):
            proof = collection.admission_closure(path, support.sha_file(path), expected_path, expected_sha)
            self.assertEqual(proof["schema"], collection.ADMISSION_SCHEMA)
            self.assertEqual(proof["qualification"], "TEST_ONLY_DOMAIN_CLOSED")
            self.assertEqual(proof["index_state"], "TEST_ONLY")
            self.assertTrue(proof["domain_complete"])
            self.assertEqual(proof["source_count"], 30)
            self.assertEqual(proof["event_count"], 90)
            self.assertEqual(proof["per_tune_source_event_counts"], [
                {"tune": tune, "sources": 10, "events": 30}
                for tune, _ in sorted(self.sharded["tune_ordinals"].items(), key=lambda item: item[1])])
            natural = [[m["source_id"], m["tune"], m["logical_id"], m["block"], m["events"]]
                       for m in self.sources]
            self.assertEqual(proof["natural_members_sha256"],
                             support.sha_bytes(support.canonical(natural).encode("ascii")))
            self.assertIsNone(proof["work_sha256"])
        subset = self.base / "subset-sources.json"
        subset.write_text(json.dumps(self.sources[:-1]))
        with self.assertRaisesRegex(ValueError, "exact expected source membership"):
            collection.admission_closure(self.index_path, support.sha_file(self.index_path),
                                subset, support.sha_file(subset))
        with self.assertRaisesRegex(ValueError, "both site work and collector"):
            collection.admission_closure(self.index_path, support.sha_file(self.index_path),
                                expected_path, expected_sha,
                                work_path=self.base / "forged-ledger.json",
                                expected_work_sha256="a" * 64)

    def test_merge_verify_hashes_each_artifact_once(self):
        lineage = self.merged_path.parent / "merge-receipt.json"
        output = self.base / "verified-again.json"
        args = ["verify", "--index", str(self.merged_path),
                "--expected-index-sha256", support.sha_file(self.merged_path),
                "--merge-receipt", str(lineage), "--merge-receipt-sha256", support.sha_file(lineage),
                "--verification-output", str(output)]
        with patch.object(collection, "_fact", wraps=collection._fact) as checked:
            self.assertEqual(merge.main(args), 0)
        paths = [call.args[0] for call in checked.call_args_list]
        self.assertTrue(paths)
        self.assertEqual(len(paths), len(set(paths)))
        self.assertEqual(output.read_bytes(), (lineage.parent / "merge-verification.json").read_bytes())

    def test_exhaustive_merge_receipt_is_reused_without_sparse_recomparison(self):
        lineage = self.merged_path.parent / "merge-receipt.json"
        verification = self.merged_path.parent / "merge-verification.json"
        lineage_sha = support.sha_file(lineage)
        verification_sha = support.sha_file(verification)
        value = support.json_file(verification)
        self.assertEqual(value["schema"], collection.MERGE_VERIFICATION_SCHEMA)
        self.assertEqual(value["status"],
                         "PASS_EXHAUSTIVE_SOURCE_TO_MERGED_CONTENT")
        original_fact = collection._fact
        fact_paths = []
        def counted_fact(path):
            fact_paths.append(str(path))
            return original_fact(path)
        with patch.object(collection, "_sparse_content_equal",
                          side_effect=AssertionError("must not repeat exhaustive proof")):
            receipt = collection.verify_merge_verification(
                self.merged_path, support.sha_file(self.merged_path),
                lineage, lineage_sha, verification, verification_sha)
        with patch.object(collection, "_sparse_content_equal",
                          side_effect=AssertionError("must not repeat exhaustive proof")), \
                patch.object(collection, "_fact", side_effect=counted_fact):
            proof = collection.admission_closure(
                self.merged_path, support.sha_file(self.merged_path),
                FIXTURE / "expected-sources.json",
                support.sha_file(FIXTURE / "expected-sources.json"),
                merge_receipt_path=lineage,
                expected_merge_receipt_sha256=lineage_sha,
                merge_verification_path=verification,
                expected_merge_verification_sha256=verification_sha)
        self.assertEqual(len(fact_paths), len(set(fact_paths)))
        self.assertEqual(receipt["merged_index_sha256"],
                         support.sha_file(self.merged_path))
        self.assertEqual(proof["qualification"], "TEST_ONLY_DOMAIN_CLOSED")
        changed = copy.deepcopy(value)
        changed["checks"].pop()
        changed_path = self.base / "incomplete-merge-verification.json"
        support.atomic_json(changed_path, changed, exclusive=True)
        with self.assertRaisesRegex(ValueError, "binding or exhaustive checks"):
            collection.verify_merge_verification(
                self.merged_path, support.sha_file(self.merged_path),
                lineage, lineage_sha, changed_path, support.sha_file(changed_path))

    def test_simulated_full_domain_requires_pinned_work_and_exact_parent_facts(self):
        # Synthetic local qualification only; no production or site admission.
        expected_path = FIXTURE / "expected-sources.json"
        expected_sha = support.sha_file(expected_path)
        index = copy.deepcopy(self.sharded)
        index["state"] = "EXTERNAL_ACCEPTANCE_REQUIRED"
        index_path = self.base / "simulated-external-index.json"
        index_path.write_text(json.dumps(index))
        index_sha = support.sha_file(index_path)
        work = {"schema": "hadronization_condor_query_work_v1", "state": "SITE_BOUND",
                "storage_semantics": "POSIX_NOOVERWRITE_VERIFIED",
                "expected_sources_sha256": expected_sha,
                "campaign_id": index["campaign"],
                "source_manifest_sha256": index["manifest_sha256"],
                "analysis_sha256": index["analysis_sha256"],
                "layout_sha256": index["layout_sha256"],
                "tune_ordinals": index["tune_ordinals"], "block_count": index["block_count"],
                "expected_source_count": 30, "expected_event_count": 90,
                "campaign_sha256": "a" * 64,
                "acquisition_manifest_sha256": "b" * 64,
                "site_admission_sha256": "c" * 64, "work": []}
        for shard in index["shards"]:
            metadata = support.json_file(Path(shard["metadata"]["path"]))
            work["work"].append({"ordinal": shard["ordinal"],
                                 "root": {"sha256": metadata["input_root_sha256"],
                                          "bytes": metadata["admission_build"]["root_bytes"]},
                                 "receipt": {"sha256": metadata["input_receipt_sha256"]}})
        work["input_file_count"] = 2 * len(work["work"])
        work["input_root_bytes"] = sum(item["root"]["bytes"] for item in work["work"])
        work_path = self.base / "simulated-site-work.json"
        closure_path = self.base / "simulated-collector-closure.json"
        def write_proofs():
            work_path.write_text(json.dumps(work))
            closure = {"schema": "hadronization_query_collection_closure_v1",
                       "state": "EXTERNALLY_PINNED", "work_sha256": support.sha_file(work_path),
                       "index_sha256": index_sha,
                       "scientific_identity_sha256": index["scientific_identity_sha256"],
                       "source_count": 30, "event_count": 90,
                       "external_pins_sha256": "d" * 64}
            closure_path.write_text(json.dumps(closure))
            return support.sha_file(work_path), support.sha_file(closure_path)
        work_sha, closure_sha = write_proofs()
        proof = collection.admission_closure(index_path, index_sha, expected_path, expected_sha,
                                    work_path=work_path, expected_work_sha256=work_sha,
                                    closure_path=closure_path, expected_closure_sha256=closure_sha)
        self.assertEqual(proof["qualification"], "FULL_ACCEPTED_DOMAIN_CLOSED")
        # TEST_ONLY administrative simulation of the collector-shaped trust
        # chain.  These fabricated site pins never authorize production.
        simulated_merged_path = merge.merge(index_path, index_sha, self.base / "simulated-merged")
        merged_sha = support.sha_file(simulated_merged_path)
        lineage_path = simulated_merged_path.parent / "merge-receipt.json"
        lineage_sha = support.sha_file(lineage_path)
        verification_path = simulated_merged_path.parent / "merge-verification.json"
        verification_sha = support.sha_file(verification_path)
        merged_proof = collection.admission_closure(simulated_merged_path, merged_sha,
            expected_path, expected_sha, work_path=work_path,
            expected_work_sha256=work_sha, closure_path=closure_path,
            expected_closure_sha256=closure_sha,
            merge_receipt_path=lineage_path,
            expected_merge_receipt_sha256=lineage_sha,
            merge_verification_path=verification_path,
            expected_merge_verification_sha256=verification_sha)
        self.assertEqual(merged_proof["qualification"], "FULL_ACCEPTED_DOMAIN_CLOSED")
        self.assertEqual(merged_proof["collection_index_sha256"], merged_sha)
        from pipeline.reduce import public_v4
        self.assertTrue(public_v4._full_preflight(
            type("Source", (), {"index": collection.read(simulated_merged_path, merged_sha)})(),
            merged_proof, {"status": "COMMITTED_SOURCE"}))
        with self.assertRaisesRegex(ValueError, "requires pinned merge lineage"):
            collection.admission_closure(simulated_merged_path, merged_sha,
                expected_path, expected_sha, work_path=work_path,
                expected_work_sha256=work_sha, closure_path=closure_path,
                expected_closure_sha256=closure_sha)
        altered_lineage = support.json_file(lineage_path)
        altered_lineage["parent_index_sha256"] = "e" * 64
        altered_path = self.base / "wrong-parent-lineage.json"
        altered_path.write_text(json.dumps(altered_lineage))
        with self.assertRaises((ValueError, OSError)):
            collection.admission_closure(simulated_merged_path, merged_sha,
                expected_path, expected_sha, work_path=work_path,
                expected_work_sha256=work_sha, closure_path=closure_path,
                expected_closure_sha256=closure_sha,
                merge_receipt_path=altered_path,
                expected_merge_receipt_sha256=support.sha_file(altered_path))
        altered_lineage["parent_index_sha256"] = index_sha
        altered_lineage["merged_index_sha256"] = "e" * 64
        altered_path.write_text(json.dumps(altered_lineage))
        with self.assertRaisesRegex(ValueError, "child index differs"):
            collection.verify_merge_lineage(simulated_merged_path, merged_sha,
                                   altered_path, support.sha_file(altered_path))
        self.assertEqual(proof["natural_members_sha256"],
                         collection.admission_closure(self.index_path, support.sha_file(self.index_path),
                                             expected_path, expected_sha)["natural_members_sha256"])
        work["work"][0]["root"]["sha256"] = "e" * 64
        work_sha, closure_sha = write_proofs()
        with self.assertRaisesRegex(ValueError, "analyzed shard facts"):
            collection.admission_closure(index_path, index_sha, expected_path, expected_sha,
                                work_path=work_path, expected_work_sha256=work_sha,
                                closure_path=closure_path, expected_closure_sha256=closure_sha)
        work["work"][0]["root"]["sha256"] = support.json_file(
            Path(index["shards"][0]["metadata"]["path"]))["input_root_sha256"]
        work["expected_event_count"] = 300000000
        work_sha, closure_sha = write_proofs()
        with self.assertRaisesRegex(ValueError, "exact query campaign domain"):
            collection.admission_closure(index_path, index_sha, expected_path, expected_sha,
                                work_path=work_path, expected_work_sha256=work_sha,
                                closure_path=closure_path, expected_closure_sha256=closure_sha)

    def test_sharded_and_merged_cells_entries_and_sumw2_agree(self):
        ROOT = collection._root()
        for family in collection.FAMILIES:
            for tune, ordinal in self.sharded["tune_ordinals"].items():
                expected = {}
                entries = 0
                for shard in self.sharded["shards"]:
                    file = ROOT.TFile.Open(shard["query_root"]["path"])
                    hist = file.Get("sparse_" + family)
                    entries += hist.GetEntries() if len({x["tune"] for x in shard["members"]}) == 1 and shard["members"][0]["tune"] == tune else 0
                    for coord, value, variance in collection._cells(hist):
                        if coord[0] == ordinal + 1:
                            old = expected.get(coord, (0.0, 0.0))
                            expected[coord] = (old[0] + value, old[1] + variance)
                    file.Close()
                part = next(p for p in self.merged["partitions"] if p["tune"] == tune)
                file = ROOT.TFile.Open(part["root"]["path"])
                actual = {coord: (value, variance) for coord, value, variance in collection.family_cells(file, family, part)}
                actual_entries = sum(hist.GetEntries() for hist in collection.read_family(file, family, part))
                self.assertEqual(set(expected), set(actual), (family, tune))
                for coord in expected:
                    self.assertTrue(all(math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)
                                        for a, b in zip(expected[coord], actual[coord])), (family, tune, coord))
                self.assertEqual(actual_entries, entries)
                file.Close()

    def test_re_pinned_child_cannot_change_sparse_cell_or_source_domain(self):
        ROOT = collection._root()
        original = self.merged["partitions"][0]["root"]["path"]
        root_path = self.base / "changed-merged-cell.root"
        shutil.copy2(original, root_path)
        ROOT.gInterpreter.Declare(r'''
            #include <TFile.h>
            #include <THnSparse.h>
            void mutate_test_merge_cell(const char* path, const char* name) {
                TFile file(path, "UPDATE");
                auto* hist = file.Get<THnSparseD>(name);
                if (!hist || hist->GetNbins() == 0) throw std::runtime_error("empty sparse test input");
                const Long64_t occupied = 0;
                const auto entries = hist->GetEntries();
                hist->SetBinContent(occupied, hist->GetBinContent(occupied) + 1.0);
                hist->SetEntries(entries);
                hist->Write(name, TObject::kOverwrite);
            }
        ''')
        child = copy.deepcopy(self.merged)
        part = child["partitions"][0]
        obj = part["sparse_objects"]["pairs"][0]
        ROOT.mutate_test_merge_cell(str(root_path), obj["name"])
        file = ROOT.TFile.Open(str(root_path), "READ")
        altered = collection.read_sparse(file, obj["name"])
        obj["cell_digest"] = merge._digest(altered)
        obj["entries"] = int(altered.GetEntries())
        obj["serialized_bytes"] = file.GetKey(obj["name"]).GetObjlen()
        changed_digest = collection.cell_digest(collection.family_cells(file, "pairs", part))
        file.Close()
        child["partitions"][0]["root"]["path"] = str(root_path)
        stale_path = self.base / "changed-cell-stale-fact.json"
        support.atomic_json(stale_path, child, exclusive=True)
        with self.assertRaisesRegex(ValueError, "physical identity"):
            collection.read(stale_path, support.sha_file(stale_path))
        child["partitions"][0]["root"] = collection._fact(root_path)
        child["partitions"][0]["cell_digests"]["pairs"] = changed_digest
        child_path = self.base / "changed-cell-child.json"
        support.atomic_json(child_path, child, exclusive=True)
        child_sha = support.sha_file(child_path)
        collection.read(child_path, child_sha)
        receipt = support.json_file(self.merged_path.parent / "merge-receipt.json")
        receipt["merged_index_sha256"] = child_sha
        receipt["partitions"] = child["partitions"]
        receipt_path = self.base / "changed-cell-receipt.json"
        support.atomic_json(receipt_path, receipt, exclusive=True)
        with self.assertRaisesRegex(ValueError, "merged sparse .*cell/Sumw2"):
            collection.verify_merge_lineage(child_path, child_sha, receipt_path,
                                   support.sha_file(receipt_path))
        receipt["expected_sources_sha256"] = "0" * 64
        domain_path = self.base / "changed-source-domain-receipt.json"
        support.atomic_json(domain_path, receipt, exclusive=True)
        with self.assertRaisesRegex(ValueError, "parent/content/domain"):
            collection.verify_merge_lineage(child_path, child_sha, domain_path,
                                   support.sha_file(domain_path))

    def test_block_storage_is_bounded_and_logical_scan_matches(self):
        import sys
        sys.path.insert(0, str(ROOT_DIR))
        from pipeline.reduce.native import NativeCollection
        snapshots = []
        for path in (self.index_path, self.merged_path):
            # This legacy fixture tests storage scanning only; production admission
            # remains covered by the independently pinned v2.2 statistics fixtures.
            source = NativeCollection.__new__(NativeCollection)
            source.api = collection
            source.index = collection.read(path, support.sha_file(path))
            source.ordinal_to_tune = {v:k for k,v in source.index["tune_ordinals"].items()}
            source.membership = {(m["tune"],m["block"]) for m in source.index["sources"]}
            cells = {}
            def consume(cell, axes):
                key = (cell.family, cell.tune, cell.block, cell.coordinates)
                old = cells.get(key, (0.0, 0.0))
                cells[key] = (old[0]+cell.value, old[1]+cell.sumw2)
            metrics = source.scan(collection.FAMILIES, self.sharded["tune_ordinals"], consume)
            self.assertEqual(metrics.root_opens, 3)
            self.assertEqual(metrics.family_passes, 15)
            snapshots.append(cells)
        self.assertEqual(snapshots[0], snapshots[1])
        for part in self.merged["partitions"]:
            self.assertEqual(len(part["families"]), 5)
            for objects in part["sparse_objects"].values():
                self.assertEqual([obj["block"] for obj in objects], list(range(1, 11)))
                self.assertTrue(all(0 < obj["serialized_bytes"] <= collection.MAX_SPARSE_OBJECT_BYTES for obj in objects))

    def test_component_manifest_missing_duplicate_or_foreign_block_refuses(self):
        for kind in ("missing", "duplicate", "foreign", "oversized", "mislabelled_source"):
            child = copy.deepcopy(self.merged)
            objects = child["partitions"][0]["sparse_objects"]["pairs"]
            if kind == "missing": objects.pop()
            if kind == "duplicate": objects.append(objects[0])
            if kind == "foreign": objects[0]["block"] = 2
            if kind == "oversized": objects[0]["serialized_bytes"] = collection.MAX_SPARSE_OBJECT_BYTES+1
            if kind == "mislabelled_source": objects[0]["source_ordinals"] = [1]
            path = self.base / (kind+"-component.json")
            support.atomic_json(path, child, exclusive=True)
            with self.assertRaisesRegex(ValueError, "component"):
                collection.read(path, support.sha_file(path))

    def test_component_manifest_permutation_preserves_source_proof(self):
        child = copy.deepcopy(self.merged)
        child["partitions"][0]["sparse_objects"]["pairs"].reverse()
        path = self.base / "permuted-components.json"
        support.atomic_json(path, child, exclusive=True)
        index_sha = support.sha_file(path)
        collection.read(path, index_sha)
        receipt = support.json_file(self.merged_path.parent / "merge-receipt.json")
        receipt["merged_index_sha256"] = index_sha
        receipt["partitions"] = child["partitions"]
        receipt_path = self.base / "permuted-components-receipt.json"
        support.atomic_json(receipt_path, receipt, exclusive=True)
        collection.verify_merge_lineage(path, index_sha, receipt_path,
                               support.sha_file(receipt_path))

    def test_full_dimension_synthetic_object_exceeds_limit_but_blocks_roundtrip(self):
        ROOT = collection._root()
        ROOT.gInterpreter.Declare(r"""
            void fill_merge_limit_fixture(THnSparseD* hist, int cells) {
                std::vector<int> coord(hist->GetNdimensions(),1);
                for(int block=1;block<=10;++block) for(int row=0;row<cells;++row) {
                    coord[1]=block;
                    int residual=row;
                    for(int axis=2;axis<hist->GetNdimensions();++axis) {
                        int bins=hist->GetAxis(axis)->GetNbins()+2;
                        coord[axis]=residual%bins; residual/=bins;
                    }
                    if(residual) throw std::runtime_error("synthetic geometry exhausted");
                    auto bin=hist->GetBin(coord.data(),true);
                    hist->SetBinContent(bin, (row%7-3)*0.5);
                    hist->SetBinError2(bin, (row%7+1)*0.25);
                }
            }
        """)
        file = ROOT.TFile.Open(self.sharded["shards"][0]["query_root"]["path"])
        whole = merge._empty_like(collection.read_sparse(file, "sparse_pairs"), "synthetic_pairs")
        file.Close()
        cells_per_block = 65536
        ROOT.fill_merge_limit_fixture(whole, cells_per_block)
        self.assertEqual(whole.GetNbins(), cells_per_block*10)
        blocks = [merge._empty_like(whole, "synthetic_block_%02d" % b) for b in range(1,11)]
        merge._native().Accumulate(whole, blocks, 0)
        limit = 4*1024*1024
        with self.assertRaisesRegex(Exception, "serialization bound"):
            merge._native().SerializedSize(whole, limit)
        path = self.base / "synthetic-limit.root"
        output = ROOT.TFile.Open(str(path), "CREATE")
        with patch.object(collection, "MAX_SPARSE_OBJECT_BYTES", limit):
            for hist in blocks:
                self.assertLess(merge._write_component(output, hist), limit)
        output.Close()
        reopened = ROOT.TFile.Open(str(path), "READ")
        self.assertEqual(len(reopened.GetListOfKeys()), 10)
        for block, expected in enumerate(blocks, 1):
            actual = collection.read_sparse(reopened, expected.GetName())
            self.assertEqual(actual.GetNbins(), cells_per_block)
            self.assertEqual(merge._digest(actual), merge._digest(expected))
            for coordinates, value, variance in collection._cells(actual):
                self.assertEqual(coordinates[1], block)
                row = 0
                for axis in reversed(range(2, whole.GetNdimensions())):
                    row = row*(whole.GetAxis(axis).GetNbins()+2) + coordinates[axis]
                self.assertEqual(value, (row%7-3)*0.5)
                self.assertEqual(variance, (row%7+1)*0.25)
        reopened.Close()

    def test_synthetic_serialization_limit_rejects_before_publication(self):
        output = self.base / "over-limit"
        with patch.object(collection, "MAX_SPARSE_OBJECT_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "serialization bound"):
                merge.merge(self.index_path, support.sha_file(self.index_path), output)
        self.assertFalse(output.exists())
        self.assertEqual(len(list(self.base.glob(".over-limit.stage-*"))), 1)

    def test_missing_duplicate_foreign_source_and_missing_support_refuse(self):
        for mutant in (self.sources[:-1], self.sources + self.sources[:1],
                       [dict(self.sources[0], source_id=999)] + self.sources[1:]):
            with self.assertRaisesRegex(ValueError, "membership|duplicate"):
                collection.create(self.workspaces, self.pins, mutant,
                         self.base / "missing-index.json", self.base / "build", test_only=True)
        altered = self.base / "without-support.root"
        shutil.copy2(self.workspaces[0] / "query.root", altered)
        ROOT = collection._root()
        file = ROOT.TFile.Open(str(altered), "UPDATE")
        file.Delete("constituents;*")
        file.Close()
        index = copy.deepcopy(self.sharded)
        index["shards"][0]["query_root"] = collection._fact(altered)
        path = self.base / "missing-support.json"
        support.atomic_json(path, index, exclusive=True)
        with self.assertRaisesRegex(ValueError, "required exact support"):
            collection.read(path, support.sha_file(path))

    def test_relocation_changes_locator_only(self):
        new_root = self.base / "relocated-query.root"
        shutil.copy2(self.workspaces[0] / "query.root", new_root)
        index = copy.deepcopy(self.sharded)
        index["shards"][0]["query_root"] = collection._fact(new_root)
        path = self.base / "relocated.json"
        support.atomic_json(path, index, exclusive=True)
        read = collection.read(path, support.sha_file(path))
        self.assertEqual(read["scientific_identity_sha256"], self.sharded["scientific_identity_sha256"])


if __name__ == "__main__":
    unittest.main()
