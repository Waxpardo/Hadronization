"""Deterministic event-level acceptance for the independent companion estimators."""

from collections import Counter, defaultdict
from fractions import Fraction
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

from pipeline import dataset
from pipeline.query import model
from pipeline.reduce import (baryon_meson_comparison as bm, family_products,
                             native, native_runner, projection, trigger_comparison as tc)


TUNES = {"MONASH": 21, "JUNCTIONS": 23, "CLOSEPACKING": 26}
OS = {
    421: (-421, -411, -431, -4122, -4212, -4112, -4222),
    4122: (-421, -411, -431, -4122, -4212, -4112, -4222),
    521: (-521, -511, -531, -541, 5122, 5222, 5212, 5112),
    5122: (521, 511, 531, 541, -5122, -5222, -5212, -5112),
}
SOURCE = ("a" * 64, "b" * 64, "c" * 64)


def event_rows():
    """An event is activity and eligible triggers with explicit signed associate lists."""
    rows = {}
    for tune_index, (tune, total) in enumerate(TUNES.items()):
        events = []
        for ordinal in range(total):
            activity = int(ordinal >= 10) if tune == "MONASH" else int((ordinal + tune_index) % 3 != 0)
            triggers = []
            for trigger_index, (trigger, associates) in enumerate(OS.items()):
                partners = []
                if ordinal % 7 != 0:
                    for slot, pdg in enumerate(associates):
                        opposite = 2 + (ordinal + slot + tune_index * trigger_index) % 3 + (slot % 2)
                        same = 1 + (ordinal + trigger_index + slot) % 2
                        if (tune, trigger, slot) == ("CLOSEPACKING", 421, 0):
                            opposite = same
                        if (tune, trigger, slot) == ("JUNCTIONS", 5122, 0):
                            opposite, same = same, opposite
                        partners.extend([pdg] * opposite + [-pdg] * same)
                triggers.append((trigger, tuple(partners)))
                if (ordinal + trigger_index) % 5 == 0:
                    triggers.append((trigger, ()))
            events.append((activity, tuple(triggers)))
        rows[tune] = events
    return rows


def input_cells(events):
    activities, singles, pairs = (defaultdict(native.AdditiveCell) for _ in range(3))
    exposure = Counter()
    for tune, rows in events.items():
        for ordinal, (activity, particles) in enumerate(rows):
            group = ordinal % 10 + 1
            exposure[tune, group] += 1
            activities[tune, group, activity].add_exact(1.)
            for trigger, partners in particles:
                singles["inclusive", tune, group, activity, trigger].add_exact(1.)
                for pdg in partners:
                    sign = -1 if pdg in OS[trigger] else 1
                    pairs["inclusive", tune, group, activity, trigger, pdg, sign, 0].add_exact(1.)
    return activities, singles, pairs, exposure


def count_pairs(events, trigger, selected, *, interval=None):
    """Enumerate eligible triggers and selected signed pairs directly."""
    opposite = same = eligible = 0
    for activity, particles in events:
        if interval is not None and not interval[0] <= activity <= interval[1]:
            continue
        for pdg, partners in particles:
            if pdg == trigger:
                eligible += 1
                opposite += sum(p in selected for p in partners)
                same += sum(-p in selected for p in partners)
    return opposite, same, eligible


def complement(events, slot):
    return [event for ordinal, event in enumerate(events) if (ordinal - slot) % 10]


def factors(center, leaves, counts):
    total = sum(counts)
    weights = [Fraction(count, total) for count in counts]
    offsets = [(1 / weight - 1) * (center - leaf) for weight, leaf in zip(weights, leaves)]
    mean = sum(weight * offset for weight, offset in zip(weights, offsets))
    return [float(mean - offset) / math.sqrt(10 * (1 / weight - 1))
            for weight, offset in zip(weights, offsets)]


def ratio(num, den):
    return Fraction(num, den) if den else None


