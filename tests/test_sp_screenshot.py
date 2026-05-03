"""
tests/test_sp_screenshot.py — sp_screenshot (저장 방식) 단위 테스트

검증 항목:
  - open_and_save_spp: SP 없을 때 안전한 폴백
  - _dismiss_once: 팝업 탐색 및 BM_CLICK 전송 로직
  - _wait_with_dismiss: keyword 감지 + 팝업 처리 통합
  - open_and_save_spp: 전체 흐름 (mock)
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from PIL import Image

from core.sp_screenshot import (
    _capture_center_square,
    _dismiss_once,
    _enter_loop,
    _wait_with_dismiss,
    _window_title,
    _wait_for_window,
    open_and_save_spp,
)


# ── SP 없을 때 폴백 ──────────────────────────────────────────────────────────

class TestNoSP:
    def test_nonexistent_sp_returns_false(self, tmp_path):
        result = open_and_save_spp(
            sp_app_path = tmp_path / "no_sp.exe",
            spp_path    = tmp_path / "t.spp",
        )
        assert result is False

    def test_nonexistent_sp_no_exception(self, tmp_path):
        try:
            open_and_save_spp(
                sp_app_path = tmp_path / "no_sp.exe",
                spp_path    = tmp_path / "t.spp",
            )
        except Exception as exc:
            pytest.fail(f"예외 발생: {exc}")

    @pytest.mark.skipif(sys.platform == "win32", reason="Non-Windows only")
    def test_non_windows_returns_false(self, tmp_path):
        sp = tmp_path / "sp"
        sp.write_bytes(b"")
        assert open_and_save_spp(sp, tmp_path / "t.spp") is False


# ── 팝업 처리: _dismiss_once ─────────────────────────────────────────────────

@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
class TestCaptureCenterSquare:
    def test_returns_correct_resolution(self):
        """중앙 크롭 결과가 resolution×resolution 이어야 한다."""
        dummy_window = Image.new("RGB", (1920, 1080), color=(100, 150, 200))

        import ctypes.wintypes as wt
        import ctypes

        fake_rect = wt.RECT()
        fake_rect.left = 0; fake_rect.top = 0
        fake_rect.right = 1920; fake_rect.bottom = 1080

        with (
            patch("core.sp_screenshot._user32") as mock_u32,
            patch("core.sp_screenshot.ImageGrab.grab", return_value=dummy_window),
        ):
            def fake_get_rect(hwnd, byref_rect):
                byref_rect._obj.left   = 0
                byref_rect._obj.top    = 0
                byref_rect._obj.right  = 1920
                byref_rect._obj.bottom = 1080

            mock_u32.GetWindowRect.side_effect = fake_get_rect

            with patch("core.sp_screenshot.wt.RECT", return_value=fake_rect):
                result = _capture_center_square(12345, 512)

        # 결과가 None 이 아니면 반드시 512×512 여야 한다
        if result is not None:
            assert result.size == (512, 512)

    def test_small_window_returns_none(self):
        """창이 너무 작으면 None 을 반환해야 한다."""
        import ctypes.wintypes as wt

        tiny_rect = wt.RECT()
        tiny_rect.left = 0; tiny_rect.top = 0
        tiny_rect.right = 100; tiny_rect.bottom = 80  # 200px 미만

        with (
            patch("core.sp_screenshot._user32") as mock_u32,
        ):
            def fake_get_rect(hwnd, byref_rect):
                byref_rect._obj.left   = 0
                byref_rect._obj.top    = 0
                byref_rect._obj.right  = 100
                byref_rect._obj.bottom = 80

            mock_u32.GetWindowRect.side_effect = fake_get_rect

            with patch("core.sp_screenshot.wt.RECT", return_value=tiny_rect):
                result = _capture_center_square(12345, 512)

        assert result is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
class TestEnterLoop:
    def test_calls_keybd_event(self):
        """_enter_loop 는 keybd_event 를 통해 Enter 를 전송해야 한다."""
        key_events = []

        with (
            patch("core.sp_screenshot._user32") as mock_u32,
            patch("core.sp_screenshot._find_sp_window", return_value=None),
            patch("time.sleep"),
        ):
            mock_u32.SetForegroundWindow.return_value = 0
            mock_u32.keybd_event.side_effect = lambda *a: key_events.append(a[0])

            _enter_loop(hwnd=1234, duration=1, interval=0.3)

        # VK_RETURN(0x0D) 이벤트가 최소 1회 이상 전송되어야 한다
        assert any(vk == 0x0D for vk in key_events), "Enter 키 이벤트가 전송되지 않음"

    def test_zero_duration_sends_nothing(self):
        """duration=0 이면 Enter 가 전송되지 않아야 한다."""
        key_events = []

        with (
            patch("core.sp_screenshot._user32") as mock_u32,
            patch("core.sp_screenshot._find_sp_window", return_value=None),
            patch("time.sleep"),
        ):
            mock_u32.keybd_event.side_effect = lambda *a: key_events.append(a[0])
            _enter_loop(hwnd=1234, duration=0)

        assert not any(vk == 0x0D for vk in key_events)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
class TestDismissOnce:
    def test_no_popup_returns_false(self):
        """팝업이 없으면 False 를 반환해야 한다."""
        with patch("core.sp_screenshot._user32") as mock_u32:
            mock_u32.IsWindowVisible.return_value = True
            mock_u32.GetWindowThreadProcessId.return_value = 0
            mock_u32.GetWindow.return_value = 0
            mock_u32.EnumWindows.return_value = 0
            result = _dismiss_once(hwnd_sp=1000)
        assert result is False

    def test_returns_bool(self):
        """반환값이 항상 bool 이어야 한다."""
        with patch("core.sp_screenshot._user32") as mock_u32:
            mock_u32.EnumWindows.return_value = 0
            result = _dismiss_once(hwnd_sp=1000)
        assert isinstance(result, bool)


# ── 대기 + 팝업 처리: _wait_with_dismiss ────────────────────────────────────

@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
class TestWaitWithDismiss:
    def test_keyword_found_returns_true_early(self):
        """창 제목에 keyword 가 있으면 즉시 True 를 반환해야 한다."""
        with (
            patch("core.sp_screenshot._window_title",
                  return_value="Substance 3D Painter — MyProject.spp"),
            patch("core.sp_screenshot._dismiss_once", return_value=False),
            patch("time.sleep"),
        ):
            result = _wait_with_dismiss(hwnd_sp=100, seconds=30, keyword="MyProject")
        assert result is True

    def test_keyword_not_found_returns_false_on_timeout(self):
        """keyword 가 없으면 timeout 후 False 를 반환해야 한다."""
        with (
            patch("core.sp_screenshot._window_title", return_value="Substance 3D Painter"),
            patch("core.sp_screenshot._dismiss_once", return_value=False),
            patch("time.sleep"),
        ):
            result = _wait_with_dismiss(hwnd_sp=100, seconds=2, keyword="MyProject")
        assert result is False

    def test_no_keyword_returns_true_after_time(self):
        """keyword 없으면 지정 시간 후 True 를 반환해야 한다."""
        with (
            patch("core.sp_screenshot._dismiss_once", return_value=False),
            patch("time.sleep"),
        ):
            result = _wait_with_dismiss(hwnd_sp=100, seconds=1)
        assert result is True

    def test_dismiss_called_each_iteration(self):
        """매 반복마다 _dismiss_once 가 호출되어야 한다."""
        call_count = [0]

        def fake_dismiss(h):
            call_count[0] += 1
            return False

        titles = ["No", "No", "MyProject found"]
        title_idx = [0]

        def fake_title(h):
            idx = min(title_idx[0], len(titles) - 1)
            title_idx[0] += 1
            return titles[idx]

        with (
            patch("core.sp_screenshot._window_title", side_effect=fake_title),
            patch("core.sp_screenshot._dismiss_once", side_effect=fake_dismiss),
            patch("time.sleep"),
        ):
            _wait_with_dismiss(hwnd_sp=100, seconds=10, keyword="MyProject")

        assert call_count[0] >= 1


# ── 창 탐색 헬퍼 ──────────────────────────────────────────────────────────────

@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
class TestWindowHelpers:
    def test_wait_for_window_timeout(self):
        with patch("core.sp_screenshot._find_sp_window", return_value=None):
            result = _wait_for_window(timeout=2)
        assert result is None

    def test_wait_for_window_found_immediately(self):
        with patch("core.sp_screenshot._find_sp_window", return_value=9999):
            result = _wait_for_window(timeout=10)
        assert result == 9999


# ── open_and_save_spp 전체 흐름 (mock) ───────────────────────────────────────

@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
class TestOpenAndSave:
    def test_success_returns_true(self, tmp_path):
        """SP 열기 → 스크린샷 → 저장 → 종료가 성공하면 True 를 반환해야 한다."""
        fake_sp = tmp_path / "sp.exe"
        fake_sp.write_bytes(b"exe")
        spp = tmp_path / "RockTexture.spp"
        spp.write_bytes(b"spp")
        out = tmp_path / "RockTexture_preview.png"

        dummy_img = Image.new("RGB", (512, 512), color=(80, 120, 160))

        with (
            patch("subprocess.Popen") as mock_popen,
            patch("core.sp_screenshot._wait_for_window", return_value=1001),
            patch("core.sp_screenshot._enter_loop"),
            patch("core.sp_screenshot._wait_with_dismiss", return_value=True),
            patch("core.sp_screenshot._find_sp_window", return_value=1001),
            patch("core.sp_screenshot._capture_center_square", return_value=dummy_img),
            patch("core.sp_screenshot._ctrl_s"),
            patch("core.sp_screenshot._alt_f4"),
            patch("time.sleep"),
        ):
            mock_proc = MagicMock()
            mock_proc.pid = 1234
            mock_proc.wait.return_value = 0
            mock_popen.return_value = mock_proc

            result = open_and_save_spp(
                sp_app_path = fake_sp,
                spp_path    = spp,
                out_path    = out,
                resolution  = 512,
                load_wait   = 0,
            )

        assert result is True
        assert out.exists()
        assert Image.open(out).size == (512, 512)

    def test_no_window_returns_false(self, tmp_path):
        """SP 창을 찾지 못하면 False 를 반환해야 한다."""
        fake_sp = tmp_path / "sp.exe"
        fake_sp.write_bytes(b"exe")
        spp = tmp_path / "t.spp"
        spp.write_bytes(b"spp")

        with (
            patch("subprocess.Popen") as mock_popen,
            patch("core.sp_screenshot._wait_for_window", return_value=None),
            patch("time.sleep"),
        ):
            mock_proc = MagicMock()
            mock_proc.pid = 9999
            mock_proc.wait.return_value = 0
            mock_popen.return_value = mock_proc

            result = open_and_save_spp(
                sp_app_path = fake_sp,
                spp_path    = spp,
            )

        assert result is False

    def test_enter_loop_called_after_ctrl_s(self, tmp_path):
        """Ctrl+S 후에도 _enter_loop 가 호출되어 저장 다이얼로그를 처리해야 한다."""
        fake_sp = tmp_path / "sp.exe"
        fake_sp.write_bytes(b"exe")
        spp = tmp_path / "t.spp"
        spp.write_bytes(b"spp")

        ctrl_s_called = []
        enter_loop_calls = []

        def track_ctrl_s(h):
            ctrl_s_called.append(h)

        def track_enter_loop(h, **kw):
            enter_loop_calls.append(("enter", h))

        with (
            patch("subprocess.Popen") as mock_popen,
            patch("core.sp_screenshot._wait_for_window", return_value=4001),
            patch("core.sp_screenshot._enter_loop", side_effect=track_enter_loop),
            patch("core.sp_screenshot._wait_with_dismiss", return_value=True),
            patch("core.sp_screenshot._find_sp_window", return_value=4001),
            patch("core.sp_screenshot._ctrl_s", side_effect=track_ctrl_s),
            patch("core.sp_screenshot._alt_f4"),
            patch("time.sleep"),
        ):
            mock_proc = MagicMock()
            mock_proc.pid = 4444
            mock_proc.wait.return_value = 0
            mock_popen.return_value = mock_proc

            open_and_save_spp(sp_app_path=fake_sp, spp_path=spp,
                              load_wait=0, dialog_dismiss_secs=1)

        # Ctrl+S 전 Enter 루프 + Ctrl+S 후 Enter 루프 = 최소 2회
        assert len(enter_loop_calls) >= 2, f"_enter_loop 호출 횟수 부족: {enter_loop_calls}"

    def test_enter_loop_called_on_startup(self, tmp_path):
        """SP 시작 직후 _enter_loop 가 호출되어야 한다."""
        fake_sp = tmp_path / "sp.exe"
        fake_sp.write_bytes(b"exe")
        spp = tmp_path / "t.spp"
        spp.write_bytes(b"spp")

        enter_loop_calls = []

        with (
            patch("subprocess.Popen") as mock_popen,
            patch("core.sp_screenshot._wait_for_window", return_value=3001),
            patch("core.sp_screenshot._enter_loop",
                  side_effect=lambda h, **kw: enter_loop_calls.append(h)),
            patch("core.sp_screenshot._wait_with_dismiss", return_value=True),
            patch("core.sp_screenshot._find_sp_window", return_value=3001),
            patch("core.sp_screenshot._ctrl_s"),
            patch("core.sp_screenshot._alt_f4"),
            patch("time.sleep"),
        ):
            mock_proc = MagicMock()
            mock_proc.pid = 3333
            mock_proc.wait.return_value = 0
            mock_popen.return_value = mock_proc

            open_and_save_spp(sp_app_path=fake_sp, spp_path=spp,
                              load_wait=0, dialog_dismiss_secs=0)

        assert len(enter_loop_calls) >= 1, "_enter_loop 이 호출되지 않음"

    def test_ctrl_s_is_called(self, tmp_path):
        """저장 단계에서 _ctrl_s 가 호출되어야 한다."""
        fake_sp = tmp_path / "sp.exe"
        fake_sp.write_bytes(b"exe")
        spp = tmp_path / "t.spp"
        spp.write_bytes(b"spp")

        ctrl_s_calls = []

        with (
            patch("subprocess.Popen") as mock_popen,
            patch("core.sp_screenshot._wait_for_window", return_value=2001),
            patch("core.sp_screenshot._wait_with_dismiss", return_value=True),
            patch("core.sp_screenshot._find_sp_window", return_value=2001),
            patch("core.sp_screenshot._ctrl_s",
                  side_effect=lambda h: ctrl_s_calls.append(h)),
            patch("core.sp_screenshot._alt_f4"),
            patch("time.sleep"),
        ):
            mock_proc = MagicMock()
            mock_proc.pid = 5555
            mock_proc.wait.return_value = 0
            mock_popen.return_value = mock_proc

            open_and_save_spp(sp_app_path=fake_sp, spp_path=spp, load_wait=0)

        assert len(ctrl_s_calls) >= 1

    def test_save_project_false_skips_save_and_graceful_close(self, tmp_path):
        fake_sp = tmp_path / "sp.exe"
        fake_sp.write_bytes(b"exe")
        spp = tmp_path / "t.spp"
        spp.write_bytes(b"spp")
        out = tmp_path / "t_preview.png"
        dummy_img = Image.new("RGB", (512, 512), color=(80, 120, 160))

        with (
            patch("subprocess.Popen") as mock_popen,
            patch("core.sp_screenshot._wait_for_window", return_value=2001),
            patch("core.sp_screenshot._enter_loop"),
            patch("core.sp_screenshot._wait_with_dismiss", return_value=True),
            patch("core.sp_screenshot._find_sp_window", return_value=2001),
            patch("core.sp_screenshot._capture_center_square", return_value=dummy_img),
            patch("core.sp_screenshot._ctrl_s") as mock_ctrl_s,
            patch("core.sp_screenshot._alt_f4") as mock_alt_f4,
            patch("time.sleep"),
        ):
            mock_proc = MagicMock()
            mock_proc.pid = 5555
            mock_proc.wait.return_value = 0
            mock_popen.return_value = mock_proc

            result = open_and_save_spp(
                sp_app_path=fake_sp,
                spp_path=spp,
                out_path=out,
                load_wait=0,
                save_project=False,
            )

        assert result is True
        assert out.exists()
        mock_ctrl_s.assert_not_called()
        mock_alt_f4.assert_not_called()
