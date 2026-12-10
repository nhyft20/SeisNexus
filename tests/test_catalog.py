from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from seisnexus.catalog import (TierGates, build_consensus, consensus_from_config, false_association_grid,
                               match_events, tier_consensus, tier_counts, tier_event)
from seisnexus.config import load_config
from seisnexus.dummy import to_epoch

CFG_DIR = Path(__file__).resolve().parents[1] / "configs"
T0 = pd.Timestamp("2006-06-10")


def frame(offsets, lat=-7.90, lon=110.30, **over):
    """Event table with the XN2006 columns; times are seconds after T0."""
    t = [to_epoch(T0) + o for o in offsets]
    d = dict(time=t, latitude=lat, longitude=lon, depth=5.0, n_picks=10, n_psta=4, rms_s=0.2, az_gap=120.0, mean_prob=0.8)
    d.update(over)
    df = pd.DataFrame(d)
    df["t_utc"] = pd.to_datetime(df.time, unit="s")
    return df


def test_match_events_is_one_to_one_and_closest_first():
    ev = frame([0.0, 1.0])
    cat = ev.iloc[[0]].assign(t_utc=T0 + pd.Timedelta(seconds=0.4))
    m = match_events(ev, cat, tol_s=5.0)
    assert len(m) == 1 and m.ev_i[0] == 0 and m.dt[0] == pytest.approx(-0.4)       # 0.4 s beats 0.6 s
    assert len(match_events(ev, cat, tol_s=0.1)) == 0
    assert len(match_events(ev.iloc[0:0], cat, 5.0)) == 0
    shifted = match_events(ev, cat, tol_s=0.1, offset_s=-0.4)                       # catalogue time-base scan
    assert len(shifted) == 1


def test_tier_event_gates():
    row = lambda **kw: frame([0.0], **kw).iloc[0]
    g = TierGates()
    assert tier_event(row(), False, g) == "B_candidate"
    assert tier_event(row(), True, g) == "A_catalog"
    assert tier_event(row(n_picks=7), False, g) == "C_weak"
    assert tier_event(row(n_psta=2), False, g) == "C_weak"
    assert tier_event(row(rms_s=0.7), False, g) == "C_weak"
    assert tier_event(row(az_gap=260.0), False, g) == "C_weak"
    assert tier_event(row(mean_prob=0.2), False, g) == "C_weak"
    assert tier_event(row(mean_prob=np.nan), False, g) == "B_candidate"            # missing probability does not fail


def test_gates_and_consensus_settings_follow_the_shipped_configuration():
    cfg = load_config(CFG_DIR / "yogya2006.yaml")
    assert TierGates.from_config(cfg) == TierGates(min_picks=8, min_psta=3, max_rms_s=0.6, max_azgap_deg=250, min_mean_prob=0.3)
    assert consensus_from_config(cfg) == dict(tol_s=2.5, dh_km=15.0, min_models=3)
    bad = {"tiers": {"min_picks": 8, "typo": 1}}
    with pytest.raises(ValueError, match="unknown keys"):
        TierGates.from_config(bad)


def test_build_consensus_clusters_across_models():
    evs = {"A": frame([100.0, 200.0, 500.0]), "B": frame([100.5, 200.8]), "C": frame([99.5], lat=-7.90)}
    cons = build_consensus(evs, tol_s=2.5, dh_km=15.0)
    assert list(cons.n_models) == [3, 2, 1]
    assert cons.models.tolist() == ["A,B,C", "A,B", "A"]
    assert cons.time[0] == pytest.approx(to_epoch(T0) + 100.0)                       # median of 100, 100.5, 99.5
    far = {"A": frame([100.0]), "B": frame([100.0], lat=-7.50)}                      # same time, about 44 km apart
    assert list(build_consensus(far, 2.5, 15.0).n_models) == [1, 1]
    assert list(build_consensus(far, 2.5, 100.0).n_models) == [2]
    assert build_consensus({"A": frame([1.0]).iloc[0:0]}).empty


def test_one_event_per_model_per_cluster():
    evs = {"A": frame([100.0]), "B": frame([100.0, 101.0])}
    cons = build_consensus(evs, 2.5, 15.0)
    assert sorted(cons.n_models) == [1, 2]                                           # the second B event stays alone


def test_tier_consensus_assigns_all_four_tiers():
    weak = dict(n_picks=5)
    evs = {"A": pd.concat([frame([100.0, 300.0, 500.0]), frame([700.0], **weak)], ignore_index=True),
           "B": frame([300.4]), "C": frame([299.8])}
    cons = build_consensus(evs)
    cat_w = frame([100.5])                                                           # only the first cluster is catalogued
    out = tier_consensus(cons, cat_w, match_tol_s=5.0, gates=TierGates(), min_models=3)
    by_time = dict(zip(out.time.round(0) - to_epoch(T0), out.tier))
    assert by_time[100.0] == "A_catalog"                    # matched (found by one model only, still A)
    assert by_time[300.0] == "B_consensus"                  # 3 models, passes the gates
    assert by_time[500.0] == "B_single"                     # passes the gates, not corroborated
    assert by_time[700.0] == "C_weak"                       # fails the gates
    assert tier_counts(out) == {"A_catalog": 1, "B_consensus": 1, "B_single": 1, "C_weak": 1}
    lenient = tier_consensus(cons, cat_w, 5.0, TierGates(), min_models=2)
    assert tier_counts(lenient)["B_consensus"] == 1 and lenient.cat_i.notna().sum() == 1


def test_tier_consensus_empty_input():
    out = tier_consensus(pd.DataFrame(), frame([1.0]))
    assert len(out) == 0 and tier_counts(out) == {"A_catalog": 0, "B_consensus": 0, "B_single": 0, "C_weak": 0}


def test_false_association_grid():
    ev = frame([0, 1, 2, 3], n_picks=[6, 8, 10, 12], n_psta=[3, 3, 4, 5], rms_s=[0.5, 0.35, 0.25, 0.1])
    ev["matched"] = [False, True, True, True]
    g = false_association_grid(ev, with_matched=True)
    assert len(g) == 4 * 3 * 3
    pick = lambda **k: g[(g.min_picks == k["p"]) & (g.min_psta == k["s"]) & (g.max_rms == k["r"])].iloc[0]
    assert pick(p=6, s=3, r=0.6).n == 4 and pick(p=6, s=3, r=0.6).n_matched == 3
    assert pick(p=10, s=4, r=0.3).n == 2
    assert false_association_grid(ev.iloc[0:0], True).n.sum() == 0
