from pathlib import Path
from unittest.mock import ANY, Mock, patch

from PIL import Image


def test_generate_thumbnail_caps_missing_signal_wait_to_load_wait(tmp_path):
    from core import hip_thumb

    hip = tmp_path / "asset.hip"
    exe = tmp_path / "houdini.exe"
    out = tmp_path / "thumbnail" / "asset_preview.png"
    hip.write_text("hip", encoding="utf-8")
    exe.write_text("exe", encoding="utf-8")

    proc = Mock()
    proc.pid = 1234
    proc.poll.return_value = None

    sleep_calls: list[float] = []

    with patch.object(hip_thumb, "_SCRIPT_PATH", tmp_path / "script.py"), \
            patch.object(Path, "exists", return_value=True), \
            patch("subprocess.Popen", return_value=proc), \
            patch.object(hip_thumb, "_wait_for_window", return_value=100), \
            patch.object(hip_thumb, "_wait_for_signal", return_value=False) as wait_signal, \
            patch.object(hip_thumb, "_find_houdini_window", return_value=100), \
            patch.object(hip_thumb, "_window_center", return_value=(500, 500)), \
            patch.object(hip_thumb, "_capture_pane", return_value=Image.new("RGB", (16, 16))), \
            patch.object(hip_thumb, "_send_esc"), \
            patch.object(hip_thumb, "_send_ctrl_b"), \
            patch.object(hip_thumb, "_kill_proc"), \
            patch.object(hip_thumb, "_user32") as user32, \
            patch("time.sleep", side_effect=lambda seconds: sleep_calls.append(seconds)):
        user32.SetForegroundWindow.return_value = True

        assert hip_thumb.generate_thumbnail(
            hip_path=hip,
            output_path=out,
            houdini_exe=exe,
            load_wait=3.0,
            window_timeout=90.0,
        )

    wait_signal.assert_called_once_with(ANY, timeout=3.0)
    assert 3.0 not in sleep_calls
