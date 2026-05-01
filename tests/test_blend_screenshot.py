"""
tests/test_blend_screenshot.py — blend_screenshot / blend_batch_runner 유닛테스트

실제 Blender / Win32 API 없이 실행 가능한 순수 로직 테스트.
"""
from __future__ import annotations

import io
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

# ── 헬퍼 ─────────────────────────────────────────────────────────────────────

def _solid_image(r: int, g: int, b: int, size: int = 64) -> Image.Image:
    img = Image.new("RGB", (size, size), (r, g, b))
    return img


def _save_png(img: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(path))


# ─────────────────────────────────────────────────────────────────────────────
# blend_screenshot — _is_blank_image
# ─────────────────────────────────────────────────────────────────────────────

class TestIsBlankImage:
    def test_white_image_is_blank(self):
        from core.blend_screenshot import _is_blank_image
        img = _solid_image(255, 255, 255)
        assert _is_blank_image(img) is True

    def test_near_white_is_blank(self):
        from core.blend_screenshot import _is_blank_image
        img = _solid_image(240, 240, 240)
        assert _is_blank_image(img) is True

    def test_dark_image_not_blank(self):
        from core.blend_screenshot import _is_blank_image
        img = _solid_image(50, 50, 50)
        assert _is_blank_image(img) is False

    def test_color_image_not_blank(self):
        from core.blend_screenshot import _is_blank_image
        img = _solid_image(120, 80, 60)
        assert _is_blank_image(img) is False

    def test_threshold_boundary(self):
        from core.blend_screenshot import _is_blank_image
        # 밝기 = 0.299*200 + 0.587*200 + 0.114*200 = 200 → 235 미만 → not blank
        img = _solid_image(200, 200, 200)
        assert _is_blank_image(img) is False

    def test_custom_threshold(self):
        from core.blend_screenshot import _is_blank_image
        img = _solid_image(200, 200, 200)
        assert _is_blank_image(img, threshold=199.0) is True


# ─────────────────────────────────────────────────────────────────────────────
# blend_screenshot — _wait_for_signal
# ─────────────────────────────────────────────────────────────────────────────

class TestWaitForSignal:
    def test_signal_already_exists(self, tmp_path):
        from core.blend_screenshot import _wait_for_signal
        sig = tmp_path / "blend_ready_test.signal"
        sig.touch()
        assert _wait_for_signal(sig, timeout=1.0) is True

    def test_signal_appears_late(self, tmp_path):
        from core.blend_screenshot import _wait_for_signal
        import threading
        sig = tmp_path / "blend_ready_test.signal"

        def _create_after():
            time.sleep(0.4)
            sig.touch()

        threading.Thread(target=_create_after, daemon=True).start()
        assert _wait_for_signal(sig, timeout=2.0) is True

    def test_signal_timeout(self, tmp_path):
        from core.blend_screenshot import _wait_for_signal
        sig = tmp_path / "never_exists.signal"
        assert _wait_for_signal(sig, timeout=0.3) is False


# ─────────────────────────────────────────────────────────────────────────────
# blend_screenshot — capture_blend_thumbnail (모킹)
# ─────────────────────────────────────────────────────────────────────────────

