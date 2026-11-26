"""Body composition across image slices containing a selected organ."""

from collections.abc import Mapping, Sequence
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import SimpleITK as sitk

from .._boa_labels import TISSUE_LABELS, TOTAL_NAMES
from .._client_io import atomic_csv
from .._extraction_report import case_result, collect_results, decision, validate_cases
from .features import _process_cases, _safe_ratio, _valid_height_squared


_TISSUES = (*TISSUE_LABELS, "tat")
_FEATURE_GROUPS = {
    "volumes": tuple(f"{name}_volume_ml" for name in _TISSUES),
    "areas": tuple(f"{name}_mean_area_cm2" for name in _TISSUES),
    "indices": ("smi_cm2_per_m2", "sarcopenia_index_si", "myosteatosis_fat_index_mfi",
                "visceral_fat_index_vfi"),
}


def _feature_columns(features):
    if features is None:
        features = tuple(_FEATURE_GROUPS)
    if isinstance(features, str):
        features = (features,)
    selected = {}
    available = {column for group in _FEATURE_GROUPS.values() for column in group}
    for name in features:
        if name in _FEATURE_GROUPS:
            selected.update(dict.fromkeys(_FEATURE_GROUPS[name]))
        elif name in available:
            selected[name] = None
        else:
            raise ValueError(f"Unknown organ-slice feature or group: {name!r}")
    if not selected:
        raise ValueError("Select at least one feature or group.")
    return tuple(selected)


def _read_mask(path: Path) -> sitk.Image:
    if not path.is_file():
        raise FileNotFoundError(path)
    image = sitk.ReadImage(str(path))
    if image.GetDimension() != 3 or image.GetNumberOfComponentsPerPixel() != 1:
        raise ValueError("Expected a scalar 3D segmentation.")
    if not image.HasMetaDataKey("xyzt_units") or int(image.GetMetaData("xyzt_units")) & 7 != 2:
        raise ValueError("Expected NIfTI masks with millimetre spatial units.")
    spacing = np.asarray(image.GetSpacing())
    if not np.isfinite(spacing).all() or (spacing <= 0).any():
        raise ValueError("Expected finite positive spacing.")
    return image


def _organ_label(organ: str | int) -> int:
    if isinstance(organ, str):
        labels = {name: label for label, name in TOTAL_NAMES.items()}
        if organ not in labels:
            raise ValueError("Unknown BOA total organ name. Supply a known name or label ID.")
        return labels[organ]
    elif isinstance(organ, (int, np.integer)) and not isinstance(organ, bool) and organ > 0:
        return int(organ)
    else:
        raise ValueError("organ must be a BOA organ name or positive integer label.")


class _AbsentOrgan(ValueError):
    """Selected organ has no voxels in the mask."""


def extract_organ_slice_features(
    case_folder: str | Path,
    *,
    organ: str | int = "liver",
    features: str | Sequence[str] | None = None,
    height_m: float | None = None,
    total_filename: str = "total.nii.gz",
    tissues_filename: str = "tissues.nii.gz",
) -> dict[str, Any]:
    """Measure whole-slice BCA tissues wherever the organ occurs on image axis Z.

    Parameters
    ----------
    case_folder:
        BOA output folder containing aligned total and BCA tissue label images.
    features:
        Select volumes, areas, indices, or exact measurement names in any combination.
        Defaults to all measurements. Case and slice identifiers are always included.
    organ:
        BOA total label name or explicit positive integer label for another atlas.
    height_m:
        Optional positive height in metres for the mean skeletal muscle index.
    total_filename:
        Total organ segmentation filename relative to the case folder.
    tissues_filename:
        BCA tissue segmentation filename relative to the case folder.

    Returns
    -------
    dict
        Case identifier, organ label, occupied zero-based Z indices, tissue
        volumes and mean areas, and pooled research indices. Undefined ratios
        are NaN. Missing organs, invalid masks and inconsistent grids raise.
    """
    columns = _feature_columns(features)
    label = _organ_label(organ)
    height_squared = _valid_height_squared(height_m)
    if height_m is not None and height_squared is None:
        raise ValueError("height_m must be positive and finite.")

    folder = Path(case_folder)
    total = _read_mask(folder / total_filename)
    tissues = _read_mask(folder / tissues_filename)
    if total.GetSize() != tissues.GetSize() or any(
        not np.allclose(first, second, rtol=0, atol=1e-5)
        for first, second in (
            (total.GetOrigin(), tissues.GetOrigin()),
            (total.GetSpacing(), tissues.GetSpacing()),
            (total.GetDirection(), tissues.GetDirection()),
        )
    ):
        raise ValueError("Total and tissue masks must share the same physical grid.")
    organs = sitk.GetArrayViewFromImage(total)
    tissue_map = sitk.GetArrayViewFromImage(tissues)
    if organs.dtype.kind not in "iu" or tissue_map.dtype.kind not in "iu":
        raise ValueError("Expected integer segmentation labels.")
    indices = np.flatnonzero(np.any(organs == label, axis=(1, 2)))
    if not indices.size:
        raise _AbsentOrgan("The selected organ label is absent from the total mask.")

    counts = np.zeros(max(TISSUE_LABELS.values()) + 1, dtype=np.int64)
    for index in indices:
        plane = tissue_map[index]
        if plane.min() < 0 or plane.max() >= len(counts):
            raise ValueError("Unexpected BCA tissue label on an organ-selected slice.")
        counts += np.bincount(plane.ravel().astype(np.intp, copy=False), minlength=len(counts))
    if not counts[1:].any():
        raise ValueError("No BCA tissues on the selected slices.")

    x, y, z = tissues.GetSpacing()
    row = dict(download_id=folder.name, organ=organ, organ_label=label,
               slice_indices=indices.tolist(), slice_count=int(indices.size))
    totals = {name: int(counts[value]) for name, value in TISSUE_LABELS.items()}
    totals["tat"] = sum(totals[name] for name in ("sat", "vat", "imat", "pat", "eat"))
    ratios = {
        "sarcopenia_index_si": (totals["muscle"], totals["bone"]),
        "myosteatosis_fat_index_mfi": (100 * totals["imat"], totals["tat"]),
        "visceral_fat_index_vfi": (totals["vat"], totals["sat"]),
        "smi_cm2_per_m2": (totals["muscle"] * x * y / (100 * indices.size), height_squared),
    }
    for column in columns:
        if column.endswith("_volume_ml"):
            row[column] = totals[column.removesuffix("_volume_ml")] * x * y * z / 1000
        elif column.endswith("_mean_area_cm2"):
            row[column] = totals[column.removesuffix("_mean_area_cm2")] * x * y / (100 * indices.size)
        else:
            row[column] = _safe_ratio(*ratios[column], None, np.nan)
    return row


