"""Configuration for SeisNexus: load YAML, merge defaults, validate, hash.

The hash comes from canonical JSON (sorted keys, ASCII), so the same configuration gives
the same id on Windows, Linux and Colab.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
from pathlib import Path

import yaml

WAVEFORM_SOURCES = ("local", "fdsn", "local_then_fdsn")
CORRECTION_ACTIONS = ("drop", "shift")
CORRECTION_PHASES = (None, "P", "S")

DEFAULTS = {
    "project": {"name": "unnamed", "description": ""},
    "network": None,
    "data": {"waveform_source": "local", "waveform_dir": "data/mseed",
             "station_metadata": "data/metadata", "fdsn": {}},
    "time": {"start": None, "end": None, "test_day": None,
             "window_hours": 3.0, "min_stations_for_test_day": 10},
    "reference_catalog": {"path": None, "utc_offset_h": 0.0},
    "velocity_model": {"path": None},
    "picking": {"models": []},
    "association": {},
    "validation": {},
    "tiers": {},
    "consensus": {},
    "calibration": {},
    "shuffle": {},
    "review": {},
    "full_run": {},
    "relocation": {"method": None, "windows": {}},
    "station_qc": {"exclude_stations": [], "min_prob": {}, "time_corrections": {}},
    "runtime": {"device": "auto", "seed": 0},
}


def deep_merge(base: dict, over: dict | None) -> dict:
    out = copy.deepcopy(base)
    for key, val in (over or {}).items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], val)
        else:
            out[key] = copy.deepcopy(val)
    return out


def validate(cfg: dict) -> list[str]:
    """Return a list of problems (empty list = valid)."""
    errs: list[str] = []
    if not cfg.get("network"):
        errs.append("network is required")
    if cfg["data"].get("waveform_source") not in WAVEFORM_SOURCES:
        errs.append(f"data.waveform_source must be one of {WAVEFORM_SOURCES}")
    t = cfg["time"]
    for k in ("start", "end"):
        if not t.get(k):
            errs.append(f"time.{k} is required")
    if t.get("start") and t.get("end") and str(t["start"]) > str(t["end"]):
        errs.append("time.start is after time.end")
    models = cfg["picking"].get("models") or []
    if not models or any(len(m) != 2 for m in models):
        errs.append("picking.models must be a non-empty list of [architecture, weights]")
    vm = cfg["velocity_model"]
    if not vm.get("path"):
        d, p, s = (list(vm.get(k) or []) for k in ("depth", "vp", "vs"))
        if not d or not (len(d) == len(p) == len(s)):
            errs.append("velocity_model needs a path, or depth/vp/vs lists of equal length")
        else:
            if any(b <= a for a, b in zip(d, d[1:])):
                errs.append("velocity_model.depth must increase")
            if any(x <= 0 for x in p + s) or any(a <= b for a, b in zip(p, s)):
                errs.append("velocity_model needs vp > vs > 0")
    for sta, rules in (cfg["station_qc"].get("time_corrections") or {}).items():
        for r in rules:
            if len(r) != 5 or r[2] not in CORRECTION_ACTIONS or r[4] not in CORRECTION_PHASES:
                errs.append(f"station_qc.time_corrections[{sta}]: each rule is [start, end, drop|shift, seconds, P|S|null]")
    names = {tuple(m) for m in models}
    fr = cfg["full_run"].get("models") or []
    if any(tuple(m) not in names for m in fr):
        errs.append("full_run.models must be a subset of picking.models")
    cmin = cfg["consensus"].get("min_models")
    if cmin is not None and cmin > len(models):
        errs.append("consensus.min_models is larger than the number of picking.models")
    fmin = cfg["full_run"].get("consensus_min_models")
    if fmin is not None and fr and fmin > len(fr):
        errs.append("full_run.consensus_min_models is larger than the number of full_run.models")
    return errs


def load_config(path, overrides: dict | None = None, check: bool = True) -> dict:
    with Path(path).open("r", encoding="utf-8") as f:
        user = yaml.safe_load(f) or {}
    cfg = deep_merge(deep_merge(DEFAULTS, user), overrides)
    if check:
        problems = validate(cfg)
        if problems:
            raise ValueError("Invalid SeisNexus config:\n- " + "\n- ".join(problems))
    return cfg


def config_hash(cfg: dict, length: int = 8) -> str:
    blob = json.dumps(cfg, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return hashlib.sha256(blob.encode("ascii")).hexdigest()[:length]


def velocity_layers(cfg: dict, base_dir=None) -> list[tuple[float, float, float]]:
    """Return (depth_top_km, vp, vs) layers at or below the surface (depth >= 0)."""
    vm = cfg["velocity_model"]
    if vm.get("path"):
        p = Path(vm["path"])
        if base_dir and not p.is_absolute():
            p = Path(base_dir) / p
        with p.open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        d, vp, vs = ([float(r[k]) for r in rows] for k in ("depth", "vp", "vs"))
    else:
        d, vp, vs = vm["depth"], vm["vp"], vm["vs"]
    return [(float(a), float(b), float(c)) for a, b, c in zip(d, vp, vs) if a >= 0]
