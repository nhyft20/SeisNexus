from pathlib import Path

import pandas as pd
import pytest

from seisnexus.dummy import (DUMMY_STATIONS, dummy_channel_table, dummy_reference_catalog, make_dummy_waveform_tree,
                             write_channel_table)
from seisnexus.inventory import (catalog_checks, choose_windows, load_reference_catalog, read_channel_table,
                                 scan_waveforms, station_coverage)


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    root = tmp_path_factory.mktemp("proj")
    make_dummy_waveform_tree(root)
    write_channel_table(dummy_channel_table(), root / "channels.txt")
    dummy_reference_catalog().to_csv(root / "catalog.csv", index=False)
    return root


def test_scan_waveforms_reads_names_and_flags_problems(project, tmp_path):
    files = scan_waveforms(project / "mseed")
    assert set(files.sta) <= set(DUMMY_STATIONS) and len(files) > 100
    assert files.folder_matches_sta.all() and files.attrs["unparsed"] == []
    row = files.iloc[0]
    assert row.date == pd.Timestamp(f"{row.year}-01-01") + pd.Timedelta(days=int(row.doy) - 1)
    # a stray file and a file in the wrong folder
    make_dummy_waveform_tree(tmp_path, stations=["AAA"], days=1, missing_frac=0)
    (tmp_path / "mseed" / "AAA" / "notes.mseed").write_bytes(b"x")
    (tmp_path / "mseed" / "AAA" / "XN.BBB.2006.155.mseed").write_bytes(b"x")
    f2 = scan_waveforms(tmp_path / "mseed")
    assert len(f2.attrs["unparsed"]) == 1 and (~f2.folder_matches_sta).sum() == 1


def test_scan_waveforms_empty_dir(tmp_path):
    (tmp_path / "mseed").mkdir()
    assert len(scan_waveforms(tmp_path / "mseed")) == 0


def test_station_coverage(project):
    cov = station_coverage(scan_waveforms(project / "mseed"))
    assert set(cov.columns) >= {"sta", "n_days", "first", "last", "GB"} and cov.n_days.max() <= 12


def test_read_channel_table(project):
    ch, sta = read_channel_table(project / "channels.txt")
    assert len(ch) == 3 * len(DUMMY_STATIONS) and len(sta) == len(DUMMY_STATIONS)
    assert set(sta.id) == {"XN." + s for s in DUMMY_STATIONS}
    assert (sta.channels == "HHE,HHN,HHZ").all()
    _, sta2 = read_channel_table(project / "channels.txt", network="ZZ")
    assert sta2.id.str.startswith("ZZ.").all()


def test_channel_table_rejects_inconsistent_coordinates_and_missing_columns(tmp_path):
    df = dummy_channel_table(["AAA"])
    df.loc[1, "Latitude"] += 0.5
    write_channel_table(df, tmp_path / "bad.txt")
    with pytest.raises(ValueError, match="coordinates differ"):
        read_channel_table(tmp_path / "bad.txt")
    write_channel_table(dummy_channel_table(["AAA"]).drop(columns=["Elevation"]), tmp_path / "bad2.txt")
    with pytest.raises(ValueError, match="lacks columns"):
        read_channel_table(tmp_path / "bad2.txt")


def test_reference_catalog_time_base_and_checks(project):
    cat = load_reference_catalog(project / "catalog.csv")
    assert cat.t_utc.is_monotonic_increasing and (cat.t_utc == cat.otime).all()
    chk = catalog_checks(cat)
    assert chk["n_events"] == len(cat) and chk["depth_consistent"] is True
    shifted = load_reference_catalog(project / "catalog.csv", utc_offset_h=7)
    assert ((shifted.otime - shifted.t_utc) == pd.Timedelta(hours=7)).all()
    broken = pd.read_csv(project / "catalog.csv").drop(columns=["ssss"])
    broken.to_csv(project / "broken.csv", index=False)
    with pytest.raises(ValueError, match="lacks columns"):
        load_reference_catalog(project / "broken.csv")


def test_choose_windows_properties(project):
    files = scan_waveforms(project / "mseed")
    cat = load_reference_catalog(project / "catalog.csv")
    w = choose_windows(files, cat, window_hours=3.0, min_stations=10)
    (a, b), (c, d) = w["test"], w["control"]
    assert b - a == pd.Timedelta(hours=3) and d - c == pd.Timedelta(hours=3)
    assert a.normalize() == w["day"] and c.normalize() == w["day"]
    assert abs(c - a) >= pd.Timedelta(hours=3, minutes=30)           # control is separated from test
    assert w["n_catalog"]["test"] >= w["n_catalog"]["control"]       # test is the densest block, control the quietest
    n_in = ((cat.t_utc >= a) & (cat.t_utc < b)).sum()
    assert n_in == w["n_catalog"]["test"]
    assert w["day"] in w["eligible_days"]


def test_choose_windows_explicit_day_and_errors(project):
    files = scan_waveforms(project / "mseed")
    cat = load_reference_catalog(project / "catalog.csv")
    w = choose_windows(files, cat, test_day="2006-06-04")
    assert w["day"] == pd.Timestamp("2006-06-04")
    with pytest.raises(ValueError, match="no day has"):
        choose_windows(files, cat, min_stations=99)
    with pytest.raises(ValueError, match="does not fit"):
        choose_windows(files, cat, test_day="2006-06-04", window_hours=24)
