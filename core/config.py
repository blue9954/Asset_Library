"""
core/config.py — 설정 로드/저장 (JSON + .env 통합)

설정 파일: ~/.sd_library/config.json
API 키:    .env  (절대 config.json에 저장하지 않음)
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

# ──────────────────────────────────────────────────
# 기본 경로
# ──────────────────────────────────────────────────
_CONFIG_DIR  = Path.home() / ".sd_library"
_CONFIG_FILE = _CONFIG_DIR / "config.json"
_ENV_FILE    = Path(__file__).parent.parent / ".env"   # 프로젝트 루트 .env

# .env 로드 (없어도 에러 없음)
load_dotenv(dotenv_path=_ENV_FILE, override=False)

SbsarOutputMode = Literal["same_as_sbs", "custom"]
ThemeMode       = Literal["dark", "light"]
Resolution      = Literal[256, 512, 1024]


# ──────────────────────────────────────────────────
# 설정 데이터클래스
# ──────────────────────────────────────────────────
@dataclass
class AppConfig:
    # ── 경로 ───────────────────────────────────────
    sd_install_path: str      = ""        # SD 설치 폴더 (sbsrender.exe 포함)
    sampler_install_path: str = ""        # Substance 3D Sampler 설치 폴더 (sbsrender.exe 포함)
    last_workspace: str       = ""        # 마지막으로 연 작업 폴더
    sbsar_output_mode: SbsarOutputMode = "same_as_sbs"
    sbsar_custom_output: str = ""         # sbsar_output_mode == "custom" 일 때

    # ── 렌더링 ──────────────────────────────────────
    thumbnail_resolution: Resolution = 512
    tessellation: int   = 4           # 1~8
    exposure: float     = 0.0         # -3.0 ~ +3.0
    hdr_path: str       = ""          # 빈 문자열 = 기본 번들 HDR
    sphere_obj_path: str = ""         # 빈 문자열 = 기본 번들 sphere.obj
    blender_path: str   = ""          # 빈 문자열 = 자동 탐색 (blender_finder)

    # ── 배치 처리 ───────────────────────────────────
    worker_count: int   = 0           # 0 = CPU 수의 50% 자동
    changed_only: bool  = True        # True = 변경된 파일만 처리
    validate_images: bool = True      # True = 흑/백 이미지 자동 제거
    render_timeout: int  = 120        # sbsrender 1회 최대 대기 시간(초)

    # ── 3D Sampler ─────────────────────────────────
    sampler_load_wait: int = 80       # Sampler 재질 렌더링 대기 시간(초)

    # ── Blender ────────────────────────────────────
    blend_load_wait: int = 20         # Blender Frame All + OpenGL 렌더 대기 시간(초)

    # ── Substance Painter ──────────────────────────
    sp_install_path:    str = ""      # SP 설치 폴더 (sp_finder 자동 탐색 기준)
    sp_export_preset:   str = "PBR Metallic Roughness"
    sp_last_workspace:  str = ""      # SP 마지막 작업 폴더
    psd_last_workspace: str = ""      # PSD 마지막 작업 폴더
    jpg_last_workspace: str = ""      # JPG 마지막 작업 폴더
    fbx_last_workspace: str = ""      # FBX 마지막 작업 폴더
    houdini_path:       str = ""      # 빈 문자열 = 자동 탐색 (houdini_finder)
    hip_load_wait:      int = 60      # Houdini 씬 로드 최대 대기 시간(초)
    hip_last_workspace: str = ""      # HIP 마지막 작업 폴더

    # ── UI ─────────────────────────────────────────
    theme: ThemeMode    = "dark"
    card_size: int      = 196         # 썸네일 카드 픽셀 크기 (128/196/256)

    # ── 내부 (직렬화 제외) ──────────────────────────
    # API 키는 절대 여기에 저장하지 않음 → .env 사용

    # ────────────────────────────────────────────────
    _EXCLUDE_FROM_JSON: frozenset[str] = field(
        default_factory=lambda: frozenset({"_EXCLUDE_FROM_JSON"}),
        init=False, repr=False, compare=False,
    )

    def to_dict(self) -> dict:
        d = asdict(self)
        for key in self._EXCLUDE_FROM_JSON:
            d.pop(key, None)
        return d

    @classmethod
    def from_dict(cls, data: dict) -> "AppConfig":
        valid = {f.name for f in cls.__dataclass_fields__.values()
                 if f.name not in cls.__dataclass_fields__["_EXCLUDE_FROM_JSON"].default_factory()}
        filtered = {k: v for k, v in data.items() if k in valid}
        if filtered.get("sampler_load_wait") == 60:
            filtered["sampler_load_wait"] = 80
        return cls(**filtered)


# ──────────────────────────────────────────────────
# 로드 / 저장
# ──────────────────────────────────────────────────
_cache: AppConfig | None = None


def load_config() -> AppConfig:
    """설정 파일에서 AppConfig 를 로드합니다. 파일이 없으면 기본값을 반환합니다."""
    global _cache
    if _cache is not None:
        return _cache

    if _CONFIG_FILE.exists():
        try:
            data = json.loads(_CONFIG_FILE.read_text(encoding="utf-8"))
            _cache = AppConfig.from_dict(data)
            return _cache
        except (json.JSONDecodeError, TypeError):
            pass  # 손상된 파일 → 기본값

    _cache = AppConfig()
    return _cache


def save_config(cfg: AppConfig) -> None:
    """AppConfig 를 파일에 저장합니다."""
    global _cache
    _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    _CONFIG_FILE.write_text(
        json.dumps(cfg.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    _cache = cfg


def reset_config() -> AppConfig:
    """설정을 기본값으로 초기화하고 파일을 삭제합니다."""
    global _cache
    if _CONFIG_FILE.exists():
        _CONFIG_FILE.unlink()
    _cache = AppConfig()
    return _cache


# ──────────────────────────────────────────────────
# 보안: API 키 접근 (항상 환경 변수에서 읽음)
# ──────────────────────────────────────────────────
def get_api_key(name: str) -> str | None:
    """
    환경 변수에서 API 키를 읽습니다.
    절대 config.json 에 저장하거나 로그에 출력하지 마세요.
    """
    return os.environ.get(name)


# ──────────────────────────────────────────────────
# 번들 에셋 경로
# ──────────────────────────────────────────────────
_ASSETS_DIR = Path(__file__).parent.parent / "assets"


def get_sphere_obj(cfg: AppConfig | None = None) -> Path:
    """sphere.obj 경로 반환 (설정 우선, 없으면 번들 기본값)"""
    if cfg and cfg.sphere_obj_path:
        p = Path(cfg.sphere_obj_path)
        if p.exists():
            return p
    return _ASSETS_DIR / "sphere.obj"


def get_default_hdr(cfg: AppConfig | None = None) -> Path:
    """default.hdr 경로 반환 (설정 우선, 없으면 번들 기본값)"""
    if cfg and cfg.hdr_path:
        p = Path(cfg.hdr_path)
        if p.exists():
            return p
    return _ASSETS_DIR / "default.hdr"
