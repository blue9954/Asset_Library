from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image

from core import fbx_thumb


def test_headless_thumbnail_uses_background_blender(tmp_path, monkeypatch):
    blender = tmp_path / "blender.exe"
    fbx = tmp_path / "asset.fbx"
    out = tmp_path / "thumbnail" / "asset_preview.png"
    blender.write_text("", encoding="utf-8")
    fbx.write_text("", encoding="utf-8")

    seen: dict[str, object] = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["kwargs"] = kwargs
        tmp_output = Path(cmd[-2])
        Image.new("RGB", (16, 16), (20, 30, 40)).save(tmp_output)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(fbx_thumb.subprocess, "run", fake_run)

    ok = fbx_thumb._generate_thumbnail_headless(
        fbx_path=fbx,
        output_path=out,
        blender_exe=blender,
        resolution=256,
        timeout=12,
    )

    assert ok
    assert out.exists()
    cmd = seen["cmd"]
    assert cmd[:5] == [
        str(blender),
        "--background",
        "--factory-startup",
        "--python",
        str(fbx_thumb._RENDER_SCRIPT_PATH),
    ]
    assert cmd[-3:] == [str(fbx), str(out.with_name(".asset_preview.tmp.png")), "256"]
    assert seen["kwargs"]["shell"] is False


def test_generate_thumbnail_does_not_use_headless_path(tmp_path, monkeypatch):
    blender = tmp_path / "blender.exe"
    fbx = tmp_path / "asset.fbx"
    out = tmp_path / "asset_preview.png"
    blender.write_text("", encoding="utf-8")
    fbx.write_text("", encoding="utf-8")

    monkeypatch.setattr(fbx_thumb, "_generate_thumbnail_headless",
                        lambda **_: (_ for _ in ()).throw(AssertionError("headless path should not run")))
    monkeypatch.setattr(fbx_thumb.sys, "platform", "linux")

    assert not fbx_thumb.generate_thumbnail(fbx, out, blender, resolution=128)


def test_generate_thumbnail_frames_all_immediately_after_import(tmp_path, monkeypatch):
    blender = tmp_path / "blender.exe"
    fbx = tmp_path / "asset.fbx"
    out = tmp_path / "asset_preview.png"
    blender.write_text("", encoding="utf-8")
    fbx.write_text("", encoding="utf-8")

    class FakeProc:
        pid = 4321

    events: list[str] = []
    signal_path = tmp_path / "fbx_ready_4321.signal"

    def fake_wait_for_signal(path, timeout):
        path.write_text("OK", encoding="utf-8")
        events.append("imported")
        return True

    def fake_send_home():
        events.append("home")

    def fake_capture(hwnd, resolution):
        events.append("capture")
        assert events[-2] == "home"
        return Image.new("RGB", (resolution, resolution), (20, 30, 40))

    monkeypatch.setattr(fbx_thumb.sys, "platform", "win32")
    monkeypatch.setattr(fbx_thumb.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(fbx_thumb.subprocess, "Popen", lambda *_, **__: FakeProc())
    monkeypatch.setattr(fbx_thumb, "_wait_for_window", lambda pid, timeout: 1001)
    monkeypatch.setattr(fbx_thumb, "_find_blender_window", lambda pid: 1001)
    monkeypatch.setattr(fbx_thumb, "_send_esc", lambda count: None)
    monkeypatch.setattr(fbx_thumb, "_wait_for_signal", fake_wait_for_signal)
    monkeypatch.setattr(fbx_thumb, "_viewport_center", lambda hwnd: (10, 20))
    monkeypatch.setattr(fbx_thumb, "_mouse_move_click", lambda x, y: events.append("click"))
    monkeypatch.setattr(fbx_thumb, "_send_home", fake_send_home)
    monkeypatch.setattr(fbx_thumb, "_capture_viewport", fake_capture)
    monkeypatch.setattr(fbx_thumb, "_kill_proc", lambda proc: None)
    monkeypatch.setattr(fbx_thumb.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(fbx_thumb._user32, "ShowWindow", lambda *args: None)
    monkeypatch.setattr(fbx_thumb._user32, "SetForegroundWindow", lambda *args: None)

    assert fbx_thumb.generate_thumbnail(fbx, out, blender, resolution=128, load_wait=99)
    assert out.exists()
    assert events == ["imported", "click", "home", "capture"]
    assert not signal_path.exists()