def transport(path, events, requests, cells):
    activities, singles, pairs, exposure = cells
    source = ["hadronization_native_independent_primitives_v1", "SOURCE\t" + "\t".join(SOURCE),
              "ACTIVITY_FIELD\ta15_eta4", "PROFILE\tinclusive"]
    for trigger, associates in OS.items():
        source.append(f"TRIGGER_SCOPE\t{trigger}")
        for pdg in associates:
            source += [f"PAIR_SCOPE\t{trigger}\t{pdg}", f"PAIR_SCOPE\t{trigger}\t{-pdg}"]
    for kind, records in (("ACTIVITY", activities), ("TRIGGER", singles), ("PAIR", pairs)):
        for key, cell in sorted(records.items()):
            count = cell.value.hex()
            source.append("\t".join(map(str, (kind, *key, count, count))))
    source.extend(f"EXPOSURE\t{tune}\t{group}\t{count}"
                  for (tune, group), count in sorted(exposure.items()))
    queries = ["hadronization_native_points_v1", "BIND\t" + "\t".join(SOURCE),
               f"REQUEST\t{'d'*64}\t{'e'*64}", "AXES\t2\t1\t110",
               "CLASS\t0\t1\t0\t100", "CLASS\t1\t0\t50\t100"]
    queries.extend(f"FAMILY\t{tune}\t{str(i)*64}" for i, tune in enumerate(events, 1))
    queries.extend("\t".join(map(str, ("POINT", i, *point, "TEST_ONLY_DIAGNOSTIC")))
                   for i, point in enumerate(requests))
    primitive, query = path / "events.tsv", path / "requests.tsv"
    primitive.write_text("\n".join([*source, "END", ""]))
    query.write_text("\n".join([*queries, "END", ""]))
    return primitive, query


