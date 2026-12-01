# Clinical DataFrame Operations

## Choose a record selection or join

| What do you have? | What do you need? | Use |
| --- | --- | --- |
| One table with an operation date and a candidate date on each row | One closest or farthest eligible row per operation | [`select_by_date_difference`](#select-a-scan-relative-to-an-operation) |
| Separate operation and measurement tables | One matching measurement per operation, retaining unmatched operations | [`match_records_by_date`](#select-a-scan-relative-to-an-operation) |
| Several eligible scans or labs per operation | The closest N, or every record inside a time window | [`rank_records_by_date`](#preoperative-and-postoperative-scans-with-an-eligibility-window) |
| Feature and outcome tables with shared identifiers | Inspect key coverage and expected row counts, then merge with a declared relationship | [`audit_cohort_join`](cohort.md#audit-joins) and [`join_cohort_tables`](cohort.md#join-features-and-outcomes) |

## Explicit Date Handling

`date_difference`, `add_date_difference`, `age_at_date`, and `add_time_window_flag`
accept keyword-only `errors="coerce"` (the existing default) or `errors="raise"`.
Coercion makes malformed dates missing. Strict mode rejects malformed values but
permits genuinely absent dates. Missing dates yield missing differences and zero
time-window flags.

Scalars broadcast against vectors. Vectors must have equal lengths; Series must
have identical indices in the same order. Results preserve indices rather than
silently aligning unrelated rows. Aware timestamps use UTC elapsed time, including
DST offsets. Mixing naive and aware nonmissing dates raises.

Window bounds must be finite and nonnegative. Months mean 30.4375 days and years
365.25 days; `age_at_date` is elapsed age, not completed birthdays. For event/censor
selection and quality flags, use the [cohort module](cohort.md), not an absolute
date difference that could hide invalid chronology.

`fyron.dataframe` provides small, explicit helpers for deriving clinical columns from ordinary pandas DataFrames. Use it when you need stable one-hot indicators for delimited code strings or reusable date/time interval columns before cohort construction, phenotyping, preprocessing, survival analysis, or machine learning. ICD-10, OPS, MDC partition, encounter status, and Charlson helpers are also available here for compatibility, with their dedicated home in [`fyron.clinical_codes`](clinical-codes.md).

This module is not a replacement for pandas and it is not a validated terminology ontology. It gives researchers transparent, reviewable feature derivations that can be saved, inspected, and challenged in a study protocol.

## Install

```bash
uv add fyron
```

## Imports

```python
from fyron import dataframe as fdf
```

## API Contract

| Topic | Contract |
| --- | --- |
| Input shape | One-row-per-patient or one-row-per-event DataFrames with code or date columns. Scalar helpers also accept single code strings. |
| Required columns | Code columns named in the call, date columns for interval helpers, and optional ID columns kept by the caller for audit. |
| Return shape | DataFrame copies with derived columns, prevalence summary DataFrames, exploded long code tables, or `pandas.Series` interval outputs. |
| Saved artifacts | Save the enriched cohort table, code prevalence tables, date interval definitions, and the original raw code columns. |
| Failure modes | Missing columns, invalid time units, negative intervals when disallowed, malformed code strings, or overly broad categories requiring clinical review. |

## When To Use It

| Task | Helper |
| --- | --- |
| Convert ICD-10 strings into broad comorbidity features | `add_icd10_disease_groups` |
| Summarize ICD-10 disease-group prevalence | `icd10_group_prevalence` |
| Convert German OPS strings into broad procedure categories | `add_ops_categories` |
| Summarize OPS category prevalence | `ops_category_prevalence` |
| Add MDC medical/surgical/other partition from OPS codes | `add_mdc_partition` |
| Add Charlson Comorbidity Index columns | `add_charlson_comorbidity_columns` |
| Convert one-code-per-row tables into grouped code lists | `aggregate_code_rows`, `aggregate_ops_by_encounter` |
| Parse semicolon-separated code columns | `split_code_string`, `explode_code_column` |
| Add stable indicators for selected codes | `add_code_indicators` |
| Compute days, weeks, months, or years between dates | `date_difference`, `add_date_difference` |
| Compute age at baseline or scan date | `age_at_date` |
| Flag events inside an index-relative window | `add_time_window_flag` |

## Study Pattern

In most projects this module is used early, right after extraction and before statistical modeling:

```python
from fyron import dataframe as fdf

cohort = fdf.add_icd10_disease_groups(cohort, icd_col="icd10_codes")
cohort = fdf.add_ops_categories(cohort, ops_col="ops_codes")
cohort = fdf.age_at_date(
    cohort,
    birth_date_col="birth_date",
    reference_date_col="index_date",
    output_col="age_at_index",
)

code_qc = fdf.icd10_group_prevalence(cohort)
```

Save both `cohort` and `code_qc`. The enriched cohort becomes the modeling table; the prevalence table becomes a lightweight audit artifact for the methods supplement or internal review.

## ICD-10 Disease Groups

For new clinical coding work, prefer [`fyron.clinical_codes`](clinical-codes.md). The same ICD-10 helpers remain available here for existing DataFrame workflows.

ICD-10 helpers use broad pragmatic chapter-style groups such as cancer, cardiovascular, respiratory, gastrointestinal, renal/urologic, trauma, external cause, and healthcare encounter. These are useful for quick cohort description and feature engineering, but they should not replace a study-specific phenotype definition or validated comorbidity score.

```python
cohort = fdf.add_icd10_disease_groups(
    cohort,
    icd_col="diagnosis_codes",
    sep=";",
    prefix="icd10_group_",
)

prevalence = fdf.icd10_group_prevalence(cohort)
```

The output keeps the original `diagnosis_codes` column and adds binary columns such as `icd10_group_cancer`, `icd10_group_cardiovascular`, plus `icd10_groups` and `n_icd10_groups`.

### Built-In ICD-10 Groups

| Group | Typical ICD-10 chapter signal |
| --- | --- |
| Cancer | `C*` |
| Benign / In Situ Neoplasm | `D00-D48` |
| Hematologic / Immune | `D50-D89` |
| Infectious | `A*`, `B*` |
| Endocrine / Metabolic | `E*` |
| Mental Health | `F*` |
| Neurological | `G*` |
| Cardiovascular | `I*` |
| Respiratory | `J*` |
| Gastrointestinal | `K*` |
| Dermatologic | `L*` |
| Musculoskeletal / Autoimmune | `M*` |
| Renal / Urologic | `N*` |
| Obstetric / Perinatal | `O*`, `P*` |
| Congenital | `Q*` |
| Symptoms / Findings | `R*` |
| Trauma | `S*`, `T*` |
| Healthcare Encounter | `Z*` |
| External Cause | `V*`, `W*`, `X*`, `Y*` |
| Other | malformed or uncategorized non-empty codes |

## OPS Procedure Categories

For new OPS/MDC work, prefer [`fyron.clinical_codes`](clinical-codes.md). The same broad OPS category helpers remain available here for existing DataFrame workflows.

German OPS codes are grouped into broad procedure categories: diagnostic procedures, imaging, surgery, medication/therapy, radiation/nuclear medicine, intensive care, rehabilitation, and other. OPS coding can be site-specific, so treat these as transparent research features that still need clinical review.

```python
cohort = fdf.add_ops_categories(
    cohort,
    ops_col="ops_codes",
    sep=";",
    prefix="ops_category_",
)

ops_summary = fdf.ops_category_prevalence(cohort)
```

Use the summary table in supplements or QC notebooks to check whether procedure features match clinical expectations.

### Built-In OPS Categories

| Category | Typical OPS chapter signal |
| --- | --- |
| Diagnostic Procedures | `1-*`, `2-*` |
| Imaging | `3-*` |
| Surgery | `5-*` |
| Medication / Therapy | `6-*`, most `8-*` therapy codes |
| Radiation / Nuclear Medicine | `7-*` |
| Intensive Care | `8-98*` |
| Rehabilitation | `9-*` |
| Other | malformed or uncategorized non-empty codes |

## Generic Code Columns

Use the generic helpers for medication codes, local registry fields, procedure codes, or any delimited string column where exact code membership matters.

```python
long_codes = fdf.explode_code_column(
    cohort,
    code_col="medication_codes",
    output_col="medication_code",
)

cohort = fdf.add_code_indicators(
    cohort,
    code_col="medication_codes",
    codes=["L01XA01", "L01XA02"],
    prefix="atc_",
)
```

By default, codes are uppercased and spaces are removed. Dots are preserved unless you pass `remove_dots=True` through `normalize_code` directly. Preserve the raw source column alongside derived indicators so reviewers can trace the feature.

For multiple local definitions, pass a mapping. This gives stable, readable output names without repeating code lists across notebooks.

```python
cohort = fdf.add_code_indicators(
    cohort,
    code_col="procedure_codes",
    codes={
        "has_biopsy": ["1-440", "1-444"],
        "has_resection": ["5-324", "5-325"],
    },
    prefix="proc_",
)
```

## Date And Time Features

Date helpers use the same clinical time-unit convention as cohort endpoint helpers: months are `30.4375` days and years are `365.25` days.

```python
cohort = fdf.add_date_difference(
    cohort,
    start_col="baseline_ct_date",
    end_col="surgery_date",
    output_col="days_ct_to_surgery",
    unit="days",
    allow_negative=False,
)

cohort = fdf.age_at_date(
    cohort,
    birth_date_col="birth_date",
    reference_date_col="baseline_ct_date",
    output_col="age_at_ct",
)

cohort = fdf.add_time_window_flag(
    cohort,
    date_col="biopsy_date",
    index_date_col="baseline_ct_date",
    output_col="biopsy_within_30d",
    before=30,
    after=30,
)
```

`add_time_window_flag` computes the event date relative to the index date. Negative values are before the index, positive values are after the index.

## Function Guide

| Function | Purpose | Returns |
| --- | --- | --- |
| `normalize_code` | Normalize one clinical code string. | string or `None` |
| `split_code_string` | Parse one delimited code cell. | list of codes |
| `explode_code_column` | Convert a wide delimited code column to one row per code. | DataFrame |
| `aggregate_code_rows` | Convert one-code-per-row tables to grouped code lists. | DataFrame |
| `aggregate_ops_by_encounter` | Convert one-OPS-per-row procedure tables to encounter-level lists. | DataFrame |
| `add_code_indicators` | Add exact-code binary indicators. | DataFrame copy |
| `classify_icd10` | Classify one ICD-10 code into a broad disease group. | group name or `None` |
| `classify_icd10_string` | Classify all ICD-10 codes in one delimited cell. | set of group names |
| `add_icd10_disease_groups` | Add ICD-10 disease-group indicator columns. | DataFrame copy |
| `icd10_group_prevalence` | Summarize ICD-10 group indicator columns. | prevalence DataFrame |
| `classify_ops` | Classify one German OPS code into a broad procedure category. | category name or `None` |
| `classify_ops_string` | Classify all OPS codes in one delimited cell. | set of category names |
| `add_ops_categories` | Add OPS category indicator columns. | DataFrame copy |
| `ops_category_prevalence` | Summarize OPS category indicator columns. | prevalence DataFrame |
| `normalize_ops_codes` | Parse scalar, delimited, list-like, or iterable OPS values. | list of codes |
| `get_ops_chapter` | Extract the one-digit OPS chapter. | string or `None` |
| `classify_mdc_partition` | Classify OPS values as `surgical`, `medical`, or `other`. | string |
| `add_mdc_partition` | Add MDC partition and source columns. | DataFrame copy |
| `classify_elective_status` | Classify encounter type as elective, non-elective, or unknown. | string |
| `add_encounter_type_features` | Add normalized encounter type and elective-status columns. | DataFrame copy |
| `derive_charlson_category` | Bin Charlson scores into ordered categories. | Categorical |
| `classify_charlson_comorbidities` | Classify ICD-10 values into Charlson indicators. | dict |
| `charlson_comorbidity_index` | Calculate a scalar Charlson score from ICD-10 values. | integer or `None` |
| `add_charlson_comorbidity_columns` | Add Charlson score/category and indicator columns. | `(DataFrame, skipped_reason)` |
| `date_difference` | Compute interval between two date arrays/scalars. | Series |
| `add_date_difference` | Add an interval column to a DataFrame. | DataFrame copy |
| `age_at_date` | Add age in years at a reference date. | DataFrame copy |
| `add_time_window_flag` | Flag whether a date falls inside an index-relative window. | DataFrame copy |

## Common Pitfalls

- Broad ICD-10 and OPS groups are feature-engineering assumptions, not validated disease ontologies.
- Keep raw code columns and code-system metadata whenever possible.
- Use prefixed indicator columns to avoid spaces and slashes in downstream ML formulas.
- Check whether repeated codes should count once per patient or once per event before exploding.
- Define the index date before creating time-window flags.
- Use `allow_negative=False` when a negative interval indicates a data error for the study.

## Related Modules

- [FHIR REST](fhir/rest.md) extracts source resources that often contain ICD, OPS, medication, and observation codes.
- [Clinical Codes](clinical-codes.md) is the dedicated namespace for ICD-10, OPS, MDC partition, encounter status, and Charlson helpers.
- [Phenotyping](phenotyping.md) builds explicit rule-based patient flags from code, lab, and medication tables.
- [Cohort Tables](cohort.md) joins derived features with endpoints and validates cohort shape.
- [Preprocessing QC](preprocessing.md) handles imputation, train/test encoding, and leakage checks after feature derivation.
- [Machine Learning](ml.md) trains and evaluates models once a cohort table and feature matrix are ready.

## Select a scan relative to an operation

Use the helper that matches the shape of your data. Both helpers choose by **absolute elapsed time** and report a **signed** difference (scan minus operation). Specify `before` for preoperative scans, `after` for postoperative scans or `either` for both. An exact timestamp is eligible in all three modes. Use `select="farthest"` for the greatest distance.

```python
from fyron.dataframe import match_records_by_date, select_by_date_difference

# Separate tables: retain every operation, including those with no eligible scan.
pre = match_records_by_date(
    operations, scans, by="patient_id", reference_col="operation_time",
    date_col="scan_time", direction="before", naive_tz="Europe/Berlin", prefix="pre_",
)
# pre_scan_time, pre_series_uid, pre_date_difference (in days by default)

# Already joined: choose one eligible scan per operation, in months.
chosen = select_by_date_difference(
    candidates, by=["patient_id", "operation_id"], reference_col="operation_time",
    date_col="scan_time", direction="after", select="nearest", unit="months",
)
```

Missing dates or keys never match. In the single-table example, groups without an eligible row drop out. In the two-table example, unmatched operations keep missing scan fields and the same scan may match multiple operations. By default, ties choose the first candidate in input order. Use `tie_break_by` to specify a reproducible preference. Invalid dates raise.

Aware timestamps compare in UTC. By default, mixing naive and aware dates raises. If a naive timestamp represents a known local time, supply its timezone with `naive_tz`; ambiguous or nonexistent local times at daylight-saving transitions raise. Localize columns separately before matching if their naive times represent different zones. Dates without times represent midnight. Durations can be fractional: one week is 7 days, one month is 30.4375 days and one year is 365.25 days. The existing `date_difference` and `add_date_difference` helpers also accept `naive_tz`.

### Preoperative and postoperative scans with an eligibility window

For each operation below, select the closest **strictly earlier** scan within 30 days and the closest **strictly later** scan within 7 days. Both window limits are inclusive. When two scans are equally distant, this example’s protocol prefers more slices and then the smallest series ID. Keep slice counts numeric. Missing tie-break values sort last and remaining ties use input order.

```python
import pandas as pd
from fyron.dataframe import match_records_by_date, rank_records_by_date

operations = pd.DataFrame({"patient": ["A", "B"], "operation_id": [1, 2],
                           "operation_time": ["2025-06-10 14:00", "2025-06-15 09:00"]})
scans = pd.DataFrame({"patient": ["A", "A", "A"], "series": ["s1", "s2", "s3"],
                      "scan_time": ["2025-06-09 14:00", "2025-06-09 14:00", "2025-06-11 14:00"],
                      "slices": [100, 200, 150]})

rules = dict(by="patient", reference_col="operation_time", date_col="scan_time",
             unit="days", naive_tz="Europe/Berlin", allow_exact_matches=False,
             tie_break_by={"slices": False, "series": True}, return_report=True)
pre = match_records_by_date(operations, scans, direction="before", max_gap=30, prefix="pre_", **rules)
post = match_records_by_date(pre["data"], scans, direction="after", max_gap=7, prefix="post_", **rules)
paired = post["data"]  # A has s2 (-1 day) and s3 (+1 day); B stays unmatched.
print(pre["report"]["rows"])
```

For the three closest earlier scans, use the long-format helper. Set `n=None` to get every eligible scan in the window. A cutoff tie is resolved using the same priority rules, so `n=3` yields at most three rows per operation.

```python
top = rank_records_by_date(operations, scans, direction="before", max_gap=30, n=3, **rules)
all_pre = rank_records_by_date(operations, scans, direction="before", max_gap=30, n=None, **rules)
print(top["data"][["operation_id", "matched_series", "matched_rank", "matched_date_difference"]])
```

Ranked data contains eligible pairs only and repeats the anchor index. Keep an operation ID to identify the anchor. With `return_report=True`, all three selection helpers return `data`, `report["rows"]` and `report["summary"]`. The report counts eligible candidates **before** top-N selection and candidates tied at the best distance **before** tie-breaking. It distinguishes absent records, missing keys or dates, direction exclusions and out-of-window records. `anchor_position` is zero-based input order; for single-table selection it identifies the first input row of each group.

For prejoined data, pass the same window and tie options to `select_by_date_difference` and group by patient and operation ID. Existing calls keep unlimited distance, inclusive exact matches, first-input tie resolution and their original DataFrame return. Excluding exact matches distinguishes timestamps; date-only inputs cannot establish the order of two events on the same day.

### Select among repeated lab results

This example selects a final creatinine result collected in the seven days before each operation. For equally close collection times it prefers the higher numeric quality score, then the ascending result ID. The measured creatinine value plays no part in the ranking.

```python
labs = pd.DataFrame({
    "patient": ["A", "A"], "test": ["creatinine", "creatinine"],
    "status": ["final", "final"], "collected": ["2025-06-09 08:00"] * 2,
    "quality_score": [1, 2], "result_id": ["L01", "L02"],
    "creatinine_mg_dl": [0.9, 1.0],
})
eligible = labs.loc[labs["test"].eq("creatinine") & labs["status"].eq("final")]
baseline = match_records_by_date(
    operations, eligible, by="patient", reference_col="operation_time",
    date_col="collected", direction="before", allow_exact_matches=False,
    max_gap=7, unit="days", naive_tz="Europe/Berlin", prefix="lab_",
    tie_break_by={"quality_score": False, "result_id": True}, return_report=True,
)
assert baseline["data"].iloc[0]["lab_result_id"] == "L02"
```

This selection uses specimen collection time. If your study requires a result to have been available at the operation, also check its release timestamp against that particular operation before ranking candidates.
