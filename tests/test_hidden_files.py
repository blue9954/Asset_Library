"""'.'으로 시작하는 파일은 모든 형식의 검색에서 제외된다."""
import pytest

from core.config import AppConfig
from core.scanner import scan_sbsar_files
from ui.asset_modes import MODES

CASES = [(mode, ext) for mode, m in MODES.items() for ext in m.extensions]


@pytest.mark.parametrize("mode, ext", CASES)
def test_dot_files_are_not_scanned(tmp_path, mode, ext):
    folder = tmp_path / ".hidden_folder"   # 폴더 이름의 점은 영향 없음
    folder.mkdir()
    for name in (ext, f"._rock{ext}", f".rock{ext}", f"rock{ext}", f"rock.v2{ext}"):
        (folder / name).write_bytes(b"x")

    names = [i.sbs_path.name for i in MODES[mode].scan(tmp_path, AppConfig(), None)]
    assert sorted(names) == sorted([f"rock{ext}", f"rock.v2{ext}"])


def test_dot_file_keeps_its_sidecars_untouched(tmp_path):
    (tmp_path / "._a.jpg").write_bytes(b"x")
    old = tmp_path / "thumbnail" / "._a.stars"
    old.parent.mkdir()
    old.write_text("3")
    assert MODES["JPG"].scan(tmp_path, AppConfig(), None) == []
    assert old.exists()


def test_dot_sbsar_is_not_scanned(tmp_path):
    for name in (".sbsar", "._a.sbsar", "a.sbsar"):
        (tmp_path / name).write_bytes(b"x")
    assert [p.name for p in scan_sbsar_files(tmp_path)] == ["a.sbsar"]
