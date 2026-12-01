"""Clinical DataFrame operations for transparent feature derivation."""

from __future__ import annotations

from bisect import bisect_left, bisect_right

import re
import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Literal

import numpy as np
import pandas as pd
from ._dates import date_difference as _date_difference, parse_dates, time_unit_factor

from .clinical_codes import (
    CHARLSON_CATEGORY_ORDER,
    CHARLSON_WEIGHTS,
    ENCOUNTER_TYPE_MAPPING,
    add_charlson_comorbidity_columns,
    add_encounter_type_features,
    add_mdc_partition,
    aggregate_code_rows,
    aggregate_ops_by_encounter,
    charlson_comorbidity_index,
    classify_charlson_comorbidities,
    classify_elective_status,
    classify_mdc_partition,
    derive_charlson_category,
    get_ops_chapter,
    normalize_ops_codes,
)

TimeUnit = Literal["days", "weeks", "months", "years"]

ICD10_DISEASE_GROUPS = [
    "Cancer",
    "Benign / In Situ Neoplasm",
    "Hematologic / Immune",
    "Infectious",
    "Endocrine / Metabolic",
    "Mental Health",
    "Neurological",
    "Cardiovascular",
    "Respiratory",
    "Gastrointestinal",
    "Dermatologic",
    "Musculoskeletal / Autoimmune",
    "Renal / Urologic",
    "Obstetric / Perinatal",
    "Congenital",
    "Symptoms / Findings",
    "Trauma",
    "Healthcare Encounter",
    "External Cause",
    "Other",
]

OPS_CATEGORIES = [
    "Diagnostic Procedures",
    "Imaging",
    "Surgery",
    "Medication / Therapy",
    "Radiation / Nuclear Medicine",
    "Intensive Care",
    "Rehabilitation",
    "Other",
]


def normalize_code(
    value: Any,
    *,
    uppercase: bool = True,
    remove_spaces: bool = True,
    remove_dots: bool = False,
) -> str | None:
    """Normalize one clinical code value for matching.

    Parameters
    ----------
    value
        Raw code value such as an ICD-10, OPS, medication, or local registry code.
    uppercase
        If True, convert the returned code to uppercase.
    remove_spaces
        If True, remove whitespace within the code.
    remove_dots
        If True, remove dots from the code.

    Returns
    -------
    str or None
        Normalized code string, or None for missing/empty values.
    """

    if pd.isna(value):
        return None
    text = str(value).strip()
    if not text:
        return None
    if remove_spaces:
        text = re.sub(r"\s+", "", text)
    if remove_dots:
        text = text.replace(".", "")
    if uppercase:
        text = text.upper()
    return text or None


def split_code_string(value: Any, *, sep: str = ";", normalize: bool = True) -> list[str]:
    """Split one cell containing one or more clinical codes.

    Parameters
    ----------
    value
        Scalar value containing one or more codes, usually separated by semicolons.
    sep
        Delimiter used between codes.
    normalize
        If True, normalize each code with :func:`normalize_code`.

    Returns
    -------
    list[str]
        Ordered list of non-empty codes.
    """

    if pd.isna(value):
        return []
    codes: list[str] = []
    for part in str(value).split(sep):
        code = normalize_code(part) if normalize else str(part).strip()
        if code:
            codes.append(code)
    return codes


def classify_icd10(code: Any) -> str | None:
    """Classify one ICD-10 code into a broad disease group.

    Parameters
    ----------
    code
        ICD-10 code such as ``"C34"``, ``"I50.1"``, or ``"Z51"``.

    Returns
    -------
    str or None
        Broad disease group name, ``"Other"`` for malformed non-empty codes,
        or None for missing values.
    """

    icd = normalize_code(code, remove_spaces=True, remove_dots=False)
    if icd is None:
        return None
    match = re.match(r"^([A-Z])\.?(\d{2})", icd)
    if match is None:
        return "Other"
    letter = match.group(1)
    number = int(match.group(2))
    if letter in {"A", "B"}:
        return "Infectious"
    if letter == "C":
        return "Cancer"
    if letter == "D":
        if number <= 48:
            return "Benign / In Situ Neoplasm"
        if number <= 89:
            return "Hematologic / Immune"
        return "Other"
    mapping = {
        "E": "Endocrine / Metabolic",
        "F": "Mental Health",
        "G": "Neurological",
        "I": "Cardiovascular",
        "J": "Respiratory",
        "K": "Gastrointestinal",
        "L": "Dermatologic",
        "M": "Musculoskeletal / Autoimmune",
        "N": "Renal / Urologic",
        "Q": "Congenital",
        "R": "Symptoms / Findings",
        "Z": "Healthcare Encounter",
    }
    if letter in mapping:
        return mapping[letter]
    if letter in {"O", "P"}:
        return "Obstetric / Perinatal"
    if letter in {"S", "T"}:
        return "Trauma"
    if letter in {"V", "W", "X", "Y"}:
        return "External Cause"
    return "Other"


