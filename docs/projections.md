# Equal-exposure paper projections

The optional scanner sidecar collects block counts from the same authenticated
analyzed ROOT files used for acceptance counts. Tune names and event totals
come from the input manifest. Each tune must have the same positive total.
The optional branches are event `a15_eta1`, heavy `selected`, `pt` and `phi`.
For example, with the manifest SHA-256 in `PIN` and new external output paths:

    python -m pipeline.epjc.scan "$ANALYZED" "$COUNTS" \
        --manifest "$MANIFEST" --manifest-sha "$PIN" --projections "$SIDECAR"
    ./hadronization projections --input "$SIDECAR" --sha256 "$PROJECTIONS_SHA" \
        --output "$RESULT"

Use the scan receipt's `projections_sha256` for `PROJECTIONS_SHA`. The
reducer prints the result digest. The JSON schema is
`hadronization_sample_projections_v1`. Under `tunes`, each exact tune name
maps to its block exposures, percentile thresholds and five tables.

| Table | Definition |
|---|---|
| `multiplicity` | Probability per integer bin of the stored charged activity in the eta1 and eta4 windows. The valid domain is 0–4095. Bins above the last observation in each marginal have exact zero count. |
| `spectra` | Probability per bin for each of the ten configured signed G9 species. Final selected hadrons with primary status 81–89 and absolute eta at most 4 enter the species total. The pt, eta and phi probabilities each use this same total. |
| `correlations` | Integrated OS, SS and OS-minus-SS ordered-pair densities per trigger per radian, for each of the four positive triggers. Both particles pass absolute eta at most 4. Triggers include all final origins and triggers without associates. Distinct final open associates must have primary status 81–89. |
| `baryon_meson` | Net Lambda, Sigma and Xi counts divided by the signed reference-meson net count, for all four triggers (P8). Each of 32 channels has one pooled and eleven activity-class estimates. |
| `summed_baryon_meson` | Integrated original-domain summed net baryon and meson yields per trigger, their ratio and the published difference `meson_minus_baryon`, equal to (net mesons minus net baryons) per trigger. |

The angular field `os_associate` identifies the OS partner. SS uses its
charge conjugate. Zero selects the historical sum of 42 charm or 59 beauty
OS species. Mixed charm–beauty states enter the beauty sector only in these
original-domain tables. Correlations include the reference mesons and
identified trigger antiparticles. The wrapped angle is trigger phi minus
associate phi over 100 bins on [−π/2, 3π/2). The density integral multiplies
each bin by its width. Numerator and denominator fields always contain the
pooled counts before the angular width division. P8 divides two signed
counts for the same trigger, so the common trigger exposure cancels.

Axes are serialized as edges in `axes`. The first regular bin has index 0.
Both physical endpoints of the spectra belong to regular bins. The pt
overflow index equals the number of regular bins. Spectral probabilities
include overflow. The three tables of binned distributions apply to pooled
activity. Class 0 in P8 is pooled. Classes 1–11 follow
`config/analysis.json` from highest to lowest activity, with ties assigned
to the lower-activity interval. Supply `--fixed-nch` followed by ten
strictly increasing nonnegative integer thresholds to use common absolute
multiplicity intervals for every tune and deletion. The document records
these inputs in `fixed_nch` and stores the thresholds in descending order
in each tune's `thresholds` array.

Each estimate includes the pooled value, ten common-block leave-one values,
finite-MC standard error, statuses, and numerator support. The reducer
applies the signed denominator screens from the EPJC estimator. Missing
pooled denominators produce null values. Unequal or empty blocks withhold
errors. Each P8 deletion recomputes tune-local percentiles and marks moving
or statistically unresolved bounds. For available estimates, reconstruct within-tune covariance as
9/10 times the sum of paired deviations from their respective deletion
means. Support distinguishes an absent numerator from signed cancellation.
The output contains absolute tune-local projections. No reference tune is
required.

For independent tune ratios, each point stores the ten additive numerator
complements in `numerator_delete_one`. For a ratio (A/M)/(B/N) the reference
net count B must be statistically resolved. Its variance as a total uses
10/9 times the sum of squared deviations of its ten block counts. The
reported ratio variance still uses 9/10 for each independent deletion
family. For P8 the reference meson count N moves to the numerator. Its
original ratio must still exist in the pooled sample and in every deletion.
If an older projection lacks these counts, rebuild it from the scan before
exporting new contrasts.
