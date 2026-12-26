# Equal-exposure projections

[Study runs](studies.md) produce projections by default. To save block counts
for later reduction, add `--projections` to the [analyzed scan](acceptance.md#equal-size-tune-samples).
Use its input manifest and digest, and an existing external `WORK` directory.
This example selects all heavy η and central charged activity.

```sh
./hadronization balance-scan "$ANALYZED" "$WORK/counts.tsv" \
  --manifest "$INPUTS" --manifest-sha "$INPUT_SHA" \
  --trigger-eta all --associate-eta all --activity-eta 1 \
  --projections "$WORK/projections.tsv"
```

Set `PROJECTIONS_SHA` to the receipt's `projections_sha256`. Keep the entire
TSV, including any `#windows` line. The reducer takes the selection from it.

```sh
./hadronization projections --input "$WORK/projections.tsv" \
  --sha256 "$PROJECTIONS_SHA" --output "$WORK/projections.json"
```

The JSON schema is `hadronization_sample_projections_v1`. It records the
count digest, axes, event total per tune, optional fixed cuts and nondefault
selection. Each tune has block exposures, thresholds and five tables.
Pair projections use the requested trigger and associate windows. Spectra
use the **trigger** window. Balance profile numbers never override these cuts.
The accepted campaign allows either heavy window to be `all` with charged
activity `1` or `4`. Other activity windows require
[matching counters](acceptance.md#analyzed-root-trees).

| Table | Definition |
|---|---|
| `multiplicity` | Probability per integer bin for η1, η4 and any additional selected counter. Each must lie in 0–4095. Bins above the last observation in each marginal have zero count. |
| `spectra` | Probability per bin for each of ten signed species. Final selected hadrons with status 81–89 enter the species denominator for pT, η and φ. |
| `correlations` | OS, SS and OS−SS ordered-pair densities per trigger per radian. Each of four positive triggers includes all final origins and triggers without associates. Distinct final open associates require status 81–89. |
| `baryon_meson` | Net Λ, Σ and Ξ counts divided by the signed reference-meson count for the same trigger. Each of 32 channels has a pooled estimate and eleven activity classes. |
| `summed_baryon_meson` | Pooled net baryon and meson yields per trigger, their ratio and `meson_minus_baryon`, the net meson yield minus the net baryon yield. |

## Bins and normalization

`axes` gives the regular edges. η bins 0–99 cover [−4, 4] including both
endpoints. If the trigger window extends beyond these edges, bin 100
contains accepted η < −4 and bin 101 accepted η > 4. The pT endpoint
7000 GeV/c belongs to bin 109 and larger values enter bin 110. Include flow
bins when summing spectral probabilities.

`os_associate` identifies the opposite-sign partner. SS uses its conjugate.
Zero selects the **Angular sums** shown on study plots. These sums and
`summed_baryon_meson` use 42 charm or 59 beauty OS species. Mixed states
enter beauty only. **Full balance** A–D includes 19 additional mixed charm
partners, giving 61 charm and 59 beauty. For the paper sample and cuts,
compare the integrated charm OS−SS density with `published_sector_sum`
in class 0 of `closure.csv`. The full charm sum also includes `mixed`.

Identified correlations include reference mesons and trigger antiparticles. Δφ is
trigger φ minus associate φ wrapped over 100 bins on [−π/2, 3π/2). Multiply
each density by its width before summing. Numerators and denominators are
pooled counts before width division.

Only `baryon_meson` uses activity classes. Class 0 pools all events. Classes
1–11 run from highest to lowest activity. Each deletion recomputes tune-local
percentiles unless `--fixed-nch` supplies ten common cuts. Use identical cuts
when reducing matching balance tables.

## Comparing tunes

Each estimate includes a center, ten matched deletions, support and error
status. For OS−SS, `ABSENT` means no pairs, `CANCELLED` means equal nonzero
counts and `OBSERVED` means a nonzero difference. An absent bin retains
its center and ten deletions. When a spread can be calculated, the JSON
keeps it in `jackknife_standard_error` and `jackknife_variance`, sets
`standard_error` and `variance` to null and reports `WITHHELD_ZERO_SUPPORT`.
Populated cancellations keep their usual uncertainty checks. Missing
denominators give null centers. Study plots mark absent support with ×
and undefined values with a foot tick.

Study uncertainties require ten equal, nonempty event blocks per tune.
For available estimates, within-tune covariance is 9/10 times the sum of
products of paired deviations from the deletion means.

The [contrast CSV](studies.md#verify-and-reuse-results) aligns multiplicity
bins through each tune pair's larger observed maximum. It records acceptance,
activity estimator, count digest and both tunes' class bounds where applicable.
A custom estimator includes the exact interval.

If either tune has `ABSENT` support, including a padded multiplicity bin,
the CSV and plots withhold both comparison errors. Defined contrasts keep
their values with `WITHHELD_UNCERTAINTY`. A zero reference still gives an
undefined ratio. This rule also applies when exporting older v1 projections
that recorded an empty bin as `AVAILABLE_ZERO_DISPERSION`.

For differences and ratios, vary each independent tune while holding the
other fixed and add the two jackknife variances. For (A/M)/(B/N), require
a resolved reference numerator B. Its additive variance uses 10/9 times
the sum of squared deviations of its ten block counts. The ratio variance
uses 9/10 per deletion family.
For activity ratios, B/N must exist in the pooled sample and every deletion.
Rebuild older projections lacking `numerator_delete_one` before exporting ratios.