def classify_icd10_string(value: Any, *, sep: str = ";") -> set[str]:
    """Classify a delimited ICD-10 code string into disease groups.

    Parameters
    ----------
    value
        Scalar cell containing one or more ICD-10 codes.
    sep
        Delimiter between codes.

    Returns
    -------
    set[str]
        Disease groups present in the code string.
    """

    groups: set[str] = set()
    for code in split_code_string(value, sep=sep):
        group = classify_icd10(code)
        if group is not None:
            groups.add(group)
    return groups


def classify_ops(code: Any) -> str | None:
    """Classify one German OPS code into a broad procedure category.

    Parameters
    ----------
    code
        OPS code such as ``"1-620"``, ``"3-20"``, ``"5-541"``, or ``"8-980"``.

    Returns
    -------
    str or None
        Broad OPS category, ``"Other"`` for malformed non-empty codes, or None
        for missing values.
    """

    ops = normalize_code(code, remove_spaces=True, remove_dots=False)
    if ops is None:
        return None
    match = re.match(r"^([0-9])", ops)
    if match is None:
        return "Other"
    chapter = match.group(1)
    if chapter == "1":
        return "Diagnostic Procedures"
    if chapter == "3":
        return "Imaging"
    if chapter == "5":
        return "Surgery"
    if chapter == "6":
        return "Medication / Therapy"
    if chapter == "8":
        if ops.startswith(("8-98", "898")):
            return "Intensive Care"
        return "Medication / Therapy"
    if chapter == "9":
        return "Rehabilitation"
    if chapter == "2":
        return "Diagnostic Procedures"
    if chapter == "7":
        return "Radiation / Nuclear Medicine"
    return "Other"


def classify_ops_string(value: Any, *, sep: str = ";") -> set[str]:
    """Classify a delimited OPS code string into broad procedure categories.

    Parameters
    ----------
    value
        Scalar cell containing one or more OPS codes.
    sep
        Delimiter between codes.

    Returns
    -------
    set[str]
        OPS categories present in the code string.
    """

    categories: set[str] = set()
    for code in split_code_string(value, sep=sep):
        category = classify_ops(code)
        if category is not None:
            categories.add(category)
    return categories


def add_icd10_disease_groups(
    df: pd.DataFrame,
    icd_col: str,
    *,
    sep: str = ";",
    prefix: str = "icd10_group_",
    summary_col: str = "icd10_groups",
    count_col: str = "n_icd10_groups",
    groups: Sequence[str] | None = None,
) -> pd.DataFrame:
    """Add broad ICD-10 disease-group indicator columns.

    Parameters
    ----------
    df
        DataFrame containing an ICD-10 code column.
    icd_col
        Column with one or more ICD-10 codes per row.
    sep
        Delimiter between multiple codes in one cell.
    prefix
        Prefix for generated binary indicator columns.
    summary_col
        Output column containing human-readable disease groups.
    count_col
        Output column containing the number of disease groups per row.
    groups
        Optional explicit disease-group order. Defaults to Fyron's built-in
        broad ICD-10 groups.

    Returns
    -------
    pandas.DataFrame
        Copy of ``df`` with binary disease-group indicators and summary columns.
    """

    _require_columns(df, [icd_col])
    selected_groups = list(groups or ICD10_DISEASE_GROUPS)
    out = df.copy()
    row_groups = out[icd_col].apply(lambda value: classify_icd10_string(value, sep=sep))
    for group in selected_groups:
        out[f"{prefix}{_slug(group)}"] = row_groups.apply(lambda values, group=group: int(group in values))
    out[summary_col] = row_groups.apply(lambda values: "; ".join(sorted(values)) if values else "Unknown")
    out[count_col] = row_groups.apply(len).astype(int)
    return out


