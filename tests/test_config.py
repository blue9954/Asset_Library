"""tests/test_config.py"""
import json
from pathlib import Path

import pytest

from core.config import AppConfig, load_config, reset_config, save_config


def test_default_config():
    cfg = AppConfig()
    assert cfg.thumbnail_resolution == 512
    assert cfg.tessellation == 4
    assert cfg.exposure == 0.0
    assert cfg.changed_only is True
    assert cfg.sampler_load_wait == 80
    assert cfg.theme == "dark"


def test_save_and_load(tmp_path, monkeypatch):
    monkeypatch.setattr("core.config._CONFIG_DIR",  tmp_path)
    monkeypatch.setattr("core.config._CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr("core.config._cache", None)

    cfg = AppConfig(thumbnail_resolution=1024, theme="light")
    save_config(cfg)

    monkeypatch.setattr("core.config._cache", None)
    loaded = load_config()
    assert loaded.thumbnail_resolution == 1024
    assert loaded.theme == "light"


def test_no_api_key_in_dict():
    cfg = AppConfig()
    d = cfg.to_dict()
    # API 키 관련 필드가 없어야 함
    assert "api_key" not in d
    assert "SD_API_KEY" not in d


def test_corrupted_config_returns_default(tmp_path, monkeypatch):
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text("{ invalid json }", encoding="utf-8")
    monkeypatch.setattr("core.config._CONFIG_DIR",  tmp_path)
    monkeypatch.setattr("core.config._CONFIG_FILE", cfg_file)
    monkeypatch.setattr("core.config._cache", None)

    cfg = load_config()
    assert cfg.thumbnail_resolution == 512   # 기본값


def test_from_dict_ignores_unknown_keys():
    cfg = AppConfig.from_dict({"thumbnail_resolution": 256, "unknown_key": "value"})
    assert cfg.thumbnail_resolution == 256


def test_from_dict_migrates_old_sampler_wait_default():
    cfg = AppConfig.from_dict({"sampler_load_wait": 60})
    assert cfg.sampler_load_wait == 80


def test_bundle_asset_paths_exist():
    from core.config import get_default_hdr, get_sphere_obj
    assert get_sphere_obj().exists(), "bundle sphere.obj 없음"
    assert get_default_hdr().exists(), "bundle default.hdr 없음"
