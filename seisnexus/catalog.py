"""M5: matching to a reference catalogue, event tiers, cross-model consensus, false-association grid.

Ported from XN2006 (``match`` and ``tier`` in stage 02, ``build_consensus``, ``tier_consensus`` and ``grid_counts``
in stage 03). The thresholds that XN2006 read from the global dictionaries ``CFG`` / ``CFG2`` are now explicit
arguments, with ``TierGates.from_config`` and ``consensus_from_config`` reading the ``tiers`` and ``consensus``
sections of a SeisNexus configuration.

An event table is a DataFrame with ``time`` (seconds since 1970, UTC), ``t_utc`` (datetime), ``latitude``,
``longitude``, ``depth``, ``n_picks``, ``n_psta``, ``rms_s``, ``az_gap`` and ``mean_prob`` (the XN2006
``event_features`` output); ``idx`` is optional (the row label is used when absent).
"""
from __future__ import annotations

from dataclasses import dataclass, fields

import numpy as np
import pandas as pd

TIERS = ("A_catalog", "B_consensus", "B_single", "C_weak")


@dataclass(frozen=True)
class TierGates:
    """Quality gates of tier B. Defaults are the XN2006 pilot values (``configs/yogya2006.yaml``)."""
    min_picks: int = 8
    min_psta: int = 3
    max_rms_s: float = 0.6
    max_azgap_deg: float = 250.0
    min_mean_prob: float = 0.3

    @classmethod
    def from_config(cls, cfg: dict) -> "TierGates":
        section = cfg.get("tiers") or {}
        unknown = set(section) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"unknown keys in 'tiers': {sorted(unknown)}")
        return cls(**section)


def consensus_from_config(cfg: dict) -> dict:
    """``{"tol_s", "dh_km", "min_models"}`` from the ``consensus`` section (XN2006 pilot values as fallback)."""
    c = cfg.get("consensus") or {}
    return dict(tol_s=float(c.get("tol_s", 2.5)), dh_km=float(c.get("dh_km", 15.0)),
                min_models=int(c.get("min_models", 3)))


def km_between(lat0, lon0, lat1, lon1) -> float:
    """Flat-earth distance in km (the approximation XN2006 used for clustering)."""
    return float(np.hypot((lon1 - lon0) * 111.32 * np.cos(np.radians((lat0 + lat1) / 2)), (lat1 - lat0) * 110.57))


def _seconds(s: pd.Series) -> np.ndarray:
    return s.values.astype("datetime64[ns]").astype(np.int64) / 1e9


def match_events(ev: pd.DataFrame, cat_w: pd.DataFrame, tol_s: float, offset_s: float = 0.0) -> pd.DataFrame:
    """One-to-one greedy matching by origin time (closest pairs first).

    Returns columns ``ev_i`` and ``cat_i`` (row labels of ``ev`` and ``cat_w``) and ``dt`` (= detection - catalogue,
    seconds). ``offset_s`` is added to the catalogue times (used to scan a possible time-base error).
    """
    if len(ev) == 0 or len(cat_w) == 0:
        return pd.DataFrame(columns=["ev_i", "cat_i", "dt"])
    te, tc = _seconds(ev.t_utc), _seconds(cat_w.t_utc) + offset_s
    pairs = [(abs(te[i] - tc[j]), i, j, te[i] - tc[j]) for i in range(len(te)) for j in np.where(np.abs(tc - te[i]) <= tol_s)[0]]
    used_e, used_c, out = set(), set(), []
    for _, i, j, dt in sorted(pairs):
        if i in used_e or j in used_c:
            continue
        used_e.add(i)
        used_c.add(j)
        out.append((ev.index[i], cat_w.index[j], dt))
    return pd.DataFrame(out, columns=["ev_i", "cat_i", "dt"])


def tier_event(row, matched: bool, gates: TierGates = TierGates()) -> str:
    """``A_catalog`` if matched, else ``B_candidate`` when every gate passes, else ``C_weak``."""
    if matched:
        return "A_catalog"
    ok = (row.n_picks >= gates.min_picks and row.n_psta >= gates.min_psta and row.rms_s <= gates.max_rms_s
          and row.az_gap <= gates.max_azgap_deg and (pd.isna(row.mean_prob) or row.mean_prob >= gates.min_mean_prob))
    return "B_candidate" if ok else "C_weak"


