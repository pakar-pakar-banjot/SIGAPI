"""Configuration from environment (03-etl-spec §11)."""

from pathlib import Path

import pytest
from sigapi_pipeline.config import ConfigError, load_config


def test_defaults_without_environment():
    config = load_config({})
    assert config.data_dir == Path("data")
    assert config.quota_soft_limit == 4000
    assert config.map_key is None


def test_values_from_environment(secret):
    config = load_config(
        {
            "FIRMS_MAP_KEY": f" {secret}\n",
            "DATA_DIR": "/srv/sigapi",
            "FIRMS_QUOTA_SOFT_LIMIT": "2500",
        }
    )
    assert config.data_dir == Path("/srv/sigapi")
    assert config.quota_soft_limit == 2500
    assert config.map_key.reveal() == secret


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_map_key_means_not_set(blank):
    assert load_config({"FIRMS_MAP_KEY": blank}).map_key is None


@pytest.mark.parametrize("bad", ["abc", "0", "-5", "4000.5"])
def test_invalid_quota_limit_is_a_config_error(bad):
    with pytest.raises(ConfigError) as error:
        load_config({"FIRMS_QUOTA_SOFT_LIMIT": bad})
    assert error.value.error_code == "CONFIG_ERROR"
    assert "FIRMS_QUOTA_SOFT_LIMIT" in str(error.value)


def test_config_error_never_quotes_the_map_key(secret):
    broken = secret[:16] + " " + secret[16:]
    with pytest.raises(ConfigError) as error:
        load_config({"FIRMS_MAP_KEY": broken})
    assert secret[:16] not in str(error.value)
    assert "FIRMS_MAP_KEY" in str(error.value)


def test_config_repr_hides_the_map_key(secret):
    config = load_config({"FIRMS_MAP_KEY": secret})
    for text in (repr(config), str(config), f"{config}", f"{config.map_key}", repr(config.map_key)):
        assert secret not in text
    assert "<MAP_KEY>" in repr(config)