class TestCaptureBlendThumbnail:
    """
    실제 Blender 없이 subprocess / Win32 를 모킹하여 경로 A/B 를 검증합니다.
    """

    def _make_fake_proc(self, pid: int = 9999) -> MagicMock:
        proc = MagicMock()
        proc.pid = pid
        proc.wait.return_value = 0
        return proc

    def test_path_a_opengl_render(self, tmp_path):
        """경로 A: OpenGL 렌더 PNG 가 존재하면 그것을 사용."""
        import sys
        if sys.platform != "win32":
            pytest.skip("Windows 전용")

        from core.blend_screenshot import capture_blend_thumbnail

        blend   = tmp_path / "test.blend"
        blend.touch()
        exe     = tmp_path / "blender.exe"
        exe.touch()
        output  = tmp_path / "thumbnail" / "test_preview.png"
        pid     = 9999
        tmp_dir = tmp_path / "tmp"
        tmp_dir.mkdir()

        # 렌더 PNG 미리 생성 (경로 A 트리거)
        render_png = tmp_dir / f"blend_render_{pid}.png"
        _save_png(_solid_image(100, 120, 80, 512), render_png)

        signal_file = tmp_dir / f"blend_ready_{pid}.signal"

        fake_proc = self._make_fake_proc(pid)

        with patch("core.blend_screenshot.subprocess.Popen", return_value=fake_proc), \
             patch("core.blend_screenshot.tempfile.gettempdir", return_value=str(tmp_dir)), \
             patch("core.blend_screenshot._wait_for_window", return_value=12345), \
             patch("core.blend_screenshot._user32") as u32, \
             patch("core.blend_screenshot._wait_for_signal",
                   side_effect=lambda p, timeout: (signal_file.touch() or True)):
            result = capture_blend_thumbnail(
                blend_path=blend, output_path=output,
                blender_exe=exe, resolution=512,
                load_wait=1.0, window_timeout=5.0,
            )

        assert result is True
        assert output.exists()
        img = Image.open(output)
        assert img.size == (512, 512)

    def test_missing_blend_returns_false(self, tmp_path):
        """blend 파일이 없으면 즉시 False 반환."""
        import sys
        if sys.platform != "win32":
            pytest.skip("Windows 전용")

        from core.blend_screenshot import capture_blend_thumbnail
        exe = tmp_path / "blender.exe"
        exe.touch()
        result = capture_blend_thumbnail(
            blend_path=tmp_path / "nonexistent.blend",
            output_path=tmp_path / "out.png",
            blender_exe=exe,
        )
        assert result is False

    def test_missing_blender_exe_returns_false(self, tmp_path):
        """blender.exe 가 없으면 즉시 False 반환."""
        import sys
        if sys.platform != "win32":
            pytest.skip("Windows 전용")

        from core.blend_screenshot import capture_blend_thumbnail
        blend = tmp_path / "test.blend"
        blend.touch()
        result = capture_blend_thumbnail(
            blend_path=blend,
            output_path=tmp_path / "out.png",
            blender_exe=tmp_path / "nonexistent_blender.exe",
        )
        assert result is False

    def test_window_timeout_returns_false(self, tmp_path):
        """창이 나타나지 않으면 False 반환."""
        import sys
        if sys.platform != "win32":
            pytest.skip("Windows 전용")

        from core.blend_screenshot import capture_blend_thumbnail
        blend = tmp_path / "test.blend"
        blend.touch()
        exe   = tmp_path / "blender.exe"
        exe.touch()

        fake_proc = self._make_fake_proc()

        with patch("core.blend_screenshot.subprocess.Popen", return_value=fake_proc), \
             patch("core.blend_screenshot._wait_for_window", return_value=None):
            result = capture_blend_thumbnail(
                blend_path=blend, output_path=tmp_path / "out.png",
                blender_exe=exe, window_timeout=0.1,
            )

        assert result is False


# ─────────────────────────────────────────────────────────────────────────────
# BlenderFileInfo — duck-typing 호환
# ─────────────────────────────────────────────────────────────────────────────

