"""Synthetic stand-in data for tests and demos.

Nothing here is copied from XN2006 or from any third party. The *layout* mimics the XN2006 inputs (pipe-separated
channel table, hypoDD-style reference catalogue, ``STA/NET.STA.YEAR.DOY.mseed`` file tree, per-model event tables),
but every number is random with a fixed seed and has no scientific meaning. Station codes follow XN2006 so the
shipped ``configs/yogya2006.yaml`` rules (for example XN.NGL, XN.BOG) can be exercised; the coordinates are invented.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

DUMMY_STATIONS = ["BOG", "BUM", "KARA", "KEM", "KRI", "NGL", "PAL", "PEL", "RAT", "TRI", "WAN", "WON"]
CENTRE = (-7.95, 110.35)                       # invented centre (lat, lon)
_EPOCH = pd.Timestamp("1970-01-01")


def to_epoch(t) -> float:
    """Naive timestamp (taken as UTC) to seconds since 1970-01-01."""
    return float((pd.Timestamp(t) - _EPOCH).total_seconds())


def dummy_channel_table(stations=DUMMY_STATIONS, network="XN", seed=0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for sta in stations:
        lat = CENTRE[0] + rng.uniform(-0.25, 0.25)
        lon = CENTRE[1] + rng.uniform(-0.30, 0.30)
        elev = float(rng.integers(20, 400))
        for ch, az, dip in (("HHE", 90.0, 0.0), ("HHN", 0.0, 0.0), ("HHZ", 0.0, -90.0)):
            rows.append({"Network": network, "Station": sta, "Location": "", "Channel": ch,
                         "Latitude": round(lat, 5), "Longitude": round(lon, 5), "Elevation": elev, "Depth": 0.0,
                         "Azimuth": az, "Dip": dip, "SensorDescription": "dummy sensor", "Scale": 1.0,
                         "ScaleFreq": 5.0, "ScaleUnits": "M/S", "SampleRate": 100.0,
                         "StartTime": "2006-05-30T00:00:00", "EndTime": "2006-08-31T00:00:00"})
    return pd.DataFrame(rows)


def write_channel_table(df: pd.DataFrame, path) -> Path:
    cols = list(df.columns)
    lines = ["#" + "|".join(cols)] + ["|".join(str(r[c]) for c in cols) for _, r in df.iterrows()]
    path = Path(path)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def dummy_reference_catalog(n=400, start="2006-06-03", days=20, seed=0) -> pd.DataFrame:
    """hypoDD-style table (columns no,lat,lon,depth,eh,ez,rms,y,m,d,hh,mm,ssss,depthmin) with Omori-like timing."""
    rng = np.random.default_rng(seed)
    d = (rng.pareto(0.9, 4 * n) + 0.01) * 2.0
    d = np.sort(d[d < days][:n])
    t = pd.Timestamp(start) + pd.to_timedelta(d, unit="D")
    t = t.round("10ms")
    m = len(t)
    depth = np.round(np.clip(rng.gamma(6, 1.1, m), 0.5, 20), 3)
    sec = t.second + t.microsecond / 1e6
    return pd.DataFrame({
        "no": np.arange(1, m + 1),
        "lat": np.round(CENTRE[0] + rng.normal(0, 0.05, m), 6),
        "lon": np.round(CENTRE[1] + rng.normal(0, 0.06, m), 6),
        "depth": depth, "eh": np.round(rng.uniform(0.5, 3.0, m), 1), "ez": np.round(rng.uniform(0.5, 3.0, m), 1),
        "rms": np.round(rng.uniform(0.3, 2.5, m), 1),
        "y": t.year, "m": t.month, "d": t.day, "hh": t.hour, "mm": t.minute, "ssss": np.round(sec, 2),
        "depthmin": -depth * 1000.0})


def make_dummy_waveform_tree(root, stations=DUMMY_STATIONS, start="2006-06-03", days=12, network="XN",
                             missing_frac=0.05, seed=0) -> Path:
    """Create ``root/mseed/STA/XN.STA.YEAR.DOY.mseed`` placeholders (a few random bytes, NOT valid miniSEED)."""
    rng = np.random.default_rng(seed)
    root = Path(root)
    t0 = pd.Timestamp(start)
    for sta in stations:
        for k in range(days):
            if rng.random() < missing_frac:
                continue
            day = t0 + pd.Timedelta(days=k)
            p = root / "mseed" / sta / f"{network}.{sta}.{day.year}.{day.dayofyear:03d}.mseed"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(bytes(int(x) for x in rng.integers(0, 256, int(rng.integers(8, 64)))))
    return root


def _event(rng, t, lat, lon, depth, real):
    if real:
        n_picks = int(np.clip(rng.normal(16, 4), 6, 40)); n_psta = int(np.clip(rng.normal(6, 1.5), 3, 12))
        rms = float(np.clip(abs(rng.normal(0.2, 0.1)), 0.03, 0.55)); gap = float(rng.uniform(80, 220))
        prob = float(rng.uniform(0.4, 0.9))
    else:
        n_picks = int(rng.integers(6, 10)); n_psta = int(rng.integers(2, 5))
        rms = float(rng.uniform(0.3, 0.9)); gap = float(rng.uniform(150, 330)); prob = float(rng.uniform(0.15, 0.5))
    return dict(time=to_epoch(t), latitude=float(lat), longitude=float(lon), depth=float(max(depth, 0.1)),
                n_picks=n_picks, n_psta=n_psta, rms_s=rms, az_gap=gap, mean_prob=prob)


def dummy_model_events(cat: pd.DataFrame, t_start, t_end, models, seed=0, p_detect=0.85, n_noise=25) -> dict:
    """One event table per model for the window: detected catalogue events (with jitter) plus unrelated noise events.

    Columns follow the XN2006 event_features output: idx, time (epoch s), latitude, longitude, depth, n_picks, n_psta,
    rms_s, az_gap, mean_prob, t_utc. ``cat`` needs t_utc, lat, lon, depth.
    """
    rng = np.random.default_rng(seed)
    t_start, t_end = pd.Timestamp(t_start), pd.Timestamp(t_end)
    c = cat[(cat.t_utc >= t_start) & (cat.t_utc < t_end)]
    span = (t_end - t_start).total_seconds()
    out = {}
    for m in models:
        rows = []
        for r in c.itertuples():
            if rng.random() > p_detect:
                continue
            rows.append(_event(rng, r.t_utc + pd.Timedelta(seconds=float(rng.normal(0, 0.3))),
                               r.lat + rng.normal(0, 1.5 / 111.0), r.lon + rng.normal(0, 1.5 / 111.0),
                               r.depth + rng.normal(0, 1.5), True))
        for _ in range(n_noise):
            rows.append(_event(rng, t_start + pd.Timedelta(seconds=float(rng.uniform(0, span))),
                               CENTRE[0] + rng.uniform(-0.15, 0.15), CENTRE[1] + rng.uniform(-0.15, 0.15),
                               rng.uniform(0, 30), False))
        df = pd.DataFrame(rows).sort_values("time").reset_index(drop=True)
        df.insert(0, "idx", np.arange(len(df)))
        df["t_utc"] = pd.to_datetime(df.time, unit="s")
        out[m] = df
    return out


def dummy_picks(stations, t_start, t_end, n_per_station=60, seed=0) -> pd.DataFrame:
    """Random P/S picks with columns station ('XN.AAA'), phase, time (epoch s), prob."""
    rng = np.random.default_rng(seed)
    a, b = to_epoch(t_start), to_epoch(t_end)
    rows = []
    for sta in stations:
        for k in range(n_per_station):
            rows.append(dict(station=sta, phase="P" if k % 2 == 0 else "S", time=float(rng.uniform(a, b)),
                             prob=float(rng.uniform(0.1, 0.95))))
    return pd.DataFrame(rows).sort_values("time").reset_index(drop=True)