def _measure_case(case, *, heights, return_report, **kwargs):
    try:
        row = extract_organ_slice_features(case, height_m=heights.get(case.name), **kwargs)
    except (ValueError, RuntimeError, OSError) as exc:
        if not return_report:
            raise
        if isinstance(exc, _AbsentOrgan):
            decision("organ_absent")
        elif isinstance(exc, FileNotFoundError):
            decision("missing_inputs")
        else:
            decision("invalid_measurements")
        return None
    decision("success")
    return row


def extract_cohort_organ_slice_features(
    cohort_folder: str | Path,
    *,
    organ: str | int = "liver",
    features: str | Sequence[str] | None = None,
    total_filename: str = "total.nii.gz",
    tissues_filename: str = "tissues.nii.gz",
    heights_m: Mapping[str, float] | None = None,
    num_workers: int = 1,
    show_progress: bool = True,
    return_report: bool = False,
    results_csv: str | Path | None = None,
) -> pd.DataFrame | dict[str, Any]:
    """Measure organ-selected slices in each immediate case subdirectory.

    Parameters
    ----------
    cohort_folder:
        Directory whose immediate subdirectories each represent one case.
    features:
        Select volumes, areas, indices, or exact measurement names in any combination.
        Defaults to all measurements. Case and slice identifiers are always included.
    organ:
        BOA total name or positive integer label shared by the cases.
    total_filename:
        Relative organ mask path within each case.
    tissues_filename:
        Relative BCA tissue mask path within each case.
    heights_m:
        Optional heights in metres keyed by case folder name for normalized SMI.
    num_workers:
        Number of worker processes. One processes cases sequentially.
    show_progress:
        Display progress as cases finish.
    return_report:
        Collect case failures in the report and continue processing other cases.
    results_csv:
        Optional CSV destination. Write one row per case, recording failures
        and continuing through the cohort as in report mode.

    Returns
    -------
    DataFrame or dict
        One measurement row per successful case. By default a case failure
        raises. Report mode returns data plus case status rows and summary counts.
    """
    columns = _feature_columns(features)
    label = _organ_label(organ)
    if not isinstance(num_workers, int) or isinstance(num_workers, bool) or num_workers < 1:
        raise ValueError("num_workers must be a positive integer.")
    for filename in (total_filename, tissues_filename):
        if Path(filename).is_absolute() or ".." in Path(filename).parts:
            raise ValueError("Mask paths must be relative to each case folder.")
    cases = sorted(path for path in Path(cohort_folder).iterdir() if path.is_dir())
    validate_cases(cases)
    heights = dict(heights_m or {})
    if any(_valid_height_squared(value) is None for value in heights.values()):
        raise ValueError("Case heights must be positive and finite.")
    worker = partial(case_result, extractor=_measure_case, family="organ_slices", kwargs={
        "organ": organ, "features": columns, "total_filename": total_filename, "tissues_filename": tissues_filename,
        "heights": heights, "return_report": return_report or results_csv is not None,
    })
    results = _process_cases(cases, worker, num_workers=num_workers, show_progress=show_progress)
    if results_csv is not None:
        csv_columns = ["download_id", "status", "organ", "organ_label", "slice_count", "slice_indices", *columns]
        csv_rows = []
        for measurements, (outcome,) in results:
            record = {"download_id": outcome["download_id"], "status": outcome["status"],
                      "organ": organ, "organ_label": label}
            if measurements is not None:
                record.update(measurements)
            csv_rows.append(record)
        table = pd.DataFrame(csv_rows, columns=csv_columns).sort_values("download_id")
        table["slice_count"] = table["slice_count"].astype("Int64")
        inputs = (case / filename for case in cases for filename in (total_filename, tissues_filename))
        atomic_csv(table, results_csv, forbidden=inputs)
    return collect_results(results, return_report)
