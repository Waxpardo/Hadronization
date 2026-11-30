"""Plot saved multiplicity standard errors from a JSON point export."""

import argparse
from array import array
import json
from pathlib import Path


def precision_points(payload, tune):
    filters = {
        "role_id": "multiplicity.composite", "tune_id": tune,
        "quantity": "normalized_distribution", "reference_tune_id": None,
    }
    rows = []
    for point in payload["points"]:
        curve = point["key"]["curve"]
        bins = point["key"]["bins"]
        if (any(curve.get(field) != value for field, value in filters.items()) or
                len(bins) != 1 or bins[0]["flow"] != "REGULAR"):
            continue
        low, high = (float.fromhex(bins[0][bound]) for bound in ("low", "high"))
        error = point["standard_error"]
        if (point["uncertainty_status"] in ("AVAILABLE", "AVAILABLE_ZERO_DISPERSION")
                and error is not None):
            rows.append(((low + high) / 2, float.fromhex(error)))
    return sorted(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("points", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--tune", default="MONASH")
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink() or args.output.suffix != ".pdf":
        parser.error("choose an unused .pdf output")
    payload = json.loads(args.points.read_text(encoding="utf-8"))
    points = precision_points(payload, args.tune.upper())
    if not points:
        parser.error("no available normalized multiplicity errors match this tune")
    try:
        import ROOT
    except ModuleNotFoundError:
        parser.error("this example needs PyROOT")
    ROOT.gROOT.SetBatch(True)
    x, y = (array("d", values) for values in zip(*points))
    graph = ROOT.TGraph(len(points), x, y)
    graph.SetMarkerStyle(20)
    label = "TEST_ONLY " if payload.get("sample_kind") == "TEST_ONLY" else ""
    graph.SetTitle(f"{label}{args.tune.upper()} multiplicity precision;"
                   "Charged primaries;Standard error of probability")
    canvas = ROOT.TCanvas("multiplicity_precision", "", 850, 560)
    canvas.SetLeftMargin(.14)
    graph.Draw("AP")
    canvas.SaveAs(str(args.output))
    if not args.output.is_file() or args.output.stat().st_size == 0:
        parser.error("ROOT did not create the PDF")


if __name__ == "__main__":
    main()
