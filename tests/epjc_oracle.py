"""Validate the full-flavour EPJC balance and reference tables from K=10 counts."""
import argparse
import csv
import gzip
import json
import math
import sys
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path


TUNES = {"MONASH": "Monash", "JUNCTIONS": "SJ", "CLOSEPACKING": "CP"}
TRIGGERS = {421: "D0", 4122: "Lambda_c+", 521: "B+", 5122: "Lambda_b0"}
SECTORS = {"charm": (4122, 421, 1, 61), "beauty": (5122, 521, -1, 59)}
DISPLAY = {
    "charm": {411, 421, 431, 4112, 4122, 4212, 4222},
    "beauty": {511, 521, 531, 541, 5112, 5122, 5212, 5222},
}
EDGES = (0, 1, *range(10, 101, 10))
TWO_SIDED = 2.2621571628540993
ONE_SIDED = 1.8331129326536335
SIMULTANEOUS = 5.045639667266529  # One-sided Bonferroni t9 for 144 groups.


def equal(actual, expected, label):
    if actual != expected:
        raise ValueError(f"{label}: got {actual!r}, expected {expected!r}")


def numeric(actual, expected, label):
    if actual == "":
        actual = None
    if actual is None or expected is None:
        equal(actual, expected, label)
    elif isinstance(actual, bool) or not math.isclose(
        float(actual), float(expected), rel_tol=2e-10, abs_tol=2e-13
    ):
        raise ValueError(f"{label}: got {actual!r}, expected {float(expected)!r}")


def index(rows, fields):
    result = {}
    for row in rows:
        key = tuple(row[field] for field in fields)
        if key in result:
            raise ValueError(f"Duplicate row for {fields} = {key}")
        result[key] = row
    return result


def pooled_and_deleted(blocks):
    pooled = sum(blocks)
    return (pooled, *(pooled - block for block in blocks))


def dispersion(samples, factor):
    mean = sum(samples) / 10
    return factor * sum((sample - mean) ** 2 for sample in samples)


@dataclass
class Estimate:
    values: tuple
    reasons: tuple

    @property
    def variance(self):
        if self.values[0] is None or self.reasons:
            return None
        return dispersion(self.values[1:], Fraction(9, 10))

    @property
    def error(self):
        variance = self.variance
        return None if variance is None else math.sqrt(variance)

    @property
    def status(self):
        if self.values[0] is None:
            return "undefined"
        return "unstable" if self.reasons else "valid"

    def check_json(self, saved, label, inherited_zero_flag=False, upstream_undefined=False):
        center_status = "AVAILABLE"
        uncertainty = "AVAILABLE"
        if self.status == "undefined":
            center_status = "UNAVAILABLE_INPUT" if upstream_undefined else "POOLED_DENOMINATOR_ZERO"
        if "DENOMINATOR_STATISTICALLY_UNRESOLVED" in self.reasons:
            center_status = "UNSTABLE_DENOMINATOR"
        if self.status != "valid":
            uncertainty = "WITHHELD_INPUT" if upstream_undefined else "WITHHELD_DENOMINATOR"
        elif self.variance == 0:
            uncertainty = "AVAILABLE_ZERO_DISPERSION"
        equal(saved["center_status"], center_status, f"{label}.center_status")
        actual = saved["uncertainty_status"]
        if inherited_zero_flag and uncertainty.startswith("AVAILABLE"):
            # Supplement yields inherit the published template's uncertainty flag.
            # Their dispersion is independently checked using the numeric fields.
            equal(actual in {"AVAILABLE", "AVAILABLE_ZERO_DISPERSION"}, True,
                  f"{label}.uncertainty_status")
        else:
            equal(actual, uncertainty, f"{label}.uncertainty_status")
        equal(saved["reasons"], list(self.reasons), f"{label}.reasons")
        equal(len(saved["delete_one"]), 10, f"{label}.delete_one length")
        for i, (got, want) in enumerate(zip(
            [saved["center"], *saved["delete_one"]], self.values
        )):
            numeric(got, want, f"{label} sample {i}")
        numeric(saved["variance"], self.variance, f"{label}.variance")
        numeric(saved["standard_error"], self.error, f"{label}.standard_error")

    def check_csv(self, row, name, label):
        numeric(row[name], self.values[0], f"{label}.{name}")
        numeric(row[name + "_se"], self.error, f"{label}.{name}_se")
        equal(row[name + "_status"], self.status, f"{label}.{name}_status")


