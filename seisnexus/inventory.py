"""M1: data inventory, station metadata, reference catalogue and test/control windows.

Ported from XN2006 stage 01 (``01_inventory_catalog.py``, cells 8, 9, 13 and 15) with these differences:
no ObsPy or pyproj (so it runs anywhere pandas runs), problems raise ``ValueError`` instead of ``assert``, and
nothing prints: the functions return tables and dictionaries. The StationXML cross-check (cell 10) and the
download-manifest comparison (cell 11) need ObsPy / a manifest and are not ported yet.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

_MSEED_NAME = re.compile(r"(\w+)\.(\w+)\.(\d{4})\.(\d{3})\.mseed$")
FILE_COLUMNS = ["net", "sta", "year", "doy", "size_mb", "folder", "path"]
CHANNEL_COLUMNS = ["Network", "Station", "Location", "Channel", "Latitude", "Longitude", "Elevation",
                   "StartTime", "EndTime"]
CATALOG_COLUMNS = ["lat", "lon", "depth", "y", "m", "d", "hh", "mm", "ssss"]


def scan_waveforms(mseed_dir) -> pd.DataFrame:
    """One row per ``<dir>/<STA>/<NET>.<STA>.<YEAR>.<DOY>.mseed`` file; the files on disk are the source of truth.

    Adds ``date`` (UTC day) and ``folder_matches_sta``. File names that do not parse are listed in
    ``result.attrs["unparsed"]``.
    """
    rows, unparsed = [], []
    for p in sorted(Path(mseed_dir).glob("*/*.mseed")):
        m = _MSEED_NAME.match(p.name)
        if not m:
            unparsed.append(str(p))
            continue
        net, sta, yr, doy = m.groups()
        rows.append(dict(net=net, sta=sta, year=int(yr), doy=int(doy), size_mb=p.stat().st_size / 1e6,
                         folder=p.parent.name, path=str(p)))
    files = pd.DataFrame(rows, columns=FILE_COLUMNS)
    files["date"] = pd.to_datetime(files.year.astype(str) + "-01-01") + pd.to_timedelta(files.doy - 1, unit="D")
    files["folder_matches_sta"] = files.folder == files.sta
    files.attrs["unparsed"] = unparsed
    return files


def station_coverage(files: pd.DataFrame) -> pd.DataFrame:
    """Days, first and last date and size per station."""
    return (files.groupby("sta")
            .agg(n_days=("doy", "nunique"), first=("date", "min"), last=("date", "max"),
                 GB=("size_mb", lambda s: s.sum() / 1e3))
            .reset_index())


def read_channel_table(path, network=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read a FDSN-text style channel table (``#Network|Station|Location|Channel|Latitude|...``).

    Returns ``(channels, stations)``. ``stations`` has one row per station (id ``NET.STA``, latitude, longitude,
    elevation in metres, first start, last end, channel list). Raises ``ValueError`` if required columns are
    missing or if the channels of one station disagree on coordinates.
    """
    ch = pd.read_csv(path, sep="|", skipinitialspace=True)
    ch.columns = [c.strip().lstrip("\\").lstrip("#") for c in ch.columns]
    missing = [c for c in CHANNEL_COLUMNS if c not in ch.columns]
    if missing:
        raise ValueError(f"channel table lacks columns: {missing}")
    ch["Location"] = ch["Location"].fillna("").astype(str)
    for c in ("StartTime", "EndTime"):
        ch[c] = pd.to_datetime(ch[c])
    g = ch.groupby("Station")
    bad = g[["Latitude", "Longitude", "Elevation"]].nunique().gt(1).any(axis=1)
    if bad.any():
        raise ValueError(f"coordinates differ between channels of station(s): {sorted(bad[bad].index)}")
    sta = g.agg(Network=("Network", "first"), latitude=("Latitude", "first"), longitude=("Longitude", "first"),
                elevation=("Elevation", "first"), start=("StartTime", "min"), end=("EndTime", "max"),
                channels=("Channel", lambda s: ",".join(sorted(s)))).reset_index()
    sta["id"] = (network or sta.Network) + "." + sta.Station
    return ch, sta[["id", "Station", "latitude", "longitude", "elevation", "start", "end", "channels"]]