class TestBlenderFileInfoDuckTyping:
    def _make_info(self, tmp_path: Path) -> object:
        from core.blender_scanner import BlenderFileInfo
        blend = tmp_path / "test.blend"
        blend.touch()
        return BlenderFileInfo(
            blend_path     = blend,
            thumbnail_path = None,
            hash_path      = tmp_path / "thumbnail" / "test.sha256",
            file_size      = 0,
            modified_at    = datetime.now(),
        )

    def test_sbs_path_alias(self, tmp_path):
        info = self._make_info(tmp_path)
        blend = tmp_path / "test.blend"
        assert info.sbs_path == blend

    def test_stem(self, tmp_path):
        info = self._make_info(tmp_path)
        assert info.stem == "test"

    def test_folder_name(self, tmp_path):
        info = self._make_info(tmp_path)
        assert info.folder_name == tmp_path.name

    def test_file_type(self, tmp_path):
        info = self._make_info(tmp_path)
        assert info.file_type == "BLEND"

    def test_has_sbsar_always_false(self, tmp_path):
        info = self._make_info(tmp_path)
        assert info.has_sbsar is False

    def test_sbsar_path_always_none(self, tmp_path):
        info = self._make_info(tmp_path)
        assert info.sbsar_path is None

    def test_has_thumbnail_false_when_missing(self, tmp_path):
        info = self._make_info(tmp_path)
        assert info.has_thumbnail is False

    def test_has_thumbnail_true_when_exists(self, tmp_path):
        from core.blender_scanner import BlenderFileInfo
        thumb = tmp_path / "thumbnail" / "test_preview.png"
        thumb.parent.mkdir()
        thumb.touch()
        blend = tmp_path / "test.blend"
        blend.touch()
        info = BlenderFileInfo(
            blend_path     = blend,
            thumbnail_path = thumb,
            hash_path      = tmp_path / "thumbnail" / "test.sha256",
            file_size      = 0,
            modified_at    = datetime.now(),
        )
        assert info.has_thumbnail is True


# ─────────────────────────────────────────────────────────────────────────────
# BlendBatchRunner — 상태 머신 (Blender 모킹)
# ─────────────────────────────────────────────────────────────────────────────

class TestBlendBatchRunner:
    def _make_info(self, tmp_path: Path, name: str = "a") -> object:
        from core.blender_scanner import BlenderFileInfo
        blend = tmp_path / f"{name}.blend"
        blend.touch()
        return BlenderFileInfo(
            blend_path     = blend,
            thumbnail_path = None,
            hash_path      = tmp_path / "thumbnail" / f"{name}.sha256",
            file_size      = 1024,
            modified_at    = datetime.now(),
            hash_changed   = True,
        )

    def _make_cfg(self):
        from core.config import AppConfig
        cfg = AppConfig()
        cfg.thumbnail_resolution = 512
        cfg.validate_images      = False
        cfg.render_timeout       = 10
        return cfg

    def test_success_path(self, tmp_path):
        """capture_blend_thumbnail 성공 → OK 결과."""
        from core.blend_batch_runner import BlendBatchRunner, BlendFileStatus

        info  = self._make_info(tmp_path)
        exe   = tmp_path / "blender.exe"
        exe.touch()
        cfg   = self._make_cfg()
        thumb = tmp_path / "thumbnail" / "a_preview.png"

        def _fake_capture(**kwargs):
            kwargs["output_path"].parent.mkdir(parents=True, exist_ok=True)
            _save_png(_solid_image(100, 100, 100, 512), kwargs["output_path"])
            return True

        with patch("core.blend_batch_runner.capture_blend_thumbnail",
                   side_effect=lambda **kw: _fake_capture(**kw)), \
             patch("core.blend_batch_runner.save_hash"):
            runner = BlendBatchRunner([info], exe, cfg, changed_only=False)
            runner.run()

        # 시그널 대신 직접 _process_one 호출 결과 검증
        with patch("core.blend_batch_runner.capture_blend_thumbnail",
                   side_effect=lambda **kw: _fake_capture(**kw)), \
             patch("core.blend_batch_runner.save_hash"):
            runner2 = BlendBatchRunner([info], exe, cfg, changed_only=False)
            result = runner2._process_one(info)

        assert result.status == BlendFileStatus.OK
        assert result.is_success is True
        assert result.tag == "OK"

    def test_capture_fail_returns_failed(self, tmp_path):
        """capture_blend_thumbnail 실패 → FAILED 결과."""
        from core.blend_batch_runner import BlendBatchRunner, BlendFileStatus

        info = self._make_info(tmp_path)
        exe  = tmp_path / "blender.exe"
        exe.touch()
        cfg  = self._make_cfg()

        with patch("core.blend_batch_runner.capture_blend_thumbnail", return_value=False):
            runner = BlendBatchRunner([info], exe, cfg, changed_only=False)
            result = runner._process_one(info)

        assert result.status == BlendFileStatus.FAILED
        assert result.is_success is False
        assert result.tag == "FAIL"
        assert "실패" in (result.error_msg or "")

    def test_changed_only_skips_unchanged(self, tmp_path):
        """changed_only=True 이고 hash_changed=False + 썸네일 있으면 처리 안 함."""
        from core.blender_scanner import BlenderFileInfo
        from core.blend_batch_runner import BlendBatchRunner, BlendFileStatus

        thumb = tmp_path / "thumbnail" / "b_preview.png"
        thumb.parent.mkdir(parents=True)
        thumb.touch()
        blend = tmp_path / "b.blend"
        blend.touch()
        info = BlenderFileInfo(
            blend_path     = blend,
            thumbnail_path = thumb,
            hash_path      = tmp_path / "thumbnail" / "b.sha256",
            file_size      = 0,
            modified_at    = datetime.now(),
            hash_changed   = False,   # 변경 없음
        )
        exe = tmp_path / "blender.exe"
        exe.touch()
        cfg = self._make_cfg()

        with patch("core.blend_batch_runner.capture_blend_thumbnail") as mock_cap:
            runner = BlendBatchRunner([info], exe, cfg, changed_only=True)
            runner.run()
            mock_cap.assert_not_called()

    def test_summary_aggregation(self, tmp_path):
        """BlendBatchSummary.success / failed / skipped 집계 검증."""
        from core.blend_batch_runner import (
            BlendBatchSummary, BlendFileResult, BlendFileStatus,
        )
        from core.blender_scanner import BlenderFileInfo

        def _info(name):
            b = tmp_path / f"{name}.blend"
            b.touch()
            return BlenderFileInfo(
                blend_path=b, thumbnail_path=None,
                hash_path=tmp_path / f"{name}.sha256",
                file_size=0, modified_at=datetime.now(),
            )

        results = [
            BlendFileResult(info=_info("a"), status=BlendFileStatus.OK),
            BlendFileResult(info=_info("b"), status=BlendFileStatus.OK),
            BlendFileResult(info=_info("c"), status=BlendFileStatus.FAILED),
            BlendFileResult(info=_info("d"), status=BlendFileStatus.SKIPPED),
        ]
        summary = BlendBatchSummary(results=results, elapsed_seconds=10.0)
        assert summary.total   == 4
        assert summary.success == 2
        assert summary.failed  == 1
        assert summary.skipped == 1


