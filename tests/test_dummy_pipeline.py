from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from seisnexus.catalog import (TierGates, build_consensus, consensus_from_config, false_association_grid,
                               match_events, tier_consensus, tier_counts)
from seisnexus.config import load_config
from seisnexus.dummy import (DUMMY_STATIONS, dummy_channel_table, dummy_model_events, dummy_picks,
                             dummy_reference_catalog, make_dummy_waveform_tree, write_channel_table)
from seisnexus.inventory import load_reference_catalog, read_channel_table, scan_waveforms, windows_from_config
from seisnexus.picks import apply_station_qc, shuffle_from_config

CFG_DIR = Path(__file__).resolve().parents[1] / "configs"
MODELS = ["PhaseNet-instance", "PhaseNet-stead", "EQTransformer-original", "EQTransformer-instance"]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("dummy_xn2006")
    make_dummy_waveform_tree(root)
    write_channel_table(dummy_channel_table(), root / "channels.txt")
    dummy_reference_catalog().to_csv(root / "catalog.csv", index=False)
    cfg = load_config(CFG_DIR / "yogya2006.yaml")
    files = scan_waveforms(root / "mseed")
    cat = load_reference_catalog(root / "catalog.csv", cfg["reference_catalog"]["utc_offset_h"])
    return cfg, files, cat, root


def test_m1_to_m5_chain_on_dummy_data(world):
    cfg, files, cat, root = world
    win = windows_from_config(cfg, files, cat)
    (a, b) = win["test"]
    assert win["n_catalog"]["test"] >= 6

    evs = dummy_model_events(cat, a, b, MODELS, seed=1)
    gates, cons_cfg = TierGates.from_config(cfg), consensus_from_config(cfg)
    cons = build_consensus(evs, cons_cfg["tol_s"], cons_cfg["dh_km"])
    cw = cat[(cat.t_utc >= a) & (cat.t_utc < b)]
    tiered = tier_consensus(cons, cw, cfg["validation"]["match_tol_s"], gates, cons_cfg["min_models"])
    counts = tier_counts(tiered)

    assert sum(counts.values()) == len(tiered)
    assert counts["A_catalog"] >= 0.9 * len(cw)               # four models, 85 % detection each: nearly every catalogue event is found
    assert tiered.n_models.max() == len(MODELS)
    # catalogue events are found by more models than unmatched noise
    assert tiered[tiered.matched].n_models.median() > tiered[~tiered.matched].n_models.median()
    # noise events were generated independently per model, so they stay mostly uncorroborated
    assert counts["B_consensus"] <= 0.2 * max(len(tiered) - counts["A_catalog"], 1)
    matched = match_events(tiered, cw, cfg["validation"]["match_tol_s"])
    assert abs(matched.dt).max() <= cfg["validation"]["match_tol_s"]


def test_station_rules_and_shuffle_on_dummy_picks(world):
    cfg, files, cat, root = world
    stations = ["XN." + s for s in DUMMY_STATIONS] + ["XN.YOG"]
    pk = dummy_picks(stations, "2006-06-03", "2006-06-20", n_per_station=80, seed=2)
    out = apply_station_qc(pk, cfg)
    assert "XN.YOG" not in set(out.station)                                   # excluded by the configuration
    assert len(out) < len(pk)
    bog = out[out.station == "XN.BOG"]
    assert (bog.time >= pd.Timestamp("2006-06-07", tz="UTC").timestamp()).all()
    ngl_s = out[(out.station == "XN.NGL") & (out.phase == "S")]
    assert (ngl_s.time < pd.Timestamp("2006-06-13T06:00:00", tz="UTC").timestamp()).all()

    a, b = "2006-06-10T00:00:00", "2006-06-10T03:00:00"
    sh = [shuffle_from_config(out, cfg, a, b, run=k) for k in range(cfg["shuffle"]["n"])]
    assert all(len(s) == len(out) for s in sh) and not sh[0].time.equals(sh[1].time)


def test_false_association_grid_on_dummy_events(world):
    cfg, files, cat, root = world
    win = windows_from_config(cfg, files, cat)
    a, b = win["test"]
    ev = dummy_model_events(cat, a, b, ["PhaseNet-instance"], seed=3)["PhaseNet-instance"]
    ev["matched"] = ev.index.isin(match_events(ev, cat, 5.0).ev_i)
    g = false_association_grid(ev, with_matched=True)
    strict = g[(g.min_picks == 12) & (g.min_psta == 5) & (g.max_rms == 0.3)].iloc[0]
    loose = g[(g.min_picks == 6) & (g.min_psta == 3) & (g.max_rms == 0.6)].iloc[0]
    assert strict.n <= loose.n and strict.n_matched <= loose.n_matched and loose.n == len(ev[(ev.n_picks >= 6) & (ev.n_psta >= 3) & (ev.rms_s <= 0.6)])


def test_dummy_data_is_reproducible():
    a = dummy_reference_catalog(seed=7)
    b = dummy_reference_catalog(seed=7)
    pd.testing.assert_frame_equal(a, b)
    assert not a.equals(dummy_reference_catalog(seed=8))
