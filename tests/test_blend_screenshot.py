from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from PIL import Image


def _solid_image(r: int, g: int, b: int, size: int = 64) -> Image.Image:
    return Image.new("RGB", (size, size), (r, g, b))


def _save_png(img: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(path))


class TestIsBlankImage:
    def test_white_image_is_blank(self):
        from core.blend_screenshot import _is_blank_image

        assert _is_blank_image(_solid_image(255, 255, 255)) is True

    def test_near_white_is_blank(self):
        from core.blend_screenshot import _is_blank_image

        assert _is_blank_image(_solid_image(240, 240, 240)) is True

    def test_dark_image_not_blank(self):
        from core.blend_screenshot import _is_blank_image

        assert _is_blank_image(_solid_image(50, 50, 50)) is False

    def test_color_image_not_blank(self):
        from core.blend_screenshot import _is_blank_image

        assert _is_blank_image(_solid_image(120, 80, 60)) is False

    def test_threshold_boundary(self):
        from core.blend_screenshot import _is_blank_image

        assert _is_blank_image(_solid_image(200, 200, 200)) is False

    def test_custom_threshold(self):
        from core.blend_screenshot import _is_blank_image

        assert _is_blank_image(_solid_image(200, 200, 200), threshold=199.0) is True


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


class TestCaptureBlendThumbnail:
    def test_saves_explorer_thumbnail(self, tmp_path):
        from core.blend_screenshot import capture_blend_thumbnail

        blend = tmp_path / "test.blend"
        blend.touch()
        output = tmp_path / "thumbnail" / "test_preview.png"

        with patch(
            "core.blend_screenshot._extract_explorer_thumbnail",
            return_value=_solid_image(100, 120, 80, 256),
        ) as mock_extract:
            result = capture_blend_thumbnail(
                blend_path=blend,
                output_path=output,
                blender_exe=None,
                resolution=512,
                load_wait=1.0,
                window_timeout=5.0,
            )

        assert result is True
        mock_extract.assert_called_once_with(blend, 512)
        assert output.exists()
        assert Image.open(output).size == (512, 512)

    def test_missing_blend_returns_false(self, tmp_path):
        from core.blend_screenshot import capture_blend_thumbnail

        result = capture_blend_thumbnail(
            blend_path=tmp_path / "nonexistent.blend",
            output_path=tmp_path / "out.png",
            blender_exe=None,
        )
        assert result is False

    def test_missing_blender_exe_is_ignored(self, tmp_path):
        from core.blend_screenshot import capture_blend_thumbnail

        blend = tmp_path / "test.blend"
        blend.touch()
        output = tmp_path / "out.png"

        with patch(
            "core.blend_screenshot._extract_explorer_thumbnail",
            return_value=_solid_image(90, 90, 90, 128),
        ):
            result = capture_blend_thumbnail(
                blend_path=blend,
                output_path=output,
                blender_exe=tmp_path / "nonexistent_blender.exe",
            )

        assert result is True
        assert output.exists()

    def test_shell_thumbnail_failure_returns_false(self, tmp_path):
        from core.blend_screenshot import capture_blend_thumbnail

        blend = tmp_path / "test.blend"
        blend.touch()

        with patch("core.blend_screenshot._extract_explorer_thumbnail", return_value=None):
            result = capture_blend_thumbnail(
                blend_path=blend,
                output_path=tmp_path / "out.png",
                blender_exe=None,
            )

        assert result is False


class TestBlenderFileInfoDuckTyping:
    def _make_info(self, tmp_path: Path) -> object:
        from core.blender_scanner import BlenderFileInfo

        blend = tmp_path / "test.blend"
        blend.touch()
        return BlenderFileInfo(
            blend_path=blend,
            thumbnail_path=None,
            hash_path=tmp_path / "thumbnail" / "test.sha256",
            file_size=0,
            modified_at=datetime.now(),
        )

    def test_sbs_path_alias(self, tmp_path):
        assert self._make_info(tmp_path).sbs_path == tmp_path / "test.blend"

    def test_stem(self, tmp_path):
        assert self._make_info(tmp_path).stem == "test"

    def test_folder_name(self, tmp_path):
        assert self._make_info(tmp_path).folder_name == tmp_path.name

    def test_file_type(self, tmp_path):
        assert self._make_info(tmp_path).file_type == "BLEND"

    def test_has_sbsar_always_false(self, tmp_path):
        assert self._make_info(tmp_path).has_sbsar is False

    def test_sbsar_path_always_none(self, tmp_path):
        assert self._make_info(tmp_path).sbsar_path is None

    def test_has_thumbnail_false_when_missing(self, tmp_path):
        assert self._make_info(tmp_path).has_thumbnail is False

    def test_has_thumbnail_true_when_exists(self, tmp_path):
        from core.blender_scanner import BlenderFileInfo

        thumb = tmp_path / "thumbnail" / "test_preview.png"
        thumb.parent.mkdir()
        thumb.touch()
        blend = tmp_path / "test.blend"
        blend.touch()
        info = BlenderFileInfo(
            blend_path=blend,
            thumbnail_path=thumb,
            hash_path=tmp_path / "thumbnail" / "test.sha256",
            file_size=0,
            modified_at=datetime.now(),
        )
        assert info.has_thumbnail is True