def build_consensus(evs: dict, tol_s: float = 2.5, dh_km: float = 15.0) -> pd.DataFrame:
    """Cluster the events of several model runs (``{model label: event table}``).

    Greedy and time-ordered; a cluster holds events whose origin times differ by at most ``tol_s`` and epicentres by
    at most ``dh_km``, with at most one event per model. The representative event is the one with most picks (lowest
    RMS breaks ties).
    """
    parts = []
    for label, e in evs.items():
        if len(e):
            e = e.copy()
            if "idx" not in e.columns:
                e["idx"] = e.index
            if "mean_prob" not in e.columns:
                e["mean_prob"] = np.nan
            parts.append(e.assign(model=label))
    if not parts:
        return pd.DataFrame()
    pool = pd.concat(parts, ignore_index=True).sort_values("time").reset_index(drop=True)
    t = pool.time.to_numpy(float)
    lat, lon = pool.latitude.to_numpy(float), pool.longitude.to_numpy(float)
    mod = pool.model.to_numpy()
    models = sorted(set(mod))
    used = np.zeros(len(pool), bool)
    clusters = []
    for i in range(len(pool)):
        if used[i]:
            continue
        used[i] = True
        mem = [i]
        lo, hi = np.searchsorted(t, t[i] - tol_s, side="left"), np.searchsorted(t, t[i] + tol_s, side="right")
        for m in models:
            if m == mod[i]:
                continue
            cand = [j for j in range(lo, hi) if (not used[j]) and mod[j] == m and km_between(lat[i], lon[i], lat[j], lon[j]) <= dh_km]
            if cand:
                j = min(cand, key=lambda j: abs(t[j] - t[i]))
                used[j] = True
                mem.append(j)
        clusters.append(mem)
    rows = []
    for k, mem in enumerate(clusters):
        g = pool.loc[mem]
        rep = g.sort_values(["n_picks", "rms_s"], ascending=[False, True]).iloc[0]
        rows.append(dict(cid=k, time=float(g.time.median()), latitude=float(g.latitude.median()),
                         longitude=float(g.longitude.median()), depth=float(g.depth.median()),
                         n_models=int(g.model.nunique()), models=",".join(sorted(g.model)),
                         dt_spread_s=float(g.time.max() - g.time.min()), n_picks=int(rep["n_picks"]),
                         n_psta=int(rep["n_psta"]), rms_s=float(rep["rms_s"]), az_gap=float(rep["az_gap"]),
                         mean_prob=float(rep["mean_prob"]), rep_model=rep["model"], rep_idx=int(rep["idx"])))
    cons = pd.DataFrame(rows)
    cons["t_utc"] = pd.to_datetime(cons.time, unit="s")
    return cons


def tier_consensus(cons: pd.DataFrame, cat_w: pd.DataFrame, match_tol_s: float = 5.0,
                   gates: TierGates = TierGates(), min_models: int = 3) -> pd.DataFrame:
    """Add ``matched``, ``cat_i`` and ``tier`` to a consensus table.

    A_catalog: matches the catalogue. B_consensus: found by at least ``min_models`` models and passes the gates.
    B_single: passes the gates but is not corroborated. C_weak: the rest.
    """
    cons = cons.copy()
    if len(cons) == 0:
        return cons.assign(matched=pd.Series(dtype=bool), cat_i=pd.Series(dtype=float), tier=pd.Series(dtype=object))
    m = match_events(cons, cat_w, match_tol_s)
    cons["matched"] = cons.index.isin(m.ev_i)
    cons["cat_i"] = m.set_index("ev_i").cat_i.reindex(cons.index) if len(m) else np.nan
    gate = np.array([tier_event(x, False, gates) == "B_candidate" for x in cons.itertuples()], dtype=bool)
    multi = (cons.n_models >= min_models).to_numpy()
    cons["tier"] = np.select([cons.matched.to_numpy(), multi & gate, (~multi) & gate],
                             ["A_catalog", "B_consensus", "B_single"], default="C_weak")
    return cons


def tier_counts(cons: pd.DataFrame) -> dict:
    """Number of clusters per tier (all four tiers always present)."""
    vc = cons.tier.value_counts() if "tier" in cons else pd.Series(dtype=int)
    return {t: int(vc.get(t, 0)) for t in TIERS}


def false_association_grid(ev: pd.DataFrame, with_matched: bool, n_picks=(6, 8, 10, 12), n_psta=(3, 4, 5),
                           max_rms=(0.6, 0.4, 0.3)) -> pd.DataFrame:
    """Event counts for every threshold combination (the table used to choose tier-B gates from the shuffle control).

    Run it on the real events (``with_matched=True``, needs a boolean ``matched`` column) and on the events found in
    time-shifted picks; ``false_frac = shuffled mean / real`` is then the chance-association rate per gate.
    """
    rows = []
    for npk in n_picks:
        for nps in n_psta:
            for rm in max_rms:
                if len(ev) == 0:
                    n = nm = 0
                else:
                    g = (ev.n_picks >= npk) & (ev.n_psta >= nps) & (ev.rms_s <= rm)
                    n = int(g.sum())
                    nm = int((g & ev.matched).sum()) if with_matched else 0
                rows.append(dict(min_picks=npk, min_psta=nps, max_rms=rm, n=n, n_matched=nm))
    return pd.DataFrame(rows)
