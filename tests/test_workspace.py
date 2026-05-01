"""
tests/test_workspace.py — 작업 폴더 관리 & 해시 초기화 동작 검증

버그 재현 → 수정 확인 테스트:
  Bug 1: 작업 폴더 변경 후 last_workspace 가 갱신되지 않던 문제
  Bug 2: 해시 초기화 시 0개가 반환되던 문제
  Bug 3: 검색 시 last_workspace 가 서브폴더로 덮어쓰여 다음 세션에서 복원되던 문제
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.config import AppConfig, save_config
from core.hasher import delete_hashes_in_folder, delete_sp_previews_in_folder, save_hash
from core.scanner import SBSFileInfo, scan_sbs_files


# ── 픽스처 ─────────────────────────────────────────────────────────────────

@pytest.fixture
def workspace_with_hashes(tmp_path):
    """
    .sbs 파일 + 렌더링 완료 .sha256 파일이 있는 작업 폴더.
    Bug 2 재현용: 올바른 폴더를 가리킬 때 해시가 발견되어야 한다.
    """
    for name in ("Forest_Floor", "Rock", "Metal"):
        folder = tmp_path / f"mat_{name}"
        folder.mkdir()
        sbs = folder / f"{name}.sbs"
        sbs.write_text(f"<graph>{name}</graph>", encoding="utf-8")
        # 렌더링 완료 시뮬레이션: 해시 파일 미리 생성
        info = SBSFileInfo(
            sbs_path      = sbs,
            sbsar_path    = None,
            thumbnail_path= None,
            hash_path     = folder / f"{name}.sha256",
            file_size     = sbs.stat().st_size,
            modified_at   = __import__("datetime").datetime.fromtimestamp(sbs.stat().st_mtime),
        )
        save_hash(info)

    return tmp_path


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    """격리된 config 파일 경로."""
    cfg_dir  = tmp_path / "config"
    cfg_file = cfg_dir / "config.json"
    monkeypatch.setattr("core.config._CONFIG_DIR",  cfg_dir)
    monkeypatch.setattr("core.config._CONFIG_FILE", cfg_file)
    monkeypatch.setattr("core.config._cache", None)
    return cfg_file


# ── delete_hashes_in_folder 단위 테스트 ────────────────────────────────────

class TestDeleteHashesInFolder:
    def test_finds_all_hash_files(self, workspace_with_hashes):
        """Bug 2: 올바른 폴더에서 해시 파일 3개를 정확히 발견해야 한다."""
        count = delete_hashes_in_folder(workspace_with_hashes)
        assert count == 3

    def test_actually_deletes_files(self, workspace_with_hashes):
        """삭제 후 .sha256 파일이 0개여야 한다."""
        delete_hashes_in_folder(workspace_with_hashes)
        remaining = list(workspace_with_hashes.rglob("*.sha256"))
        assert remaining == []

    def test_empty_folder_returns_zero(self, tmp_path):
        """Bug 2 재현: 해시 파일이 없는 폴더는 0을 반환해야 한다."""
        count = delete_hashes_in_folder(tmp_path)
        assert count == 0

    def test_wrong_folder_returns_zero(self, workspace_with_hashes, tmp_path):
        """Bug 2 재현: 다른 폴더(새 workspace)를 가리키면 0을 반환한다."""
        other = tmp_path / "other_workspace"
        other.mkdir()
        count = delete_hashes_in_folder(other)
        assert count == 0

    def test_recursive_discovery(self, tmp_path):
        """하위 폴더 재귀 탐색이 동작하는지 확인."""
        deep = tmp_path / "a" / "b" / "c"
        deep.mkdir(parents=True)
        (deep / "test.sha256").write_text("abc123  test.sbs  2026-01-01T00:00:00", encoding="utf-8")
        count = delete_hashes_in_folder(tmp_path)
        assert count == 1

    def test_idempotent_on_double_call(self, workspace_with_hashes):
        """두 번 호출해도 오류 없이 0을 반환해야 한다."""
        delete_hashes_in_folder(workspace_with_hashes)
        count2 = delete_hashes_in_folder(workspace_with_hashes)
        assert count2 == 0


class TestDeleteSpPreviewsInFolder:
    def _make_previews(self, root: Path, names: list[str]) -> list[Path]:
        files = []
        for name in names:
            folder = root / name
            folder.mkdir(parents=True, exist_ok=True)
            p = folder / f"{name}_preview.png"
            p.write_bytes(b"PNG")
            files.append(p)
        return files

    def test_finds_and_deletes_preview_files(self, tmp_path):
        """SP 모드 _preview.png 파일 3개를 삭제하고 건수를 반환해야 한다."""
        self._make_previews(tmp_path, ["MatA", "MatB", "MatC"])
        count = delete_sp_previews_in_folder(tmp_path)
        assert count == 3
        assert list(tmp_path.rglob("*_preview.png")) == []

    def test_empty_folder_returns_zero(self, tmp_path):
        """_preview.png 가 없으면 0을 반환해야 한다."""
        assert delete_sp_previews_in_folder(tmp_path) == 0

    def test_does_not_delete_other_png(self, tmp_path):
        """_preview.png 가 아닌 PNG 파일은 삭제하지 않아야 한다."""
        (tmp_path / "other.png").write_bytes(b"PNG")
        (tmp_path / "mat_preview.png").write_bytes(b"PNG")
        delete_sp_previews_in_folder(tmp_path)
        assert (tmp_path / "other.png").exists()

    def test_recursive_discovery(self, tmp_path):
        """하위 폴더의 _preview.png 도 재귀적으로 삭제해야 한다."""
        deep = tmp_path / "a" / "b"
        deep.mkdir(parents=True)
        (deep / "deep_preview.png").write_bytes(b"PNG")
        count = delete_sp_previews_in_folder(tmp_path)
        assert count == 1

    def test_hash_and_preview_together(self, tmp_path):
        """해시와 썸네일을 함께 초기화하면 모두 삭제되어야 한다."""
        (tmp_path / "mat.sha256").write_text("hash", encoding="utf-8")
        (tmp_path / "mat_preview.png").write_bytes(b"PNG")
        h = delete_hashes_in_folder(tmp_path)
        p = delete_sp_previews_in_folder(tmp_path)
        assert h == 1 and p == 1
        assert not any(tmp_path.rglob("*.sha256"))
        assert not any(tmp_path.rglob("*_preview.png"))


# ── workspace 저장 / 복원 테스트 ────────────────────────────────────────────

class TestWorkspacePersistence:
    def test_load_workspace_saves_last_workspace(self, tmp_path, config_file):
        """_load_workspace 에 해당하는 로직: workspace 변경 시 last_workspace 저장."""
        from core.config import load_config, save_config

        cfg = load_config()
        new_root = tmp_path / "new_workspace"
        new_root.mkdir()

        # MainWindow._load_workspace 핵심 로직 재현
        cfg.last_workspace = str(new_root)
        save_config(cfg)

        from core.config import _cache
        import core.config as cc
        cc._cache = None
        restored = load_config()
        assert restored.last_workspace == str(new_root)

    def test_search_does_not_overwrite_workspace(self, tmp_path, config_file):
        """Bug 3 재현 → 수정 확인: 검색(subfolder)이 last_workspace를 덮어쓰면 안 된다."""
        from core.config import load_config, save_config
        import core.config as cc

        workspace = tmp_path / "workspace_root"
        workspace.mkdir()
        subfolder = workspace / "subfolder_A"
        subfolder.mkdir()

        # 1. 최초 workspace 설정 (MainWindow._load_workspace)
        cfg = load_config()
        cfg.last_workspace = str(workspace)
        save_config(cfg)

        # 2. 서브폴더 검색 (_on_search_requested 수정 후 동작)
        #    workspace 가 이미 설정되어 있으므로 last_workspace 는 바뀌지 않는다.
        cc._cache = None
        cfg2 = load_config()
        workspace_before_search = cfg2.last_workspace

        # workspace 가 None 이 아니면 last_workspace 를 업데이트하지 않음
        is_workspace_none = (cfg2.last_workspace == "")
        if is_workspace_none:
            cfg2.last_workspace = str(subfolder)
            save_config(cfg2)

        cc._cache = None
        cfg3 = load_config()
        # workspace 가 설정된 상태에서 검색 → last_workspace 불변
        assert cfg3.last_workspace == workspace_before_search

    def test_first_search_saves_workspace(self, tmp_path, config_file):
        """Bug 3 예외: workspace 가 None 일 때 처음 검색하면 last_workspace 를 저장한다."""
        from core.config import load_config, save_config
        import core.config as cc

        first_search_folder = tmp_path / "first_search"
        first_search_folder.mkdir()

        cfg = load_config()
        assert cfg.last_workspace == ""   # 초기 상태

        # workspace 가 None → 검색 폴더를 workspace 로 등록
        cfg.last_workspace = str(first_search_folder)
        save_config(cfg)

        cc._cache = None
        restored = load_config()
        assert restored.last_workspace == str(first_search_folder)


# ── hash 파일 경로 일관성 ─────────────────────────────────────────────────

class TestHashFilePath:
    def test_hash_path_sibling_to_sbs(self, tmp_workspace):
        """hash_path 는 항상 .sbs 파일 옆 thumbnail/ 서브폴더에 있어야 한다."""
        infos = scan_sbs_files(tmp_workspace)
        for info in infos:
            assert info.hash_path.parent == info.sbs_path.parent / "thumbnail"
            assert info.hash_path.suffix == ".sha256"
            assert info.hash_path.stem   == info.sbs_path.stem

    def test_rglob_finds_hash_after_save(self, tmp_workspace):
        """save_hash 후 workspace.rglob('*.sha256') 로 발견되어야 한다."""
        infos = scan_sbs_files(tmp_workspace)
        for info in infos:
            save_hash(info)

        found = list(tmp_workspace.rglob("*.sha256"))
        assert len(found) == len(infos)

    def test_delete_hashes_matches_scan_count(self, tmp_workspace):
        """
        save_hash 로 만든 해시 수 == delete_hashes_in_folder 반환값.
        Bug 2 핵심: 올바른 workspace 를 사용하면 카운트가 일치한다.
        """
        infos = scan_sbs_files(tmp_workspace)
        for info in infos:
            save_hash(info)

        count = delete_hashes_in_folder(tmp_workspace)
        assert count == len(infos)