def add_ops_categories(
    df: pd.DataFrame,
    ops_col: str,
    *,
    sep: str = ";",
    prefix: str = "ops_category_",
    summary_col: str = "ops_categories",
    count_col: str = "n_ops_categories",
    categories: Sequence[str] | None = None,
) -> pd.DataFrame:
    """Add broad German OPS procedure-category indicator columns.

    Parameters
    ----------
    df
        DataFrame containing an OPS code column.
    ops_col
        Column with one or more OPS codes per row.
    sep
        Delimiter between multiple codes in one cell.
    prefix
        Prefix for generated binary indicator columns.
    summary_col
        Output column containing human-readable OPS categories.
    count_col
        Output column containing the number of OPS categories per row.
    categories
        Optional explicit category order. Defaults to Fyron's broad OPS groups.

    Returns
    -------
    pandas.DataFrame
        Copy of ``df`` with binary OPS category indicators and summary columns.
    """

    _require_columns(df, [ops_col])
    selected_categories = list(categories or OPS_CATEGORIES)
    out = df.copy()
    row_categories = out[ops_col].apply(lambda value: classify_ops_string(value, sep=sep))
    for category in selected_categories:
        out[f"{prefix}{_slug(category)}"] = row_categories.apply(lambda values, category=category: int(category in values))
    out[summary_col] = row_categories.apply(lambda values: "; ".join(sorted(values)) if values else "Unknown")
    out[count_col] = row_categories.apply(len).astype(int)
    return out


def icd10_group_prevalence(
    df: pd.DataFrame,
    *,
    group_cols: Sequence[str] | None = None,
    prefix: str = "icd10_group_",
) -> pd.DataFrame:
    """Summarize ICD-10 disease-group indicator prevalence.

    Parameters
    ----------
    df
        DataFrame with ICD-10 group indicator columns.
    group_cols
        Optional explicit indicator columns. If omitted, columns with ``prefix``
        are used.
    prefix
        Prefix used to discover indicator columns.

    Returns
    -------
    pandas.DataFrame
        Prevalence table with group, column, patient count, and percent.
    """

    return _indicator_prevalence(df, group_cols=group_cols, prefix=prefix, label_col="group")


def ops_category_prevalence(
    df: pd.DataFrame,
    *,
    category_cols: Sequence[str] | None = None,
    prefix: str = "ops_category_",
) -> pd.DataFrame:
    """Summarize OPS procedure-category indicator prevalence.

    Parameters
    ----------
    df
        DataFrame with OPS category indicator columns.
    category_cols
        Optional explicit indicator columns. If omitted, columns with ``prefix``
        are used.
    prefix
        Prefix used to discover indicator columns.

    Returns
    -------
    pandas.DataFrame
        Prevalence table with category, column, patient count, and percent.
    """

    return _indicator_prevalence(df, group_cols=category_cols, prefix=prefix, label_col="category")


def explode_code_column(
    df: pd.DataFrame,
    code_col: str,
    *,
    sep: str = ";",
    output_col: str = "code",
    keep_empty: bool = False,
) -> pd.DataFrame:
    """Explode a delimited clinical code column into one row per code.

    Parameters
    ----------
    df
        DataFrame containing a delimited code column.
    code_col
        Column with one or more codes per row.
    sep
        Delimiter between codes.
    output_col
        Name of the exploded output code column.
    keep_empty
        If True, keep rows without codes and set ``output_col`` to missing.

    Returns
    -------
    pandas.DataFrame
        Exploded DataFrame with one row per parsed code.
    """

    _require_columns(df, [code_col])
    rows: list[pd.Series] = []
    for _, row in df.iterrows():
        codes = split_code_string(row[code_col], sep=sep)
        if not codes and keep_empty:
            new_row = row.copy()
            new_row[output_col] = pd.NA
            rows.append(new_row)
        for code in codes:
            new_row = row.copy()
            new_row[output_col] = code
            rows.append(new_row)
    if not rows:
        columns = list(df.columns)
        if output_col not in columns:
            columns.append(output_col)
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(rows).reset_index(drop=True)


def add_code_indicators(
    df: pd.DataFrame,
    code_col: str,
    codes: Sequence[Any] | Mapping[str, Sequence[Any]],
    *,
    sep: str = ";",
    prefix: str = "code_",
    normalize: bool = True,
) -> pd.DataFrame:
    """Add binary indicator columns for selected clinical codes.

    Parameters
    ----------
    df
        DataFrame containing a code column.
    code_col
        Column with one or more codes per row.
    codes
        Either a sequence of codes or a mapping from output names to code lists.
    sep
        Delimiter between multiple codes in one cell.
    prefix
        Prefix used for generated indicator columns.
    normalize
        If True, normalize both input and target codes before matching.

    Returns
    -------
    pandas.DataFrame
        Copy of ``df`` with binary indicator columns.
    """

    _require_columns(df, [code_col])
    out = df.copy()
    targets = _indicator_targets(codes, normalize=normalize)
    parsed = out[code_col].apply(lambda value: set(split_code_string(value, sep=sep, normalize=normalize)))
    for name, target_codes in targets.items():
        out[f"{prefix}{_slug(name)}"] = parsed.apply(lambda values, target_codes=target_codes: int(bool(values & target_codes)))
    return out


