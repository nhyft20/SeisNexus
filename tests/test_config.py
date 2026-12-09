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
