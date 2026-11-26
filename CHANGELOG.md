# Changelog

## 0.3.20b8

November 26, 2026 · CC BY-NC 4.0 · Python 3.11+

- Use `study_folder_name_col` with `download_full_study=False` to name the output folder for each selected series. The selected series can be saved as DICOM or converted to NIfTI with a reference DICOM.
- Keep `append_study_hash=True` for repeated accession numbers. The suffix uses both the study and series UIDs. Set it to `False` for exact labels that uniquely identify each series.
- The results CSV records the destination. Exact labels that collide in the input are rejected before retrieval.

## Upgrade note

Beta 7 and earlier ignored `study_folder_name_col` in selected-series mode. If you previously supplied it, Beta 8 writes to the newly named destination on your next run. Omit the option to keep using your existing hash-only series folders.