def date_difference(
    start: Any,
    end: Any,
    *,
    unit: TimeUnit = "days",
    absolute: bool = False,
    errors: str = "coerce",
    naive_tz: str | None = None,
) -> pd.Series:
    """Calculate a date difference in days, weeks, months, or years.

    Parameters
    ----------
    start
        Start date scalar or array-like value.
    end
        End date scalar or array-like value.
    unit
        Output unit: ``"days"``, ``"weeks"``, ``"months"``, or ``"years"``.
    absolute
        If True, return absolute differences.
    naive_tz
        Local timezone for naive timestamps before UTC alignment. DST ambiguities raise.
    errors
        ``"coerce"`` makes malformed dates missing; ``"raise"`` rejects them.
        Aware timestamps use UTC elapsed time; naive/aware mixtures raise.
        Scalars broadcast to vectors; Series indices must agree exactly.

    Returns
    -------
    pandas.Series
        Numeric difference in the requested unit.
    """

    diff = _date_difference(start, end, unit=unit, errors=errors, naive_tz=naive_tz)
    if absolute:
        diff = diff.abs()
    return diff.astype(float)


def add_date_difference(
    df: pd.DataFrame,
    start_col: str,
    end_col: str,
    output_col: str,
    *,
    unit: TimeUnit = "days",
    absolute: bool = False,
    allow_negative: bool = True,
    errors: str = "coerce",
    naive_tz: str | None = None,
) -> pd.DataFrame:
    """Add a date-difference feature from two DataFrame columns.

    Parameters
    ----------
    df
        DataFrame containing start and end date columns.
    start_col
        Start date column.
    end_col
        End date column.
    output_col
        Name of the created numeric difference column.
    unit
        Output unit: ``"days"``, ``"weeks"``, ``"months"``, or ``"years"``.
    absolute
        If True, store absolute differences.
    allow_negative
        If False, raise when a non-missing negative interval is computed.
    naive_tz
        Local timezone for naive timestamps before UTC alignment. DST ambiguities raise.
    errors
        Date parsing policy: ``"coerce"`` (default) or ``"raise"``.

    Returns
    -------
    pandas.DataFrame
        Copy of ``df`` with the created difference column.
    """

    _require_columns(df, [start_col, end_col])
    out = df.copy()
    diff = date_difference(out[start_col], out[end_col], unit=unit, absolute=absolute, errors=errors, naive_tz=naive_tz)
    if not allow_negative and (diff.dropna() < 0).any():
        raise ValueError("Negative date differences computed; check start/end columns.")
    out[output_col] = diff
    return out


def age_at_date(
    df: pd.DataFrame,
    birth_date_col: str,
    reference_date_col: str,
    *,
    output_col: str = "age_years",
    errors: str = "coerce",
) -> pd.DataFrame:
    """Add age in years at a reference date.

    Parameters
    ----------
    df
        DataFrame containing birth and reference dates.
    birth_date_col
        Date-of-birth column.
    reference_date_col
        Date column where age should be calculated, such as diagnosis or index date.
    output_col
        Name of the created age column.
    errors
        Date parsing policy: ``"coerce"`` (default) or ``"raise"``. Age is
        elapsed days divided by 365.25, not completed calendar birthdays.

    Returns
    -------
    pandas.DataFrame
        Copy of ``df`` with age in years.
    """

    return add_date_difference(
        df,
        birth_date_col,
        reference_date_col,
        output_col,
        unit="years",
        allow_negative=False,
        errors=errors,
    )


def add_time_window_flag(
    df: pd.DataFrame,
    date_col: str,
    index_date_col: str,
    output_col: str,
    *,
    before: float | None = None,
    after: float | None = None,
    unit: TimeUnit = "days",
    errors: str = "coerce",
) -> pd.DataFrame:
    """Flag rows where a date falls within a window around an index date.

    Parameters
    ----------
    df
        DataFrame containing event and index date columns.
    date_col
        Date to test against the index date.
    index_date_col
        Index/reference date column.
    output_col
        Name of the created binary flag column.
    before
        Maximum time before the index date allowed in the window.
    after
        Maximum time after the index date allowed in the window.
    unit
        Window unit: ``"days"``, ``"weeks"``, ``"months"``, or ``"years"``.
    errors
        Date parsing policy: ``"coerce"`` (default) or ``"raise"``. Missing dates
        produce zero flags. Bounds must be finite and nonnegative.

    Returns
    -------
    pandas.DataFrame
        Copy of ``df`` with an integer 0/1 window flag column.
    """

    if before is None and after is None:
        raise ValueError("At least one of before or after must be provided.")
    for bound in (before, after):
        if bound is not None and (not math.isfinite(float(bound)) or float(bound) < 0):
            raise ValueError("Time-window bounds must be finite and nonnegative.")
    _require_columns(df, [date_col, index_date_col])
    out = df.copy()
    diff = date_difference(out[index_date_col], out[date_col], unit=unit, errors=errors)
    mask = diff.notna()
    if before is not None:
        mask &= diff >= -float(before)
    if after is not None:
        mask &= diff <= float(after)
    out[output_col] = mask.astype(int)
    return out


