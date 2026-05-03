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


def test_generate_thumbnail_prefers_headless_path(tmp_path, monkeypatch):
    blender = tmp_path / "blender.exe"
    fbx = tmp_path / "asset.fbx"
    out = tmp_path / "asset_preview.png"
    blender.write_text("", encoding="utf-8")
    fbx.write_text("", encoding="utf-8")

    calls = []

    def fake_headless(**kwargs):
        calls.append(kwargs)
        out.write_bytes(b"PNG")
        return True

    monkeypatch.setattr(fbx_thumb, "_generate_thumbnail_headless", fake_headless)
    monkeypatch.setattr(fbx_thumb.sys, "platform", "linux")

    assert fbx_thumb.generate_thumbnail(fbx, out, blender, resolution=128)
    assert calls and calls[0]["resolution"] == 128
