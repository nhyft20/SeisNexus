from pathlib import Path

import pytest

from seisnexus.config import config_hash, load_config, validate, velocity_layers

CFG_DIR = Path(__file__).resolve().parents[1] / "configs"


@pytest.mark.parametrize("name", ["template.yaml", "yogya2006.yaml"])
def test_shipped_configs_are_valid(name):
    cfg = load_config(CFG_DIR / name)
    assert validate(cfg) == []
    assert config_hash(cfg) == config_hash(load_config(CFG_DIR / name))


def test_yogya_velocity_layers_drop_above_surface():
    layers = velocity_layers(load_config(CFG_DIR / "yogya2006.yaml"))
    assert len(layers) == 13 and layers[0][0] == 0.0


def test_hash_changes_with_parameters():
    a = load_config(CFG_DIR / "yogya2006.yaml")
    b = load_config(CFG_DIR / "yogya2006.yaml", overrides={"picking": {"p_threshold": 0.2}})
    assert config_hash(a) != config_hash(b)


def test_invalid_config_is_rejected():
    with pytest.raises(ValueError):
        load_config(CFG_DIR / "template.yaml", overrides={"velocity_model": {"vp": [5.0], "vs": [6.0], "depth": [0]}})


def test_yogya_values_match_released_scripts():
    cfg = load_config(CFG_DIR / "yogya2006.yaml")
    assert (cfg["time"]["start"], cfg["time"]["end"]) == ("2006-05-31", "2006-08-30")
    assert cfg["consensus"] == {"tol_s": 2.5, "dh_km": 15.0, "min_models": 3}
    assert cfg["full_run"]["consensus_min_models"] == 2 and len(cfg["full_run"]["models"]) == 2
    assert len(cfg["station_qc"]["time_corrections"]["XN.NGL"]) == 3


def test_bad_correction_rule_and_model_subset_are_rejected():
    bad = {"station_qc": {"time_corrections": {"XX.A": [["a", "b", "shift", 1.0]]}}}
    with pytest.raises(ValueError):
        load_config(CFG_DIR / "template.yaml", overrides=bad)
    with pytest.raises(ValueError):
        load_config(CFG_DIR / "template.yaml", overrides={"full_run": {"models": [["PhaseNet", "other"]]}})