@unittest.skipUnless(shutil.which("root-config") and shutil.which("c++"), "ROOT and C++ are required")
class IndependentCompanionOracle(unittest.TestCase):
    def assert_scalar(self, token, exact):
        if exact is None:
            self.assertIn(token, (None, "-"))
        else:
            self.assertTrue(math.isclose(float.fromhex(token), float(exact),
                                        rel_tol=2e-12, abs_tol=3e-15), (token, exact))

    def check_companion(self, value, expected):
        expected_factors = []
        for point in value["points"]:
            center, leaves, counts, valid = expected(point)
            self.assert_scalar(point["center"], center)
            self.assertEqual(point["group_events"], counts)
            if not valid:
                self.assertIsNone(point["error"])
                expected_factors.append(None)
                continue
            for token, exact in zip(point["leaves"], leaves):
                self.assert_scalar(token, exact)
            weights = factors(center, leaves, counts)
            for token, exact in zip(point["signed_factors"], weights):
                self.assert_scalar(token, exact)
            self.assert_scalar(point["error"], math.hypot(*weights))
            expected_factors.append(weights)
        for a, row in enumerate(value["covariance"]):
            for b, token in enumerate(row):
                left, right = expected_factors[a], expected_factors[b]
                exact = None if left is None or right is None else (
                    math.fsum(x*y for x, y in zip(left, right))
                    if value["points"][a]["tune"] == value["points"][b]["tune"] else 0.)
                self.assert_scalar(token, exact)

    def test_reopened_companions_and_common_reference_match_event_rows(self):
        rows = event_rows()
        cells = input_cells(rows)
        exposures = {tune: [len(events[i::10]) for i in range(10)] for tune, events in rows.items()}
        abs_roles = [(tune, trigger, a) for tune in TUNES for trigger in OS for a in OS[trigger]]
        balancing = lambda trigger: "charm" if trigger in (421, 4122) else "beauty"
        requests = [(f"balancing.integrated.{balancing(trigger)}", "os_minus_ss_per_trigger",
                     tune, "-", "inclusive", 0, trigger, a, 0, "NONE", "-", -1)
                    for tune, trigger, a in abs_roles]
        prob_start = len(requests)
        for tune in TUNES:
            for bin_id in (0, 1):
                requests.append(("multiplicity.composite", "normalized_distribution", tune, "-",
                                 "-", 0, 0, 0, 0, "NONE", "nch", bin_id))
        ref_start = len(requests)
        for tune in ("JUNCTIONS", "CLOSEPACKING"):
            requests.append(("multiplicity.composite", "ratio_to_reference_tune", tune, "MONASH",
                             "-", 0, 0, 0, 0, "NONE", "nch", 1))
        requests.append(("balancing.activity.charm", "os_minus_ss_per_trigger",
                         "MONASH", "-", "inclusive", 1, 421, -421, 0, "NONE", "-", -1))
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            primitive, query = transport(work, rows, requests, cells)
            binary, _ = native_runner.compile_engine(work)
            output, blocks = work / "output.tsv", work / "blocks.tsv"
            subprocess.run([str(binary), str(primitive), SOURCE[0], str(query), str(output), str(blocks)],
                           check=True, capture_output=True, text=True)
            values, native_factors, boundaries = {}, defaultdict(dict), {}
            for line in output.read_text().splitlines():
                record = line.split("\t")
                if record[0] == "R":
                    values[int(record[1])] = record
                if record[0] == "F":
                    native_factors[int(record[1])][record[2], int(record[4])] = record[8]
                if record[0] == "Q" and record[1] == "MONASH" and record[3] == "1":
                    boundaries[int(record[4])] = record[5:9]

            def check_probability_families(source_factors):
                for index, request in enumerate(requests[prob_start:-1], prob_start):
                    tune, reference, bin_id = request[2], request[3], request[-1]
                    probability = lambda events: Fraction(sum(a == bin_id for a, _ in events), len(events))
                    pooled, denominator = probability(rows[tune]), (
                        Fraction(1) if reference == "-" else probability(rows[reference]))
                    center = pooled / denominator
                    self.assert_scalar(values[index][3], center)
                    for family in (tune,) if reference == "-" else (tune, reference):
                        leaves = [probability(complement(rows[family], i)) / denominator
                                  if family == tune else pooled / probability(complement(rows[family], i))
                                  for i in range(10)]
                        for ordinal, expected in enumerate(factors(center, leaves, exposures[family]), 1):
                            self.assert_scalar(source_factors[index][family, ordinal], expected)

            check_probability_families(native_factors)
            covariance = lambda a, b: math.fsum(
                float.fromhex(weight) * float.fromhex(native_factors[b][key])
                for key, weight in native_factors[a].items() if key in native_factors[b])
            self.assertGreater(abs(covariance(ref_start, ref_start + 1)), 1e-4)
            for i in range(prob_start, ref_start, 2):
                self.assertAlmostEqual(sum(covariance(a, b) for a in (i, i+1) for b in (i, i+1)), 0., places=15)
            mutant = {i: family.copy() for i, family in native_factors.items()}
            for group in range(1, 11):
                mutant[ref_start + 1]["MONASH", group] = native_factors[ref_start + 1]["MONASH", group % 10 + 1]
            with self.assertRaises(AssertionError):
                check_probability_families(mutant)
            for omitted in range(11):
                events = rows["MONASH"] if omitted == 0 else complement(rows["MONASH"], omitted - 1)
                high = sorted(a for a, _ in events)[(len(events) - 1) // 2]
                self.assertEqual(boundaries[omitted], ["RESOLVED", "0", str(high), "0"])
            self.assertNotEqual(boundaries[0], boundaries[1])
            self.assertEqual(values[len(requests)-1][9], "CLASS_BOUNDARY_UNSTABLE")
            self.assertEqual(values[len(requests)-1][4], "WITHHELD_UNCERTAINTY")

            parents = [dict(semantic_id=f"event-fixture-{i}", block_values=[], key=dict(
                curve=dict(role_id=requests[i][0], quantity=requests[i][1], tune_id=tune,
                           trigger_pdg=trigger, associate_pdg=a, reference_tune_id=None,
                           class_id=0, profile_id="inclusive"), bins=[]))
                       for i, (tune, trigger, a) in enumerate(abs_roles)]
            for line in blocks.read_text().splitlines():
                fields = line.split("\t")
                if fields[0] != "B" or int(fields[1]) >= prob_start:
                    continue
                _, index, tune, _, group, count, state, components, tokens = fields
                self.assertEqual(state, "AVAILABLE")
                count = int(count)
                parents[int(index)]["block_values"].append(dict(
                    tune_id=tune, block_id=int(group), events=count, sumw=float(count).hex(),
                    sumw2=float(count).hex(), sumabsw=float(count).hex(),
                    event_moments_sha256=f"{tune}:{group}", additive_components=[
                        {"id": name, "value": token} for name, token in zip(components.split(";"), tokens.split(";"))]))

            parent = dict(schema=projection.RESULT_SCHEMA_INDEPENDENT,
                campaign_state="INDEPENDENT_SAMPLE_COMPLETE", request_sha256="d"*64,
                science_content_sha256="f"*64, resolved={"category_order": []}, points=parents,
                artifact_binding=dict(collection_index_sha256=SOURCE[0],
                                      collection_scientific_identity_sha256=SOURCE[1]),
                request_echo=dict(schema=projection.REQUEST_SCHEMA_INDEPENDENT,
                    scope={"ordered_tunes": list(TUNES)}, classes=[{"id": 0, "kind": "INTEGRATED"}],
                    sources={"members": [dict(tune_id=t, block_counts=exposures[t]) for t in TUNES]}))
            tc_recipe = dataset.read_json(dataset.ROOT / "config/trigger-comparison.json")
            tc_path = work / "trigger.root"
            trigger_value = tc.read(tc_path, tc.write(tc.derive(parent, tc_recipe, *SOURCE[:2]), tc_path))
            def expected_trigger(point):
                tune = point["tune"]
                def counts(events, side):
                    return count_pairs(events, point[side+"_trigger"], {point[side+"_associate"]})
                def value(events):
                    no, ns, nt = counts(events, "numerator")
                    do, ds, dt = counts(events, "denominator")
                    return ratio((no-ns)*dt, (do-ds)*nt)
                center = value(rows[tune])
                leaves = [value(complement(rows[tune], i)) for i in range(10)]
                for i, observed in enumerate(point["input_blocks"]):
                    bo, bs, bt = counts(rows[tune][i::10], "denominator")
                    ao, ass, at = counts(rows[tune][i::10], "numerator")
                    self.assertEqual(list(map(float.fromhex, observed)), [bo-bs, bt, ao-ass, at])
                return center, leaves, exposures[tune], center is not None and None not in leaves
            self.check_companion(trigger_value, expected_trigger)
            failure = next(p for p in trigger_value["points"]
                           if (p["tune"], p["sector"], p["slot"]) == ("CLOSEPACKING", "charm", 1))
            self.assertIsNone(failure["center"])
            self.assertTrue(any("DENOMINATOR_ZERO" in reason for reason in failure["reasons"]))

            analysis = dataset.read_json(dataset.ROOT / "config/analysis-individual-species.json")
            binding = analysis["associate_family_map"]
            family = family_products._family.checked_family_map(dataset.ROOT / binding["path"], binding["sha256"])
            catalog = model.checked_heavy_catalog(dataset.ROOT / "config/heavy-catalog.json",
                                                  family_products._family.CATALOG_SHA256)
            a, d, p, _ = cells
            primitives = SimpleNamespace(activity_field="a15_eta4", profile_ids=("inclusive",),
                activity=a, triggers=d, pairs=p, selected_triggers=list(OS),
                selected_pairs=[(entry["trigger_pdg"], entry["associate_pdg"])
                                for entry in model.fine_pairs(analysis)[1] if entry["trigger_pdg"] in OS])
            family_path = work / "family"
            family_products.write_products(family_path, primitives, family, source_sha256=SOURCE[0],
                content_sha256=SOURCE[1], analysis_sha256=SOURCE[2], analysis_version="2.5.0",
                trigger_selection="all_origins", catalog_pdgs=[row["pdg"] for row in catalog["states"]])
            bm_recipe = dataset.read_json(dataset.ROOT / "config/baryon-meson-comparison.json")
            bm_path = work / "baryon-meson.root"
            bm_value = bm.derive(parent, *SOURCE[:2], family_path,
                                 dataset.sha(family_path / "manifest.json"), bm_recipe)
            bm_value = bm.read(bm_path, bm.write(bm_value, bm_path))
            def expected_baryon(point):
                tune, trigger = point["tune"], point["trigger_pdg"]
                mesons = {p for p in OS[trigger] if abs(p) < 1000}
                baryons = set(OS[trigger]) - mesons
                def value(events):
                    bo, bs, eligible = count_pairs(events, trigger, baryons)
                    mo, ms, _ = count_pairs(events, trigger, mesons)
                    return {"Y_B": ratio(bo-bs, eligible), "Y_M": ratio(mo-ms, eligible),
                            "D": ratio(mo-ms-bo+bs, eligible), "R_BM": ratio(bo-bs, mo-ms)}[point["observable"]]
                bo, bs, eligible = count_pairs(rows[tune], trigger, baryons)
                mo, ms, _ = count_pairs(rows[tune], trigger, mesons)
                self.assertEqual([point[key] for key in ("baryon_os", "baryon_ss", "meson_os",
                                                        "meson_ss", "trigger_count")],
                                 [bo, bs, mo, ms, eligible])
                center = value(rows[tune])
                leaves = [value(complement(rows[tune], i)) for i in range(10)]
                return center, leaves, exposures[tune], True
            self.check_companion(bm_value, expected_baryon)
