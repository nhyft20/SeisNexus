# SeisNexus

An integrated software framework for automated continuous seismic waveform processing and quality-controlled earthquake catalog generation.

**Status:** pre-alpha scaffold (v0.0.1). Private repository. No license is set yet, so all rights are reserved until the rights holder and license are decided.

## Idea

SeisNexus generalises the XN2006 Yogyakarta aftershock pipeline (release v1.1.5, kept as the reproducibility release of the article) so that the same workflow runs on continuous data from any region. Region, network, stations, velocity model, time span and quality rules live in one YAML configuration; Yogyakarta 2006 becomes an example and a regression test.

Workflow (modules M0-M10): configuration, data inventory and QC, multi-model picking, association, station-delay calibration, cross-model consensus with a shuffle control, blind review, full run with a freeze id, optional relocation, magnitudes and final catalog, analysis. Flowchart: `docs/flowchart.mmd` (Mermaid).

## Layout

```
seisnexus/      Python package (config loader and validation so far)
configs/        template.yaml (new region), yogya2006.yaml (XN2006 as a config)
docs/           flowchart, audit of Yogyakarta-specific code (AUDIT_XN2006.md)
tests/          config tests
```

## Try the configuration layer

```
pip install -e .[test]
pytest
python -c "from seisnexus.config import load_config, config_hash; print(config_hash(load_config('configs/yogya2006.yaml')))"
```

## Roadmap

1. Finish the audit (parameters in stages 02 and 04, internals of 07 and 08).
2. Move stages 01-06 into modules with explicit inputs and outputs.
3. Reproduce the released XN2006 catalog from `configs/yogya2006.yaml`.
4. Add a second region as proof of generality.