# ─────────────────────────────────────────────────────────────────────────────
# scan_blend_files — 재귀 탐색
# ─────────────────────────────────────────────────────────────────────────────

class TestScanBlendFiles:
    def test_finds_blend_files(self, tmp_path):
        from core.blender_scanner import scan_blend_files
        (tmp_path / "a.blend").touch()
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "b.blend").touch()
        (tmp_path / "not_blend.txt").touch()

        results = scan_blend_files(tmp_path)
        names = [r.blend_path.name for r in results]
        assert "a.blend" in names
        assert "b.blend" in names
        assert "not_blend.txt" not in names

    def test_excludes_dirs(self, tmp_path):
        from core.blender_scanner import scan_blend_files
        (tmp_path / "__pycache__").mkdir()
        (tmp_path / "__pycache__" / "c.blend").touch()
        (tmp_path / "good.blend").touch()

        results = scan_blend_files(tmp_path)
        names = [r.blend_path.name for r in results]
        assert "c.blend" not in names
        assert "good.blend" in names

    def test_progress_callback(self, tmp_path):
        from core.blender_scanner import scan_blend_files
        (tmp_path / "a.blend").touch()
        calls = []
        scan_blend_files(tmp_path, progress_callback=lambda c, n: calls.append((c, n)))
        assert len(calls) == 1
        assert calls[0][1] == "a.blend"

    def test_file_info_fields(self, tmp_path):
        from core.blender_scanner import scan_blend_files
        blend = tmp_path / "test.blend"
        blend.write_bytes(b"\x00" * 100)

        results = scan_blend_files(tmp_path)
        assert len(results) == 1
        info = results[0]
        assert info.file_size == 100
        assert info.file_type == "BLEND"
        assert info.hash_changed is False   # update_changed_flags 전
