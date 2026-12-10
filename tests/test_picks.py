from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from seisnexus.config import load_config
from seisnexus.dummy import to_epoch
from seisnexus.picks import (apply_station_qc, apply_time_corrections, az_gap, drop_stations, filter_min_prob,
                             shuffle_from_config, shuffle_station_times)

CFG_DIR = Path(__file__).resolve().parents[1] / "configs"


def _picks(rows):
    return pd.DataFrame([dict(station=s, phase=p, time=to_epoch(t), prob=pr) for s, p, t, pr in rows])


def test_az_gap():
    assert az_gap([10]) == 360.0
    assert az_gap([0, 90, 180, 270]) == pytest.approx(90.0)
    assert az_gap([350, 10]) == pytest.approx(340.0)          # wraps around north
    assert az_gap([0, 10, 20]) == pytest.approx(340.0)


def test_drop_stations_and_min_prob():
    pk = _picks([("XN.A", "P", "2006-06-10", 0.9), ("XN.B", "P", "2006-06-10", 0.2), ("XN.B", "S", "2006-06-10", 0.8)])
    assert list(drop_stations(pk, ["XN.A"]).station) == ["XN.B", "XN.B"]
    assert len(drop_stations(pk, [])) == 3
    kept = filter_min_prob(pk, {"XN.B": 0.5})
    assert list(kept.prob) == [0.9, 0.8]                      # stations without a floor are untouched


def test_yogya_station_rules_from_the_shipped_configuration():
    cfg = load_config(CFG_DIR / "yogya2006.yaml")
    pk = _picks([
        ("XN.YOG", "P", "2006-06-10T00:00:00", .9),           # excluded station
        ("XN.NGL", "P", "2006-06-13T12:00:00", .9),           # dropped (13 Jun 06:00 to 14 Jun 06:00)
        ("XN.NGL", "S", "2006-06-13T12:00:00", .9),           # dropped
        ("XN.NGL", "P", "2006-06-20T00:00:00", .9),           # P shifted by 1.0 s
        ("XN.NGL", "S", "2006-06-20T00:00:00", .9),           # S dropped after 14 Jun
        ("XN.NGL", "P", "2006-06-05T00:00:00", .9),           # before any rule: unchanged
        ("XN.BOG", "P", "2006-06-03T00:00:00", .9),           # dropped (until 7 Jun)
        ("XN.BOG", "P", "2006-06-08T00:00:00", .9),           # unchanged
        ("XN.KEM", "S", "2006-06-10T00:00:00", .9)])          # unchanged
    out = apply_station_qc(pk, cfg)
    assert len(out) == 4
    got = {(r.station, r.phase, r.time) for r in out.itertuples()}
    assert (("XN.NGL", "P", to_epoch("2006-06-20T00:00:00") - 1.0)) in got
    assert (("XN.NGL", "P", to_epoch("2006-06-05T00:00:00"))) in got
    assert (("XN.BOG", "P", to_epoch("2006-06-08T00:00:00"))) in got
    assert (("XN.KEM", "S", to_epoch("2006-06-10T00:00:00"))) in got


def test_time_corrections_use_original_times_and_validate_rules():
    rule = {"XN.A": [["2006-06-10T00:00:00", "2006-06-11T00:00:00", "shift", 2.0, None],
                     ["2006-06-09T23:59:00", "2006-06-10T00:00:01", "shift", 3.0, None]]}
    pk = _picks([("XN.A", "P", "2006-06-10T00:00:00", 1.0)])
    out = apply_time_corrections(pk, rule)
    assert out.time[0] == pytest.approx(to_epoch("2006-06-10T00:00:00") - 5.0)     # both rules applied, once each
    with pytest.raises(ValueError, match="bad correction rule"):
        apply_time_corrections(pk, {"XN.A": [["2006-06-10", "2006-06-11", "warp", 1.0, None]]})
    with pytest.raises(ValueError, match="no 'phase' column"):
        apply_time_corrections(pk.drop(columns="phase"), {"XN.A": [["2006-06-10", "2006-06-11", "drop", 0, "P"]]})


def test_empty_pick_table_is_handled():
    cfg = load_config(CFG_DIR / "yogya2006.yaml")
    empty = pd.DataFrame({"station": pd.Series(dtype=str), "phase": pd.Series(dtype=str),
                          "time": pd.Series(dtype=float), "prob": pd.Series(dtype=float)})
    assert len(apply_station_qc(empty, cfg)) == 0


def test_shuffle_preserves_density_and_ps_pairs_but_breaks_coherence():
    rng = np.random.default_rng(5)
    t0, t1 = "2006-06-10T00:00:00", "2006-06-10T03:00:00"
    base = to_epoch(t0)
    rows = []
    for sta in ("XN.A", "XN.B", "XN.C"):                     # the same 20 events seen at every station
        for k in range(20):
            tp = base + 300 + k * 400
            rows += [dict(station=sta, phase="P", time=tp, prob=.9), dict(station=sta, phase="S", time=tp + 7.0, prob=.9)]
    pk = pd.DataFrame(rows)
    sh = shuffle_station_times(pk, t0, t1, rng, pad_s=60.0, min_shift_s=60.0)
    assert len(sh) == len(pk) and sh.time.between(base - 60, to_epoch(t1) + 60).all()
    for sta, g in sh.groupby("station"):                     # every P still has its S 7 s later (circularly)
        P = g[g.phase == "P"].time.to_numpy(); S = g[g.phase == "S"].time.to_numpy()
        T = 3 * 3600 + 120
        assert all(np.isclose((S - p) % T, 7.0).any() for p in P)
    first_p = sh[sh.phase == "P"].groupby("station").time.min()
    assert first_p.nunique() == 3                            # each station moved by its own offset


def test_shuffle_is_reproducible_and_rejects_short_windows():
    cfg = load_config(CFG_DIR / "yogya2006.yaml")
    pk = _picks([("XN.A", "P", "2006-06-10T00:30:00", 1.0), ("XN.B", "S", "2006-06-10T01:00:00", 1.0)])
    a = shuffle_from_config(pk, cfg, "2006-06-10", "2006-06-10T03:00:00", run=1)
    b = shuffle_from_config(pk, cfg, "2006-06-10", "2006-06-10T03:00:00", run=1)
    c = shuffle_from_config(pk, cfg, "2006-06-10", "2006-06-10T03:00:00", run=2)
    pd.testing.assert_frame_equal(a, b)
    assert not a.time.equals(c.time)
    with pytest.raises(ValueError, match="too short"):
        shuffle_station_times(pk, "2006-06-10T00:00:00", "2006-06-10T00:00:30", np.random.default_rng(0), pad_s=0.0)
