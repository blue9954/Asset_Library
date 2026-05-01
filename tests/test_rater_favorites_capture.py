"""
tests/test_rater_favorites_capture.py — rater / favorites / capture_blocker 유닛테스트
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch, MagicMock


# ─────────────────────────────────────────────────────────────────────────────
# rater
# ─────────────────────────────────────────────────────────────────────────────

class TestRater:
    def _blend(self, tmp_path: Path) -> Path:
        p = tmp_path / "test.blend"
        p.touch()
        return p

    def test_default_rating_is_zero(self, tmp_path):
        from core.rater import get_rating
        assert get_rating(self._blend(tmp_path)) == 0

    def test_set_and_get(self, tmp_path):
        from core.rater import get_rating, set_rating
        p = self._blend(tmp_path)
        set_rating(p, 3)
        assert get_rating(p) == 3

    def test_set_five(self, tmp_path):
        from core.rater import get_rating, set_rating
        p = self._blend(tmp_path)
        set_rating(p, 5)
        assert get_rating(p) == 5

    def test_clamp_above_five(self, tmp_path):
        from core.rater import get_rating, set_rating
        p = self._blend(tmp_path)
        set_rating(p, 9)
        assert get_rating(p) == 5

    def test_set_zero_removes_file(self, tmp_path):
        from core.rater import get_rating, set_rating, stars_path_for
        p = self._blend(tmp_path)
        set_rating(p, 4)
        assert stars_path_for(p).exists()
        set_rating(p, 0)
        assert not stars_path_for(p).exists()
        assert get_rating(p) == 0

    def test_stars_in_thumbnail_subdir(self, tmp_path):
        from core.rater import set_rating, stars_path_for
        p = self._blend(tmp_path)
        set_rating(p, 2)
        sp = stars_path_for(p)
        assert sp.parent.name == "thumbnail"
        assert sp.suffix == ".stars"

    def test_corrupted_file_returns_zero(self, tmp_path):
        from core.rater import get_rating, stars_path_for
        p = self._blend(tmp_path)
        sp = stars_path_for(p)
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text("not_a_number", encoding="utf-8")
        assert get_rating(p) == 0

    def test_overwrite_rating(self, tmp_path):
        from core.rater import get_rating, set_rating
        p = self._blend(tmp_path)
        set_rating(p, 2)
        set_rating(p, 5)
        assert get_rating(p) == 5


# ─────────────────────────────────────────────────────────────────────────────
# favorites
# ─────────────────────────────────────────────────────────────────────────────

class TestFavorites:
    def _patch_file(self, tmp_path: Path):
        fav_file = tmp_path / "favorites.json"
        return patch("core.favorites._FAVORITES_FILE", fav_file)

    def test_empty_favorites(self, tmp_path):
        with self._patch_file(tmp_path):
            from core.favorites import load_favorites
            assert load_favorites() == set()

    def test_add_favorite(self, tmp_path):
        with self._patch_file(tmp_path):
            from core.favorites import add_favorite, is_favorite
            p = tmp_path / "model.sbs"
            p.touch()
            add_favorite(p)
            assert is_favorite(p) is True

    def test_remove_favorite(self, tmp_path):
        with self._patch_file(tmp_path):
            from core.favorites import add_favorite, remove_favorite, is_favorite
            p = tmp_path / "model.sbs"
            p.touch()
            add_favorite(p)
            remove_favorite(p)
            assert is_favorite(p) is False

    def test_toggle_adds_then_removes(self, tmp_path):
        with self._patch_file(tmp_path):
            from core.favorites import toggle_favorite, is_favorite
            p = tmp_path / "model.sbs"
            p.touch()
            assert toggle_favorite(p) is True
            assert is_favorite(p) is True
            assert toggle_favorite(p) is False
            assert is_favorite(p) is False

    def test_multiple_favorites(self, tmp_path):
        with self._patch_file(tmp_path):
            from core.favorites import add_favorite, load_favorites
            paths = [tmp_path / f"{i}.sbs" for i in range(3)]
            for p in paths:
                p.touch()
                add_favorite(p)
            loaded = load_favorites()
            assert all(str(p) in loaded for p in paths)

    def test_json_format(self, tmp_path):
        fav_file = tmp_path / "favorites.json"
        with patch("core.favorites._FAVORITES_FILE", fav_file):
            from core.favorites import add_favorite
            p = tmp_path / "x.sbs"
            p.touch()
            add_favorite(p)
        data = json.loads(fav_file.read_text())
        assert "favorites" in data
        assert str(p) in data["favorites"]

    def test_remove_nonexistent_does_not_raise(self, tmp_path):
        with self._patch_file(tmp_path):
            from core.favorites import remove_favorite
            remove_favorite(tmp_path / "ghost.sbs")  # should not raise

    def test_is_favorite_false_for_missing(self, tmp_path):
        with self._patch_file(tmp_path):
            from core.favorites import is_favorite
            assert is_favorite(tmp_path / "not_added.sbs") is False


# ─────────────────────────────────────────────────────────────────────────────
# capture_blocker
# ─────────────────────────────────────────────────────────────────────────────

class TestCaptureBlocker:
    _TASKLIST_OBS = (
        '"obs64.exe","1234","Console","1","50,000 K"\r\n'
        '"notepad.exe","5678","Console","1","10,000 K"\r\n'
    )
    _TASKLIST_CLEAN = '"notepad.exe","5678","Console","1","10,000 K"\r\n'

    def test_finds_obs(self):
        import sys
        if sys.platform != "win32":
            import pytest; pytest.skip("Windows 전용")

        from core.capture_blocker import find_running_capture_procs
        mock_result = MagicMock()
        mock_result.stdout = self._TASKLIST_OBS
        with patch("core.capture_blocker.subprocess.run", return_value=mock_result):
            procs = find_running_capture_procs()
        assert len(procs) == 1
        pid, exe, name = procs[0]
        assert pid == 1234
        assert exe == "obs64.exe"
        assert "OBS" in name

    def test_no_capture_procs(self):
        import sys
        if sys.platform != "win32":
            import pytest; pytest.skip("Windows 전용")

        from core.capture_blocker import find_running_capture_procs
        mock_result = MagicMock()
        mock_result.stdout = self._TASKLIST_CLEAN
        with patch("core.capture_blocker.subprocess.run", return_value=mock_result):
            procs = find_running_capture_procs()
        assert procs == []

    def test_terminate_calls_taskkill(self):
        import sys
        if sys.platform != "win32":
            import pytest; pytest.skip("Windows 전용")

        from core.capture_blocker import terminate_procs
        mock_result = MagicMock()
        mock_result.returncode = 0
        with patch("core.capture_blocker.subprocess.run", return_value=mock_result) as mock_run:
            count = terminate_procs([1234, 5678])
        assert count == 2
        calls = [str(c) for c in mock_run.call_args_list]
        assert any("1234" in c for c in calls)
        assert any("5678" in c for c in calls)

    def test_terminate_handles_exception(self):
        import sys
        if sys.platform != "win32":
            import pytest; pytest.skip("Windows 전용")

        from core.capture_blocker import terminate_procs
        with patch("core.capture_blocker.subprocess.run", side_effect=OSError):
            count = terminate_procs([9999])
        assert count == 0

    def test_non_windows_returns_empty(self):
        from core.capture_blocker import find_running_capture_procs, terminate_procs
        with patch("core.capture_blocker.sys") as mock_sys:
            mock_sys.platform = "linux"
            assert find_running_capture_procs() == []
            assert terminate_procs([1234]) == 0


# ─────────────────────────────────────────────────────────────────────────────
# SBSFileInfo rating 필드
# ─────────────────────────────────────────────────────────────────────────────

class TestFileInfoRating:
    def test_sbs_file_info_has_rating(self, tmp_path):
        from core.scanner import SBSFileInfo
        from datetime import datetime
        f = tmp_path / "test.sbs"
        f.touch()
        info = SBSFileInfo(
            sbs_path=f, sbsar_path=None, thumbnail_path=None,
            hash_path=tmp_path / "test.sha256",
            file_size=0, modified_at=datetime.now(),
        )
        assert info.rating == 0

    def test_spp_file_info_has_rating(self, tmp_path):
        from core.sp_scanner import SPPFileInfo
        from datetime import datetime
        f = tmp_path / "test.spp"
        f.touch()
        info = SPPFileInfo(
            spp_path=f, thumbnail_path=None,
            hash_path=tmp_path / "test.sha256",
            textures_dir=None, file_size=0,
            modified_at=datetime.now(),
        )
        assert info.rating == 0

    def test_blend_file_info_has_rating(self, tmp_path):
        from core.blender_scanner import BlenderFileInfo
        from datetime import datetime
        f = tmp_path / "test.blend"
        f.touch()
        info = BlenderFileInfo(
            blend_path=f, thumbnail_path=None,
            hash_path=tmp_path / "test.sha256",
            file_size=0, modified_at=datetime.now(),
        )
        assert info.rating == 0

    def test_scan_loads_rating(self, tmp_path):
        from core.scanner import scan_sbs_files
        from core.rater import set_rating
        f = tmp_path / "model.sbs"
        f.write_bytes(b"\x00" * 10)
        set_rating(f, 4)
        results = scan_sbs_files(tmp_path)
        assert len(results) == 1
        assert results[0].rating == 4

    def test_dataclass_replace_preserves_rating(self, tmp_path):
        from core.scanner import SBSFileInfo
        from datetime import datetime
        from dataclasses import replace
        f = tmp_path / "test.sbs"
        f.touch()
        info = SBSFileInfo(
            sbs_path=f, sbsar_path=None, thumbnail_path=None,
            hash_path=tmp_path / "test.sha256",
            file_size=0, modified_at=datetime.now(),
            rating=3,
        )
        updated = replace(info, hash_changed=True)
        assert updated.rating == 3