class TestBlendBatchRunner:
    def _make_info(self, tmp_path: Path, name: str = "a") -> object:
        from core.blender_scanner import BlenderFileInfo

        blend = tmp_path / f"{name}.blend"
        blend.touch()
        return BlenderFileInfo(
            blend_path=blend,
            thumbnail_path=None,
            hash_path=tmp_path / "thumbnail" / f"{name}.sha256",
            file_size=1024,
            modified_at=datetime.now(),
            hash_changed=True,
        )

    def _make_cfg(self):
        from core.config import AppConfig

        cfg = AppConfig()
        cfg.thumbnail_resolution = 512
        cfg.validate_images = False
        cfg.render_timeout = 10
        return cfg

    def test_success_path(self, tmp_path):
        from core.blend_batch_runner import BlendBatchRunner
        from core.thumbnail_worker import ThumbnailStatus

        info = self._make_info(tmp_path)
        cfg = self._make_cfg()

        def _fake_capture(**kwargs):
            _save_png(_solid_image(100, 100, 100, 512), kwargs["output_path"])
            return True

        with patch("core.blend_batch_runner.capture_blend_thumbnail", side_effect=_fake_capture), \
             patch("core.thumbnail_worker.save_hash"):
            result = BlendBatchRunner([info], None, cfg, changed_only=False)._process_one(info)

        assert result.status == ThumbnailStatus.OK
        assert result.is_success is True
        assert result.tag == "OK"

    def test_capture_fail_returns_failed(self, tmp_path):
        from core.blend_batch_runner import BlendBatchRunner
        from core.thumbnail_worker import ThumbnailStatus

        info = self._make_info(tmp_path)
        cfg = self._make_cfg()

        with patch("core.blend_batch_runner.capture_blend_thumbnail", return_value=False):
            result = BlendBatchRunner([info], None, cfg, changed_only=False)._process_one(info)

        assert result.status == ThumbnailStatus.FAILED
        assert result.is_success is False
        assert result.tag == "FAIL"
        assert "썸네일" in (result.error_msg or "")

    def test_changed_only_skips_unchanged(self, tmp_path):
        from core.blend_batch_runner import BlendBatchRunner
        from core.blender_scanner import BlenderFileInfo

        thumb = tmp_path / "thumbnail" / "b_preview.png"
        thumb.parent.mkdir(parents=True)
        thumb.touch()
        blend = tmp_path / "b.blend"
        blend.touch()
        info = BlenderFileInfo(
            blend_path=blend,
            thumbnail_path=thumb,
            hash_path=tmp_path / "thumbnail" / "b.sha256",
            file_size=0,
            modified_at=datetime.now(),
            hash_changed=False,
        )

        with patch("core.blend_batch_runner.capture_blend_thumbnail") as mock_cap:
            BlendBatchRunner([info], None, self._make_cfg(), changed_only=True).run()

        mock_cap.assert_not_called()

    def test_summary_aggregation(self, tmp_path):
        from core.thumbnail_worker import ThumbnailResult, ThumbnailStatus, ThumbnailSummary
        from core.blender_scanner import BlenderFileInfo

        def _info(name):
            b = tmp_path / f"{name}.blend"
            b.touch()
            return BlenderFileInfo(
                blend_path=b,
                thumbnail_path=None,
                hash_path=tmp_path / f"{name}.sha256",
                file_size=0,
                modified_at=datetime.now(),
            )

        summary = ThumbnailSummary(
            results=[
                ThumbnailResult(info=_info("a"), status=ThumbnailStatus.OK),
                ThumbnailResult(info=_info("b"), status=ThumbnailStatus.OK),
                ThumbnailResult(info=_info("c"), status=ThumbnailStatus.FAILED),
                ThumbnailResult(info=_info("d"), status=ThumbnailStatus.SKIPPED),
            ],
            elapsed_seconds=10.0,
        )

        assert summary.total == 4
        assert summary.success == 2
        assert summary.failed == 1
        assert summary.skipped == 1


class TestScanBlendFiles:
    def test_finds_blend_files(self, tmp_path):
        from core.blender_scanner import scan_blend_files

        (tmp_path / "a.blend").touch()
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "b.blend").touch()
        (tmp_path / "not_blend.txt").touch()

        names = [r.blend_path.name for r in scan_blend_files(tmp_path)]
        assert "a.blend" in names
        assert "b.blend" in names
        assert "not_blend.txt" not in names

    def test_excludes_dirs(self, tmp_path):
        from core.blender_scanner import scan_blend_files

        (tmp_path / "__pycache__").mkdir()
        (tmp_path / "__pycache__" / "c.blend").touch()
        (tmp_path / "good.blend").touch()

        names = [r.blend_path.name for r in scan_blend_files(tmp_path)]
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
        assert results[0].file_size == 100
        assert results[0].file_type == "BLEND"
        assert results[0].hash_changed is False