def load_reference_catalog(path, utc_offset_h: float = 0.0) -> pd.DataFrame:
    """hypoDD-style catalogue (``lat, lon, depth, y, m, d, hh, mm, ssss`` ...), sorted by UTC time.

    ``otime`` is the time as written in the file; ``t_utc = otime - utc_offset_h`` (``reference_catalog.utc_offset_h``
    in the configuration is the number of hours SUBTRACTED from the catalogue time to get UTC).
    """
    cat = pd.read_csv(path, skipinitialspace=True)
    cat.columns = [c.strip() for c in cat.columns]
    missing = [c for c in CATALOG_COLUMNS if c not in cat.columns]
    if missing:
        raise ValueError(f"reference catalogue lacks columns: {missing}")
    cat["otime"] = (pd.to_datetime(dict(year=cat.y, month=cat.m, day=cat.d, hour=cat.hh, minute=cat.mm))
                    + pd.to_timedelta(cat.ssss, unit="s"))
    cat["t_utc"] = cat.otime - pd.Timedelta(hours=float(utc_offset_h))
    return cat.sort_values("t_utc").reset_index(drop=True)


def catalog_checks(cat: pd.DataFrame) -> dict:
    """Sanity numbers for a loaded catalogue (what XN2006 printed in cell 13)."""
    out = dict(n_events=int(len(cat)), first=cat.otime.min(), last=cat.otime.max(),
               duplicate_times=int(cat.otime.duplicated().sum()), depth_consistent=None)
    if "depthmin" in cat.columns:
        out["depth_consistent"] = bool(np.allclose(cat.depth * -1000, cat.depthmin, atol=1))
    return out


def choose_windows(files: pd.DataFrame, cat: pd.DataFrame, test_day=None, window_hours: float = 3.0,
                   min_stations: int = 10, min_catalog_events: int = 6, step_minutes: int = 15) -> dict:
    """Pick the test day, the densest ``window_hours`` block on it (test) and the quietest separated block (control).

    Test day (when ``test_day`` is None): among days with at least ``min_stations`` stations on disk and
    ``min_catalog_events`` catalogue events, the day whose event count is closest to the 75th percentile.
    Control window: fewest catalogue events, at least ``window_hours + 30 min`` away from the test window. It is an
    upper bound for the false-detection rate, because uncatalogued real events can sit there.

    Returns ``{"day", "test", "control", "n_catalog": {...}, "day_table", "eligible_days"}`` where ``test`` and
    ``control`` are ``(start, end)`` timestamps (UTC, naive).
    """
    n_sta = files.groupby("date").sta.nunique().rename("n_sta")
    n_cat = cat.groupby(cat.t_utc.dt.normalize()).size().rename("n_cat")
    day_tbl = pd.concat([n_sta, n_cat], axis=1).fillna(0)
    elig = day_tbl[(day_tbl.n_sta >= min_stations) & (day_tbl.n_cat >= min_catalog_events)]
    if test_day:
        day = pd.Timestamp(test_day).normalize()
    else:
        if elig.empty:
            raise ValueError(f"no day has >= {min_stations} stations and >= {min_catalog_events} catalogue events")
        target = elig.n_cat.quantile(0.75)
        day = (elig.n_cat - target).abs().idxmin()
    H = pd.Timedelta(hours=window_hours)
    margin = pd.Timedelta(minutes=5)
    starts = pd.date_range(day + margin, day + pd.Timedelta(days=1) - H - margin, freq=f"{step_minutes}min")
    if len(starts) == 0:
        raise ValueError(f"window_hours={window_hours} does not fit in one day")
    counts = np.array([((cat.t_utc >= s) & (cat.t_utc < s + H)).sum() for s in starts])
    i_test = int(counts.argmax())
    gap = (H + pd.Timedelta(minutes=30)).total_seconds()
    ok = np.array([abs((s - starts[i_test]).total_seconds()) >= gap for s in starts])
    if not ok.any():
        raise ValueError("no control window is far enough from the test window; reduce window_hours")
    i_ctrl = int(np.where(ok)[0][counts[ok].argmin()])
    return dict(day=day, test=(starts[i_test], starts[i_test] + H), control=(starts[i_ctrl], starts[i_ctrl] + H),
                n_catalog=dict(test=int(counts[i_test]), control=int(counts[i_ctrl])),
                day_table=day_tbl, eligible_days=elig.index.tolist())


def windows_from_config(cfg: dict, files: pd.DataFrame, cat: pd.DataFrame) -> dict:
    """``choose_windows`` driven by the ``time`` section of a validated configuration."""
    t = cfg["time"]
    return choose_windows(files, cat, test_day=t.get("test_day"), window_hours=float(t["window_hours"]),
                          min_stations=int(t["min_stations_for_test_day"]))
