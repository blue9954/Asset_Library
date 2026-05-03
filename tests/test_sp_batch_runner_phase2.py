from __future__ import annotations

from datetime import datetime
from pathlib import Path

from core.config import AppConfig
from core.sp_batch_runner import SPBatchRunner, SPBatchSummary, SPFileResult, SPFileStatus
from core.sp_finder import SPToolPaths
from core.sp_scanner import SPPFileInfo


def _info(path: Path) -> SPPFileInfo:
    path.write_bytes(b"SPP")
    return SPPFileInfo(
        spp_path=path,
        thumbnail_path=None,
        hash_path=path.parent / "thumbnail" / f"{path.stem}.spp.sha256",
        textures_dir=None,
        file_size=path.stat().st_size,
        modified_at=datetime.now(),
        hash_changed=True,
        texture_sets=[],
    )


class _AsyncResult:
    def __init__(self, result):
        self._result = result

    def get(self, timeout=None):
        return self._result


class _Pool:
    def __init__(self, processes=1):
        self.processes = processes

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def terminate(self):
        pass

    def apply_async(self, func, args):
        info = func.__globals__["_dict_to_info"](args[0][0])
        return _AsyncResult(SPFileResult(
            info=info,
            status=SPFileStatus.FAILED_RENDER,
            error_msg="phase1 miss",
        ))


def test_phase2_uses_legacy_automation_instead_of_sp_api_exporter(tmp_path, monkeypatch):
    infos = [_info(tmp_path / "a.spp"), _info(tmp_path / "b.spp")]
    sp_app = tmp_path / "Painter.exe"
    sp_app.write_bytes(b"no headless support")

    legacy_calls: list[Path] = []

    def fake_plugin(**kwargs):
        raise AssertionError("SP API/plugin viewport export should not run")

    def fake_legacy(**kwargs):
        legacy_calls.append(kwargs["spp_path"])
        out_path = kwargs["out_path"]
        out_path.parent.mkdir(exist_ok=True)
        out_path.write_bytes(b"PNG")
        return True

    monkeypatch.setattr("core.sp_batch_runner.multiprocessing.Pool", _Pool)
    monkeypatch.setattr("core.sp_batch_runner.find_blender", lambda _path: None)
    monkeypatch.setattr("core.sp_batch_runner.save_hash", lambda _info: None)
    monkeypatch.setattr("core.sp_exporter.export_thumbnails_via_sp_plugin", fake_plugin)
    monkeypatch.setattr("core.sp_exporter.sp_supports_headless", lambda _path: False)
    monkeypatch.setattr("core.sp_screenshot.open_and_save_spp", fake_legacy)

    cfg = AppConfig(
        thumbnail_resolution=128,
        worker_count=1,
        validate_images=False,
        render_timeout=5,
    )
    runner = SPBatchRunner(
        infos=infos,
        sp_paths=SPToolPaths(sp_app=sp_app, sp_python=tmp_path / "python.exe"),
        cfg=cfg,
        changed_only=True,
        capture_wait=1,
    )

    summaries: list[SPBatchSummary] = []
    runner.batch_finished.connect(summaries.append)
    runner.run()

    assert legacy_calls == [infos[0].spp_path, infos[1].spp_path]
    assert summaries[0].success == 2
    assert not list((tmp_path / "thumbnail").glob("*.spapi.tmp.png"))