def _indicator_prevalence(
    df: pd.DataFrame,
    *,
    group_cols: Sequence[str] | None,
    prefix: str,
    label_col: str,
) -> pd.DataFrame:
    cols = list(group_cols or [col for col in df.columns if col.startswith(prefix)])
    if not cols:
        raise ValueError(f"No indicator columns found with prefix {prefix!r}.")
    _require_columns(df, cols)
    denom = len(df)
    rows = []
    for col in cols:
        n = int(pd.to_numeric(df[col], errors="coerce").fillna(0).astype(bool).sum())
        rows.append(
            {
                label_col: col.removeprefix(prefix),
                "column": col,
                "n_patients": n,
                "percent": round(100 * n / denom, 1) if denom else 0.0,
            }
        )
    return pd.DataFrame(rows).sort_values("n_patients", ascending=False).reset_index(drop=True)


def _indicator_targets(
    codes: Sequence[Any] | Mapping[str, Sequence[Any]],
    *,
    normalize: bool,
) -> dict[str, set[str]]:
    if isinstance(codes, Mapping):
        items = codes.items()
    else:
        items = [(str(code), [code]) for code in codes]
    targets: dict[str, set[str]] = {}
    for name, values in items:
        normalized = {
            normalize_code(value) if normalize else str(value).strip()
            for value in values
            if not pd.isna(value)
        }
        targets[str(name)] = {value for value in normalized if value}
    if not targets:
        raise ValueError("codes must contain at least one target code.")
    return targets


def _time_unit_factor(unit: TimeUnit) -> float:
    return time_unit_factor(unit)


def _slug(value: str) -> str:
    text = value.lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text or "unknown"


