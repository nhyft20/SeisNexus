"""Pick-table helpers: station quality rules as data, azimuthal gap, time-shifted (shuffle) control.

Ported from XN2006: ``clock_fix`` (stage 06, phase-aware version), ``filter_station_picks`` (stage 03),
``az_gap`` (stage 02) and ``shuffle_station_times`` (stage 03). The rules now come from the ``station_qc`` and
``shuffle`` sections of the configuration instead of dictionaries typed into the code.

A pick table is a pandas DataFrame with ``station`` (``NET.STA``), ``time`` (seconds since 1970, UTC), and, where a
rule needs them, ``phase`` ("P" or "S") and ``prob``.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

ACTIONS = ("drop", "shift")


def to_epoch(x) -> float:
    """Seconds since 1970-01-01 UTC from a number, a datetime or an ISO string (naive values are taken as UTC)."""
    if isinstance(x, (int, float, np.integer, np.floating)):
        return float(x)
    ts = pd.Timestamp(x)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return float(ts.timestamp())


def az_gap(az) -> float:
    """Largest azimuthal gap in degrees (360 when fewer than two azimuths)."""
    a = np.sort(np.asarray(az, dtype=float) % 360)
    return 360.0 if len(a) < 2 else float(np.max(np.diff(np.r_[a, a[0] + 360])))


def drop_stations(df: pd.DataFrame, exclude, column: str = "station") -> pd.DataFrame:
    """Remove rows of the excluded stations (``station_qc.exclude_stations``)."""
    if not exclude:
        return df.reset_index(drop=True)
    return df[~df[column].isin(list(exclude))].reset_index(drop=True)


def filter_min_prob(picks: pd.DataFrame, min_prob: dict | None) -> pd.DataFrame:
    """Drop picks below a per-station probability floor (``station_qc.min_prob``; stations not listed: no floor)."""
    if not min_prob:
        return picks.reset_index(drop=True)
    floor = picks.station.map(min_prob).fillna(0.0)
    return picks[picks.prob >= floor].reset_index(drop=True)


def apply_time_corrections(picks: pd.DataFrame, corrections: dict | None) -> pd.DataFrame:
    """Apply ``station_qc.time_corrections``: ``{station: [[start, end, drop|shift, seconds, phase|null], ...]}``.

    ``drop`` removes the picks of that station (and phase, if given) inside [start, end); ``shift`` subtracts
    ``seconds`` from their observed time. As in XN2006, all windows are tested against the ORIGINAL times, so one
    rule's shift never moves a pick into or out of another rule's window.
    """
    if not corrections:
        return picks.reset_index(drop=True)
    out = picks.copy()
    keep = np.ones(len(out), dtype=bool)
    tt = out.time.to_numpy(float)
    ph = out.phase.to_numpy() if "phase" in out.columns else None
    new_time = out.time.to_numpy(float).copy()
    for sta, rules in corrections.items():
        m_sta = (out.station == sta).to_numpy()
        for rule in rules:
            if len(rule) != 5 or rule[2] not in ACTIONS:
                raise ValueError(f"bad correction rule for {sta}: {rule!r}")
            a, b, act, sec, phase = rule
            m = m_sta & (tt >= to_epoch(a)) & (tt < to_epoch(b))
            if phase:
                if ph is None:
                    raise ValueError(f"rule for {sta} names phase {phase!r} but the pick table has no 'phase' column")
                m &= ph == phase
            if act == "drop":
                keep &= ~m
            else:
                new_time[m] = new_time[m] - float(sec)
    out["time"] = new_time
    return out[keep].reset_index(drop=True)


def apply_station_qc(picks: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Exclusions, probability floors and time corrections of ``cfg["station_qc"]``, in that order."""
    qc = cfg.get("station_qc") or {}
    pk = drop_stations(picks, qc.get("exclude_stations"))
    if qc.get("min_prob"):
        pk = filter_min_prob(pk, qc["min_prob"])
    return apply_time_corrections(pk, qc.get("time_corrections"))


def shuffle_station_times(picks: pd.DataFrame, t_start, t_end, rng, pad_s: float = 60.0,
                          min_shift_s: float = 60.0) -> pd.DataFrame:
    """Circularly shift every station's picks (P and S together) by its own random offset inside the padded window.

    Pick density and the P-S pairs of each station are preserved; coherence between stations is destroyed, so any
    event found afterwards is a chance association. ``min_shift_s`` is ``shuffle.min_shift_s``; ``rng`` is a
    ``numpy.random.Generator`` (seed it for reproducible controls).
    """
    t0 = to_epoch(t_start) - pad_s
    T = (to_epoch(t_end) - to_epoch(t_start)) + 2 * pad_s
    if T <= 2 * min_shift_s:
        raise ValueError(f"window of {T:.0f} s is too short for min_shift_s={min_shift_s}")
    out = picks.copy()
    shift = {s: float(rng.uniform(min_shift_s, T - min_shift_s)) for s in out.station.unique()}
    out["time"] = [t0 + ((t - t0 + shift[s]) % T) for t, s in zip(out.time, out.station)]
    return out.sort_values("time").reset_index(drop=True)


def shuffle_from_config(picks: pd.DataFrame, cfg: dict, t_start, t_end, run: int) -> pd.DataFrame:
    """Shuffle number ``run`` (0 ... ``shuffle.n - 1``) with the seed rule of XN2006: ``default_rng(1000 + run)``."""
    sh = cfg.get("shuffle") or {}
    return shuffle_station_times(picks, t_start, t_end, np.random.default_rng(1000 + run),
                                 min_shift_s=float(sh.get("min_shift_s", 60.0)))
