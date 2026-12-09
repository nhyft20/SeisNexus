# Audit: what is specific to Yogyakarta in the XN2006 pipeline (v1.1.5)

Scope: a first scan of `scripts/pipeline/00-09`, `run_pipeline.py` and `scripts/download_waveforms_geofon.py` for hard-coded region, network, station, date and path content. Counts come from text search; items marked "not audited" were not read line by line.

| # | Where | Finding | Plan in SeisNexus |
|---|---|---|---|
| 1 | 00 | `CFG` is already a dict, but lives in code. The 1-D velocity table `VEL` is typed in (Ramdhan et al. refined model, initial model Koulakov 2007). Catalog file name and network `XN` are fixed. | `configs/*.yaml` (done for CFG and VEL; see `configs/yogya2006.yaml`) |
| 2 | 01, download script | Data root comes from `XN_BASE` (9 uses in the download script, 5 each in 09 and `run_pipeline.py`). Client is GEOFON; the download script holds many 2006 date ranges. | `data.*` config; generic FDSN client; dates from `time.*` |
| 3 | 03, 05, 06 | Station-specific quality rules in code: exclusion of XN.YOG, XN.PRA, XN.DES (06, lines ~189, 300, 482); clock rules for XN.NGL (drop one day, then shift) and XN.BOG (drop first week) (06, lines ~355-364); example probability floor for XN.PRA (03). | `station_qc.*` config (done, including phase-specific rules: XN.NGL P shifted by 1.0 s and S dropped after 2006-06-14) |
| 4 | 03 header notes | Data problems found by hand: rail-valued samples on one station, 200 Hz files whose channel table says 100 Hz, noisy stations. | Make these automatic QC checks in M1 (rail detection, sampling-rate mismatch, noise level) |
| 5 | 06 (43 mentions of 2006), 07 (20), 08 (21), 09 (113) | Fixed calendar dates: quality-check days (2006-06-04..06), diagnostic print windows (2006-07-16..19 and 08-01..04; only busiest-hour tables, not calibration), six hypoDD windows in 07 (2006-06-03..08-30). The 92-day run list (2006-05-31..08-30) is derived from files, not typed. | `time.*`, `relocation.windows`; run days derived from the data inventory |
| 5b | 03 (`CFG2`) | A second config dict, `CFG2`, lives in stage 03 and holds the calibration, consensus (tol 2.5 s, 15 km, min 3 models), shuffle and review parameters. Stage 06 changes `consensus_min_models` to 2 at run time and records it. Pilot runs use 4 models, the full run uses 2. | Sections `calibration`, `consensus`, `shuffle`, `review`, `full_run` in the config (done) |
| 6 | all stages, `run_pipeline.py` | Stages share one namespace and run in one process; a stage file "must not be run on its own". | Modules with explicit inputs and outputs (M1-M10) |
| 7 | 07 | hypoDD/SVD relocation: 66 mentions of hypoDD, Yogya geometry and settings. External binary. | Optional plug-in module; not in core |
| 8 | 08 | Magnitude calibration tied to the XN2006 reference catalog (not audited in detail). | Local magnitude with user-supplied calibration; reference catalog optional |
| 9 | 09 | Yogya analysis and figures (DEM, fault traces, geology). | Move to `examples/yogya2006/`; not core |
| 10 | repo `data/` | `dem_yogya.tif`, `yogyakarta_geo.*`, fault traces, reference catalog. | Examples only |
| 11 | 06 | Checkpoint keys and freeze id (made OS-independent in v1.1.5). | Keep; config hash in `seisnexus/config.py` uses canonical JSON for the same reason |

## Not audited yet
- Stage 02 (picking, association): only its station and path mentions were checked, not the parameter logic.
- Where the XN.DES exclusion is applied (it appears in the freeze notes only).
- Internals of 07 and 08.
- Whether any station names appear inside picking or association code paths (search found them only in 03, 05, 06 and the download script).

## Regression target
SeisNexus run on `configs/yogya2006.yaml` must reproduce the released XN2006 catalog (freeze id `eeb18452`, 28,299 events, 15,711 released events identical).