def _require_columns(df: pd.DataFrame, columns: Iterable[str]) -> None:
    missing = [col for col in columns if col not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")


__all__ = [
    "ICD10_DISEASE_GROUPS",
    "CHARLSON_CATEGORY_ORDER",
    "CHARLSON_WEIGHTS",
    "ENCOUNTER_TYPE_MAPPING",
    "OPS_CATEGORIES",
    "add_charlson_comorbidity_columns",
    "add_code_indicators",
    "add_date_difference",
    "add_encounter_type_features",
    "add_icd10_disease_groups",
    "add_mdc_partition",
    "add_ops_categories",
    "add_time_window_flag",
    "aggregate_code_rows",
    "aggregate_ops_by_encounter",
    "age_at_date",
    "charlson_comorbidity_index",
    "classify_elective_status",
    "classify_charlson_comorbidities",
    "classify_icd10",
    "classify_icd10_string",
    "classify_mdc_partition",
    "classify_ops",
    "classify_ops_string",
    "date_difference",
    "select_by_date_difference",
    "match_records_by_date",
    "rank_records_by_date",
    "derive_charlson_category",
    "explode_code_column",
    "get_ops_chapter",
    "icd10_group_prevalence",
    "normalize_code",
    "normalize_ops_codes",
    "ops_category_prevalence",
    "split_code_string",
]


def _date_match_options(by, direction, select):
    keys = [by] if isinstance(by, str) else list(by)
    if not keys or len(set(keys)) != len(keys):
        raise ValueError("by must specify unique grouping columns.")
    if direction not in {"before", "after", "either"} or select not in {"nearest", "farthest"}:
        raise ValueError("Use before/after/either and nearest/farthest.")
    return keys


def _match_settings(records, max_gap, tie_break_by, allow_exact_matches):
    if max_gap is not None and (isinstance(max_gap, bool) or not math.isfinite(max_gap) or max_gap < 0):
        raise ValueError("max_gap must be a finite nonnegative duration.")
    if not isinstance(allow_exact_matches, bool):
        raise ValueError("allow_exact_matches must be boolean.")
    order = records.reset_index(drop=True)
    if tie_break_by:
        # dict insertion order sets priority; False means descending.
        rules = tie_break_by if isinstance(tie_break_by, Mapping) else {
            name: True for name in ([tie_break_by] if isinstance(tie_break_by, str) else tie_break_by)}
        _require_columns(order, rules)
        if not all(isinstance(flag, bool) for flag in rules.values()):
            raise ValueError("Tie-break directions must be booleans.")
        order = order.sort_values(list(rules), ascending=list(rules.values()), kind="stable", na_position="last")
    return order.index


def _match_report(data, rows):
    table = pd.DataFrame(rows, columns=["anchor_position", "eligible_count", "winning_ties", "status"])
    summary = table.groupby("status").size().reset_index(name="count")
    return {"data": data, "report": {"rows": table, "summary": summary}}


def select_by_date_difference(
    df: pd.DataFrame, *, by: str | Sequence[str], reference_col: str, date_col: str,
    direction: str = "either", select: str = "nearest", unit: TimeUnit = "days",
    naive_tz: str | None = None, output_col: str = "date_difference",
    max_gap: float | None = None, allow_exact_matches: bool = True,
    tie_break_by: str | Sequence[str] | Mapping[str, bool] | None = None,
    return_report: bool = False,
) -> pd.DataFrame | dict:
    """Select one existing row per group by the absolute elapsed date difference.

    Parameters
    ----------
    df
        Table containing both dates on every row. Missing keys or dates are excluded.
    by
        Grouping columns, e.g. patient and operation ID.
    reference_col
        Anchor timestamp column.
    date_col
        Candidate timestamp on the same row.
    direction
        Either, before or after the anchor (lowercase; boundaries inclusive).
    select
        Nearest or farthest (lowercase). Ties use the first eligible input row.
    unit
        Output duration in days, weeks, months or years.
    naive_tz
        Optional timezone for naive values before UTC alignment.
    output_col
        New signed difference column (candidate minus anchor).

    max_gap
        Inclusive maximum absolute difference in the selected unit.
    allow_exact_matches
        Include zero differences by default.
    tie_break_by
        Candidate columns in priority order, or a mapping to ascending (True) or
        descending (False). Missing priorities sort last; residual ties use input order.
    return_report
        Return data plus report.rows and report.summary, including candidate and tie counts.

    Returns
    -------
    pandas.DataFrame
        Selected original rows in input order with their signed differences.
    """
    keys = _date_match_options(by, direction, select)
    _require_columns(df, [*keys, reference_col, date_col])
    if not df.columns.is_unique or output_col in df:
        raise ValueError("Input and output column labels must be unique.")
    diff = date_difference(df[reference_col], df[date_col], unit=unit, naive_tz=naive_tz, errors="raise")
    has_keys = df[keys].notna().all(axis=1)
    eligible = has_keys & diff.notna()
    if direction == "before":
        eligible &= diff <= 0
    elif direction == "after":
        eligible &= diff >= 0
    priority = _match_settings(df, max_gap, tie_break_by, allow_exact_matches)
    if not allow_exact_matches:
        eligible &= diff.ne(0)
    directional = eligible.copy()
    if max_gap is not None:
        eligible &= diff.abs().le(max_gap)
    distances = diff.reset_index(drop=True).abs()
    candidates = priority[eligible.to_numpy()[priority]]
    ranks = distances.iloc[candidates].sort_values(ascending=select == "nearest", kind="stable")
    groups = df[keys].iloc[ranks.index]
    positions = sorted(ranks.index[~groups.duplicated().to_numpy()])
    out = df.iloc[positions].copy()
    out[output_col] = diff.iloc[positions].to_numpy()
    if not return_report:
        return out
    reports = []
    ordered_groups = df.reset_index(drop=True).groupby(keys, sort=False, dropna=False, observed=True)
    for _, idx in ordered_groups.indices.items():
        valid = distances.iloc[idx[eligible.to_numpy()[idx]]]
        if len(valid):
            best = valid.min() if select == "nearest" else valid.max()
            status, ties = "matched", int(valid.eq(best).sum())
        else:
            ties = 0
            if not has_keys.iloc[idx[0]]:
                status = "missing_key"
            elif distances.iloc[idx].isna().all():
                status = "missing_date"
            else:
                status = "outside_window" if directional.iloc[idx].any() else "no_eligible_direction"
        reports.append((int(idx[0]), len(valid), ties, status))
    return _match_report(out, reports)


def match_records_by_date(
    anchors: pd.DataFrame, records: pd.DataFrame, *, by: str | Sequence[str],
    reference_col: str, date_col: str, direction: str = "either", select: str = "nearest",
    unit: TimeUnit = "days", naive_tz: str | None = None, prefix: str = "matched_",
    max_gap: float | None = None, allow_exact_matches: bool = True,
    tie_break_by: str | Sequence[str] | Mapping[str, bool] | None = None,
    return_report: bool = False,
) -> pd.DataFrame | dict:
    """Attach one dated record per anchor within matching keys, preserving unmatched anchors.

    Parameters
    ----------
    anchors
        Reference rows; original order and index are retained.
    records
        Candidate records. A record may match more than one anchor.
    by
        Shared key column or columns. Missing keys never match.
    reference_col
        Anchor timestamp column.
    date_col
        Record timestamp column.
    direction
        Either, before or after (lowercase); an exact timestamp qualifies for each.
    select
        Nearest or farthest (lowercase) by absolute elapsed time. Ties prefer input order.
    unit
        Signed difference unit: days, weeks, months or years.
    naive_tz
        Optional assumed timezone for naive values. Aware timestamps align to UTC.
    prefix
        Prefix for attached record fields and date_difference.

    max_gap
        Inclusive maximum absolute difference in the selected unit.
    allow_exact_matches
        Include zero differences by default.
    tie_break_by
        Candidate columns in priority order, or a mapping to ascending (True) or
        descending (False). Missing priorities sort last; residual ties use input order.
    return_report
        Return data plus report.rows and report.summary, including candidate and tie counts.

    Returns
    -------
    pandas.DataFrame
        Anchor rows plus prefixed record fields and signed elapsed differences.
    """
    return _match_records(
        anchors, records, by=by, reference_col=reference_col, date_col=date_col,
        direction=direction, select=select, unit=unit, naive_tz=naive_tz, prefix=prefix,
        max_gap=max_gap, allow_exact_matches=allow_exact_matches, tie_break_by=tie_break_by,
        return_report=return_report, ranked=False, n=1)


def rank_records_by_date(
    anchors: pd.DataFrame, records: pd.DataFrame, *, by: str | Sequence[str],
    reference_col: str, date_col: str, direction: str = "either", select: str = "nearest",
    unit: TimeUnit = "days", naive_tz: str | None = None, prefix: str = "matched_",
    n: int | None = 1,
    max_gap: float | None = None, allow_exact_matches: bool = True,
    tie_break_by: str | Sequence[str] | Mapping[str, bool] | None = None,
    return_report: bool = False,
) -> pd.DataFrame | dict:
    """Return eligible records in long format, ranked separately for each anchor.

    Parameters
    ----------
    anchors
        Reference rows; original order and index are retained.
    records
        Candidate records. A record may match more than one anchor.
    by
        Shared key column or columns. Missing keys never match.
    reference_col
        Anchor timestamp column.
    date_col
        Record timestamp column.
    direction
        Either, before or after (lowercase); an exact timestamp qualifies for each.
    select
        Nearest or farthest (lowercase) by absolute elapsed time. Ties prefer input order.
    unit
        Signed difference unit: days, weeks, months or years.
    naive_tz
        Optional assumed timezone for naive values. Aware timestamps align to UTC.
    prefix
        Prefix for attached record fields and date_difference.

    n
        Maximum rows per anchor. None returns every eligible record.
    max_gap
        Inclusive maximum absolute difference in the selected unit.
    allow_exact_matches
        Include zero differences by default.
    tie_break_by
        Candidate columns in priority order, or a mapping to ascending (True) or
        descending (False). Missing priorities sort last; residual ties use input order.
    return_report
        Return data plus report.rows and report.summary, including candidate and tie counts.

    Returns
    -------
    pandas.DataFrame
        One row per retained match with a one-based prefixed rank. Unmatched anchors appear only in the optional report.
    """
    return _match_records(
        anchors, records, by=by, reference_col=reference_col, date_col=date_col,
        direction=direction, select=select, unit=unit, naive_tz=naive_tz, prefix=prefix,
        max_gap=max_gap, allow_exact_matches=allow_exact_matches, tie_break_by=tie_break_by,
        return_report=return_report, ranked=True, n=n)


def _match_records(anchors, records, *, by, reference_col, date_col, direction, select, unit,
                   naive_tz, prefix, max_gap, allow_exact_matches, tie_break_by, return_report, ranked, n):
    if n is not None and (isinstance(n, bool) or not isinstance(n, (int, np.integer)) or n < 1):
        raise ValueError("n must be a positive integer or None.")
    keys = _date_match_options(by, direction, select)
    factor = time_unit_factor(unit)
    _require_columns(anchors, [*keys, reference_col])
    _require_columns(records, [*keys, date_col])
    payload = [column for column in records if column not in keys]
    names = [prefix + column for column in [*payload, "date_difference"]]
    if ranked:
        names.append(prefix + "rank")
    if (not anchors.columns.is_unique or not records.columns.is_unique or
            len(set(names)) != len(names) or set(names).intersection(anchors.columns)):
        raise ValueError("Input and generated column labels must be unique.")
    combined = pd.concat([anchors[reference_col], records[date_col]], ignore_index=True)
    (dates,), _ = parse_dates(combined, errors="raise", naive_tz=naive_tz)
    priority = _match_settings(records, max_gap, tie_break_by, allow_exact_matches)
    score = {pos: i for i, pos in enumerate(priority)}
    lookup = {}
    record_dates = dates.iloc[len(anchors):].tolist()
    for pos, key in enumerate(records[keys].itertuples(index=False, name=None)):
        if all(pd.notna(k) for k in key):
            group = lookup.setdefault(key, [])
            if pd.notna(record_dates[pos]):
                group.append((record_dates[pos].value, pos))
    for group in lookup.values():
        group.sort()
    scale = 86_400_000_000_000 * factor
    positions, differences, anchor_positions, ranks, reports = [], [], [], [], []
    for i, (key, stamp) in enumerate(zip(anchors[keys].itertuples(index=False, name=None), dates)):
        group = lookup.get(key, [])
        count = ties = 0
        if any(pd.isna(k) for k in key):
            status = "missing_key"
        elif pd.isna(stamp):
            status = "missing_date"
        elif not group:
            status = "no_records" if key not in lookup else "missing_candidate_dates"
        else:
            t = stamp.value
            left = bisect_left(group, (t,))
            right = bisect_right(group, (t, len(records)))
            ranges = []
            if direction != "after":
                ranges.append((0, left))
            if allow_exact_matches:
                ranges.append((left, right))
            if direction != "before":
                ranges.append((right, len(group)))
            status = "outside_window" if any(lo < hi for lo, hi in ranges) else "no_eligible_direction"
            low, high = 0, len(group)
            if max_gap is not None:
                # Compare in the output unit, so the inclusive limit also works
                # when max_gap is itself a previously computed fractional duration.
                def elapsed(item):
                    return (item[0] - t) / scale
                low = bisect_left(group, -max_gap, key=elapsed)
                high = bisect_right(group, max_gap, key=elapsed)
            candidates = []
            for lo, hi in ranges:
                lo, hi = max(lo, low), min(hi, high)
                if lo >= hi:
                    continue
                count += hi - lo
                if n is not None and hi - lo > n:
                    # Distances are monotonic on each side of the anchor. Keep
                    # the best n plus all ties at the cutoff for priority sorting.
                    left_distance = abs(group[lo][0] - t)
                    right_distance = abs(group[hi - 1][0] - t)
                    take_left = (left_distance <= right_distance if select == "nearest"
                                 else left_distance >= right_distance)
                    if take_left:
                        cutoff = group[lo + n - 1][0]
                        hi = bisect_right(group, (cutoff, len(records)), lo, hi)
                    else:
                        cutoff = group[hi - n][0]
                        lo = bisect_left(group, (cutoff,), lo, hi)
                candidates.extend(group[lo:hi])
            if candidates:
                sign = 1 if select == "nearest" else -1
                candidates.sort(key=lambda item: (sign * abs(item[0] - t), score[item[1]]))
                distance = abs(candidates[0][0] - t)
                status = "matched"
                if return_report:
                    ties = sum(abs(value - t) == distance for value, _ in candidates)
                for rank, (value, pos) in enumerate(candidates[:n], 1):
                    anchor_positions.append(i)
                    ranks.append(rank)
                    positions.append(pos)
                    differences.append((value - t) / scale)
        if status != "matched" and not ranked:
            anchor_positions.append(i)
            positions.append(-1)
            differences.append(float("nan"))
        if return_report:
            reports.append((i, count, ties, status))
    matched = records[payload].reset_index(drop=True)
    # Nullable integer storage preserves exact large identifiers when inserting missing rows.
    if -1 in positions:
        for col in payload:
            dtype = matched[col].dtype
            if isinstance(dtype, np.dtype) and dtype.kind in "iu":
                matched[col] = matched[col].astype(dtype.name.replace("uint", "UInt").replace("int", "Int"))
    matched = matched.reindex(positions).add_prefix(prefix)
    selected = anchors.iloc[anchor_positions]
    matched.index = selected.index
    out = pd.concat([selected, matched], axis=1)
    out[prefix + "date_difference"] = differences
    if ranked:
        out[prefix + "rank"] = pd.array(ranks, dtype="int64")
    return _match_report(out, reports) if return_report else out
