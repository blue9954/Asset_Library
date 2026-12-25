"""공통 스캔/워커/CLI/빌드 명세 회귀 테스트."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from core.config import AppConfig
from core.jpg_scanner import scan_jpg_files
from core.thumbnail_worker import ThumbnailStatus, ThumbnailWorker


def _jpg(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 20), (200, 80, 20)).save(path, "JPEG")
    return path


def test_scan_is_case_insensitive_sorted_and_deduplicated(tmp_path):
    for name in ("b.JPG", "a.jpeg", "sub/c.jpg", "venv/skip.jpg"):
        _jpg(tmp_path / name)
    names = [i.jpg_path.name for i in scan_jpg_files(tmp_path)]
    assert names == ["a.jpeg", "b.JPG", "c.jpg"]


def test_jpg_worker_creates_thumbnail_and_hash(tmp_path):
    from core.jpg_batch_runner import JPGThumbnailWorker

    _jpg(tmp_path / "a.jpg")
    infos = scan_jpg_files(tmp_path)
    summaries = []
    worker = JPGThumbnailWorker(infos, AppConfig(thumbnail_resolution=256))
    worker.batch_finished.connect(summaries.append)
    worker.run()

    assert summaries[0].success == 1
    with Image.open(tmp_path / "thumbnail" / "a.jpg_preview.png") as img:
        assert img.size == (256, 256)
        assert img.getpixel((0, 0)) == (40, 40, 40)
    assert infos[0].hash_path.exists()


def test_worker_continues_after_exception(tmp_path):
    _jpg(tmp_path / "a.jpg")
    _jpg(tmp_path / "b.jpg")

    class Flaky(ThumbnailWorker):
        def _generate(self, info, output_path):
            if info.stem == "a":
                raise RuntimeError("boom")
            return None

    summaries = []
    worker = Flaky(scan_jpg_files(tmp_path), AppConfig())
    worker.batch_finished.connect(summaries.append)
    worker.run()

    assert [r.status for r in summaries[0].results] == [ThumbnailStatus.FAILED, ThumbnailStatus.OK]
    assert "boom" in summaries[0].results[0].error_msg


@pytest.mark.parametrize("module, cls", [
    ("core.fbx_batch_runner", "FBXThumbnailWorker"),
    ("core.hip_batch_runner", "HIPThumbnailWorker"),
])
def test_missing_program_fails_every_file(tmp_path, module, cls):
    import importlib

    _jpg(tmp_path / "a.jpg")
    summaries = []
    worker = getattr(importlib.import_module(module), cls)(scan_jpg_files(tmp_path), None, AppConfig())
    worker.batch_finished.connect(summaries.append)
    worker.run()
    assert summaries[0].failed == 1


def test_build_worker_args_matches_process_one(sbs_info, tmp_path):
    """CLI/GUI 가 만드는 인자를 _process_one 이 그대로 해석할 수 있어야 합니다."""
    from core import batch_runner as br

    sd = SimpleNamespace(**{
        k: tmp_path / k for k in ("sbsrender", "sbscooker", "sbsupdater", "sd_packages", "sd_app")
    })
    args = br.build_worker_args([sbs_info], sd, AppConfig(), "2d")[0]
    result = br._process_one(args)   # 실행 파일이 없으므로 컴파일 단계에서 실패
    assert result.info.sbs_path == sbs_info.sbs_path
    assert result.status == br.FileStatus.FAILED_COOK


def test_cli_processes_files(tmp_workspace, monkeypatch, capsys):
    import cli
    from core import batch_runner as br

    exe = tmp_workspace / "sbsrender.exe"
    sd = SimpleNamespace(**{
        k: exe for k in ("sbsrender", "sbscooker", "sbsupdater", "sd_packages", "sd_app")
    }, validate=lambda: [])
    monkeypatch.setattr("core.sd_finder.make_paths_from_dir", lambda _d: sd)
    monkeypatch.setattr(br, "_run_pipeline", lambda info, *_: br.FileResult(info=info, status=br.FileStatus.SUCCESS))

    class InlinePool:
        def __init__(self, processes): ...
        def __enter__(self): return self
        def __exit__(self, *_): ...
        def map(self, fn, items): return [fn(i) for i in items]

    monkeypatch.setattr("multiprocessing.Pool", InlinePool)
    assert cli.main(["--input", str(tmp_workspace), "--sd-path", str(exe)]) == 0
    assert "성공:    2개" in capsys.readouterr().out


def test_blender_finder_picks_newest_version(tmp_path, monkeypatch):
    from core import blender_finder as bf

    monkeypatch.setattr(bf.sys, "platform", "win32")
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path / "x86"))
    for v in ("4.5", "4.10", "5.1"):
        exe = tmp_path / "Blender Foundation" / f"Blender {v}" / bf._EXE
        exe.parent.mkdir(parents=True)
        exe.touch()
    found = [p.parent.name for p in bf._standard_candidates()]
    assert found == ["Blender 5.1", "Blender 4.10", "Blender 4.5"]


def test_spec_bundles_every_external_script():
    root = Path(__file__).parent.parent
    spec = (root / "asset_library_tool.spec").read_text(encoding="utf-8")
    for script in [*root.glob("Blender/*.py"), *root.glob("Houdini/*.py")]:
        assert script.relative_to(root).as_posix() in spec
