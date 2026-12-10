"""End-to-end demo of the implemented SeisNexus modules on SYNTHETIC data (nothing from XN2006 or third parties).

    pip install -e .[test]
    python examples/yogya2006_dummy/run_demo.py [work_dir]

Steps: build a dummy project (placeholder waveform tree, channel table, reference catalogue) -> M1 inventory and
test/control windows -> simulated per-model event tables -> M5 consensus and tiers -> station QC rules and the
time-shifted control on dummy picks. No picking, association or relocation is run: the event tables are simulated.
"""
import sys
import tempfile
from pathlib import Path

import pandas as pd

from seisnexus.catalog import TierGates, build_consensus, consensus_from_config, tier_consensus, tier_counts
from seisnexus.config import config_hash, load_config
from seisnexus.dummy import (DUMMY_STATIONS, dummy_channel_table, dummy_model_events, dummy_picks,
                             dummy_reference_catalog, make_dummy_waveform_tree, write_channel_table)
from seisnexus.inventory import (catalog_checks, load_reference_catalog, read_channel_table, scan_waveforms,
                                 station_coverage, windows_from_config)
from seisnexus.picks import apply_station_qc, shuffle_from_config

CONFIG = Path(__file__).resolve().parents[2] / "configs" / "yogya2006.yaml"
MODELS = ["PhaseNet-instance", "PhaseNet-stead", "EQTransformer-original", "EQTransformer-instance"]


def main(work: Path) -> None:
    cfg = load_config(CONFIG)
    print("configuration:", cfg["project"]["name"], "| hash", config_hash(cfg))

    make_dummy_waveform_tree(work)
    write_channel_table(dummy_channel_table(), work / "channels.txt")
    dummy_reference_catalog().to_csv(work / "catalog.csv", index=False)

    files = scan_waveforms(work / "mseed")
    _, stations = read_channel_table(work / "channels.txt")
    cat = load_reference_catalog(work / "catalog.csv", cfg["reference_catalog"]["utc_offset_h"])
    print("\nM1 inventory: %d files, %d stations with metadata, %d catalogue events" % (len(files), len(stations), len(cat)))
    print(station_coverage(files).drop(columns="GB").head(3).to_string(index=False))
    print("catalogue checks:", {k: str(v) for k, v in catalog_checks(cat).items()})

    win = windows_from_config(cfg, files, cat)
    (a, b), (c, d) = win["test"], win["control"]
    print("\ntest day %s | test %s -> %s (%d catalogue events) | control %s -> %s (%d)"
          % (win["day"].date(), a.time(), b.time(), win["n_catalog"]["test"], c.time(), d.time(), win["n_catalog"]["control"]))

    evs = dummy_model_events(cat, a, b, MODELS, seed=1)
    cc = consensus_from_config(cfg)
    cons = build_consensus(evs, cc["tol_s"], cc["dh_km"])
    cw = cat[(cat.t_utc >= a) & (cat.t_utc < b)]
    tiered = tier_consensus(cons, cw, cfg["validation"]["match_tol_s"], TierGates.from_config(cfg), cc["min_models"])
    print("\nM5 consensus of %d simulated model runs: %d clusters" % (len(MODELS), len(tiered)))
    print("tiers:", tier_counts(tiered))
    print(pd.crosstab(tiered.matched.map({True: "catalogue-matched", False: "unmatched"}), tiered.n_models).to_string())

    stations_xn = ["XN." + s for s in DUMMY_STATIONS] + ["XN.YOG"]
    picks = dummy_picks(stations_xn, "2006-06-03", "2006-06-20", n_per_station=80, seed=2)
    kept = apply_station_qc(picks, cfg)
    print("\nstation QC from the configuration: %d of %d dummy picks kept (XN.YOG excluded, XN.NGL/XN.BOG rules applied)"
          % (len(kept), len(picks)))
    sh = shuffle_from_config(kept, cfg, a, b, run=0)
    print("time-shifted control: %d picks, same count, station offsets differ" % len(sh))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
        main(out)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            main(Path(tmp))