def quotient(numerators, denominators):
    return tuple(Fraction(n, d) if d else None for n, d in zip(numerators, denominators))


def screened(values, counts):
    center, *leaves = counts
    reasons = []
    if values[0] is not None:
        if None in values[1:]:
            reasons.append("LEAVE_DENOMINATOR_OR_INPUT_UNAVAILABLE")
        if 0 in leaves:
            reasons.append("LEAVE_DENOMINATOR_ZERO_OR_UNAVAILABLE")
        if any(leaf * center < 0 for leaf in leaves):
            reasons.append("LEAVE_DENOMINATOR_SIGN_CHANGE")
        if abs(center) <= TWO_SIDED * math.sqrt(
            dispersion(tuple(map(Fraction, leaves)), Fraction(10, 9))
        ):
            reasons.append("DENOMINATOR_STATISTICALLY_UNRESOLVED")
    return Estimate(values, tuple(sorted(reasons)))


def ratio(n, d):
    return screened(quotient(n, d), d)


def multiply(a, b):
    return tuple(x * y for x, y in zip(a, b))


def kind(pdg):
    return "baryon" if abs(pdg) // 1000 % 10 else "meson"


def mixed(pdg):
    quark_digits = str(abs(pdg) // 10 % 1000)
    return "4" in quark_digits and "5" in quark_digits


def csv_row(table, key, **metadata):
    row = table.pop(tuple(map(str, key)))
    for field, value in metadata.items():
        equal(row[field], str(value), f"{key}.{field}")
    return row


def csv_label(tune, cls):
    percentile = "0-100" if cls == 0 else f"{EDGES[cls - 1]}-{EDGES[cls]}"
    return TUNES[tune], cls, percentile


def check_boundaries(data):
    boundaries = index(data["class_boundaries"], ("tune_id", "class_id"))
    deletions = index(data["class_boundary_deletions"], ("tune_id", "class_id", "omitted_block"))
    equal(len(boundaries), 36, "class boundary count")
    equal(len(deletions), 396, "class boundary deletion count")
    for tune in TUNES:
        for cls in range(12):
            boundary = boundaries[tune, cls]
            equal(boundary["boundary_status"], "RESOLVED", (tune, cls))
            equal(boundary["coverage_status"], "COMPLETE_K10", (tune, cls))
            for omitted in range(11):
                key = tune, cls, omitted
                deletion = deletions[key]
                equal(deletion["status"], "RESOLVED", key)
                for field, original in (("low", "actual_integer_low"),
                                        ("high", "actual_integer_high"), ("empty", "empty")):
                    equal(deletion[field], boundary[original], (key, field))


def validate(data, tables):
    equal(data["schema"], "hadronization_epjc_balance_v1", "schema")
    equal(data["mode"], "full_flavour", "mode")
    check_boundaries(data)
    groups = index(data["observables"], ("tune", "class_id", "trigger_pdg"))
    comparisons = index(data["comparisons"], (
        "tune", "class_id", "sector", "baryon_associate_pdg", "meson_associate_pdg",
    ))
    equal(len(groups), 144, "observable groups")
    equal(len(comparisons), 4320, "comparisons")
    raw, counts, totals, exposures = {}, {}, {}, {}
    names = {}
    for key, group in groups.items():
        tune, cls, trigger = key
        alias, _, percentile = csv_label(tune, cls)
        sector = "charm" if trigger in (421, 4122) else "beauty"
        equal(group["sector"], sector, key)
        species = index(group["species"], ("associate_pdg",))
        equal(len(species), SECTORS[sector][3], key)
        equal(group["state_count"], len(species), key)
        displayed = {pdg for pdg, in species if abs(pdg) in DISPLAY[sector]}
        equal(len(displayed), len(DISPLAY[sector]), key)
        equal(group["displayed_associate_pdgs"], sorted(displayed), key)
        raw[key] = {}
        counts[key] = {}
        for (pdg,), record in species.items():
            blocks = record["blocks_os_ss_trigger"]
            label = (*key, pdg)
            equal(len(blocks), 10, label)
            for block in blocks:
                if len(block) != 3 or any(type(x) is not int or x < 0 for x in block):
                    raise ValueError(f"{label}: invalid OS/SS/trigger block {block!r}")
            os_counts, ss_counts, trigger_counts = zip(*blocks)
            trigger_samples = pooled_and_deleted(trigger_counts)
            equal(exposures.setdefault(key, trigger_samples), trigger_samples, label)
            raw[key][pdg] = blocks
            counts[key][pdg] = pooled_and_deleted([a - b for a, b in zip(os_counts, ss_counts)])
            names[label] = record["name"]

        net = counts[key]
        trigger_samples = exposures[key]

        def summed(pdgs):
            return tuple(sum(net[pdg][i] for pdg in pdgs) for i in range(11))

        total = totals[key] = summed(net)
        closure = csv_row(tables["closure"], (alias, cls, trigger), percentile=percentile,
                          trigger=TRIGGERS[trigger], species=len(species),
                          displayed_species=len(displayed))
        balance = ratio(total, trigger_samples)
        epsilon = Estimate(tuple(1 - value for value in balance.values), balance.reasons)
        for json_name, csv_name, estimate in (
            ("total", "S", balance),
            ("epsilon", "epsilon", epsilon),
            ("displayed_sum", "shown", ratio(summed(displayed), trigger_samples)),
            ("displayed_fraction", "coverage", ratio(summed(displayed), total)),
            ("baryon_fraction", "baryon", ratio(summed([p for p in net if kind(p) == "baryon"]), total)),
            ("meson_fraction", "meson", ratio(summed([p for p in net if kind(p) == "meson"]), total)),
        ):
            estimate.check_json(group[json_name], f"{key}.{json_name}")
            estimate.check_csv(closure, csv_name, key)
        ratio(summed([p for p in net if mixed(p)]), trigger_samples).check_csv(closure, "mixed", key)
        legacy = [p for p in net if sector == "beauty" or not mixed(p)]
        ratio(summed(legacy), trigger_samples).check_csv(closure, "published_sector_sum", key)
        center, error = epsilon.values[0], epsilon.error
        for field, multiplier in (
            ("epsilon_low95", -TWO_SIDED), ("epsilon_high95", TWO_SIDED),
            ("epsilon_one_sided_low95", -ONE_SIDED),
            ("epsilon_simultaneous_lower95", -SIMULTANEOUS),
        ):
            numeric(closure[field], center + multiplier * error, (key, field))
        positive = center > ONE_SIDED * error
        equal(closure["epsilon_positive_one_sided_95"], str(positive), key)
        equal(closure["epsilon_positive_two_sided_95"], str(center > TWO_SIDED * error), key)
        saved_epsilon = group["epsilon"]
        numeric(saved_epsilon["t9_critical_one_sided_0_05"], ONE_SIDED, key)
        numeric(saved_epsilon["t9_statistic"], float(center) / error if error else None, key)
        equal(saved_epsilon["test_positive_t9_alpha_0_05"],
              "REJECT_ZERO" if positive else "DO_NOT_REJECT", key)

        fractions = []
        for (pdg,), record in species.items():
            supported = any(os_count or ss_count for os_count, ss_count, _ in raw[key][pdg])
            support = "no_pairs" if not supported else "present" if net[pdg][0] else "balance_zero"
            equal(record["support_status"], "POPULATED" if supported else "ZERO_SUPPORT", key)
            equal(record["kind"], kind(pdg), (*key, pdg))
            row = csv_row(tables["partners"], (alias, cls, trigger, pdg),
                          percentile=percentile, trigger=TRIGGERS[trigger], ss_pdg=-pdg,
                          os_name=record["name"], type=kind(pdg), displayed=pdg in displayed,
                          has_c_and_b=mixed(pdg), support=support)
            y, b = ratio(net[pdg], trigger_samples), ratio(net[pdg], total)
            inherited_zero_flag = sector == "charm" and mixed(pdg)
            y.check_json(record["yield"], f"{key}/{pdg}.yield", inherited_zero_flag)
            b.check_json(record["fraction"], f"{key}/{pdg}.fraction")
            y.check_csv(row, "Y", (*key, pdg))
            b.check_csv(row, "b", (*key, pdg))
            fractions.append(b.values)
        equal(tuple(map(sum, zip(*fractions))), (1,) * 11, (key, "fraction sum"))

    for tune in TUNES:
        for trigger in TRIGGERS:
            integrated = raw[tune, 0, trigger]
            classes = [raw[tune, cls, trigger] for cls in range(1, 12)]
            for group in classes:
                equal(group.keys(), integrated.keys(), (tune, trigger, "class species"))
            for pdg, blocks in integrated.items():
                for i, block in enumerate(blocks):
                    subtotal = [sum(values) for values in zip(*(group[pdg][i] for group in classes))]
                    equal(block, subtotal, (tune, trigger, pdg, i + 1, "class sum"))

        for cls in range(12):
            alias, _, percentile = csv_label(tune, cls)
            for sector, (baryon, meson, sign, _) in SECTORS.items():
                bk, mk = (tune, cls, baryon), (tune, cls, meson)
                bt, mt = exposures[bk], exposures[mk]
                ba, ma = totals[bk], totals[mk]
                correction = screened(quotient(multiply(ba, mt), multiply(ma, bt)), ma)
                prefix = alias, cls, sector
                metadata = dict(percentile=percentile, lambda_pdg=baryon, meson_pdg=meson)
                correction.check_csv(csv_row(tables["corrections"], prefix, **metadata), "C", prefix)
                for mp, mn in counts[mk].items():
                    bp = sign * mp
                    bn = counts[bk][bp]
                    label = tune, cls, sector, bp, mp
                    record = comparisons.pop(label)
                    uncorrected = quotient(multiply(bn, mt), multiply(mn, bt))
                    corrected = quotient(multiply(bn, ma), multiply(mn, ba))
                    reconstructed = tuple(v / c if v is not None and c else None
                                          for v, c in zip(uncorrected, correction.values))
                    equal(corrected, reconstructed, (label, "exact rational identity"))
                    row = csv_row(
                        tables["ratios"], (*prefix, bp, mp), **metadata,
                        os_lambda_name=names[(*bk, bp)], os_meson_name=names[(*mk, mp)],
                        displayed=abs(mp) in DISPLAY[sector],
                    )
                    valid_labels = ({"undefined"} if corrected[0] is None else
                                    {"equal_exact_rational", "equal_within_roundoff"})
                    if row["identity"] not in valid_labels:
                        raise ValueError(f"{label}: invalid identity label")
                    for name, estimate in (
                        ("C", correction), ("K_raw", screened(uncorrected, mn)),
                        ("K_corrected", screened(corrected, mn)),
                        ("K_raw_over_C", screened(reconstructed, mn)),
                    ):
                        estimate.check_json(record[name], f"{label}.{name}",
                                            upstream_undefined=name == "K_raw_over_C"
                                            and uncorrected[0] is None)
                        estimate.check_csv(row, name, label)
                    agreement = record["agreement"]
                    equal(len(agreement["delete_one_differences"]), 10, label)
                    for i, (difference, value) in enumerate(zip(
                        [agreement["center_difference"], *agreement["delete_one_differences"]],
                        corrected,
                    )):
                        numeric(difference, None if value is None else 0, (label, "agreement", i))
    equal(len(comparisons), 0, "extra comparisons")
    for name, table in tables.items():
        equal(len(table), 0, f"extra {name} rows")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("balance", type=Path, metavar="BALANCE_JSON_OR_GZ")
    parser.add_argument("references", type=Path, metavar="REFERENCE_CSV_DIRECTORY")
    args = parser.parse_args()
    domains = {
        "closure": ("tune", "class_id", "trigger_pdg"),
        "partners": ("tune", "class_id", "trigger_pdg", "os_pdg"),
        "corrections": ("tune", "class_id", "sector"),
        "ratios": ("tune", "class_id", "sector", "os_lambda_pdg", "os_meson_pdg"),
    }
    try:
        reader = gzip.open if args.balance.suffix == ".gz" else open
        with reader(args.balance, "rt", encoding="utf-8") as stream:
            data = json.load(stream)
        tables = {}
        for name, fields in domains.items():
            with (args.references / f"{name}.csv").open(encoding="utf-8", newline="") as stream:
                tables[name] = index(csv.DictReader(stream), fields)
        validate(data, tables)
    except (OSError, ValueError, KeyError, TypeError, IndexError, ArithmeticError) as error:
        print(f"EPJC validation failed: {error}", file=sys.stderr)
        return 1
    print("Validated K=10 balance, 144 closure groups, 8640 partners, "
          "72 corrections and 4320 ratio comparisons.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
