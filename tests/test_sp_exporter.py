"""
tests/test_sp_exporter.py — sp_exporter 단위 테스트

검증 항목:
  - sp_supports_headless: 바이너리 탐색 정확성
  - _write_task / _read_results: JSON 직렬화 일관성
  - 플러그인 스크립트 문법 유효성
  - SP 없을 때의 안전한 폴백
  - 다이얼로그 자동 수락 로직
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from core.sp_exporter import (
    _PLUGIN_SCRIPT_TEMPLATE,
    _read_results,
    _write_task,
    export_thumbnails_via_sp_headless,
    export_thumbnails_via_sp_plugin,
    sp_supports_headless,
)


# ── sp_supports_headless ──────────────────────────────────────────────────────

class TestSpSupportsHeadless:
    def test_nonexistent_file_returns_false(self, tmp_path):
        assert not sp_supports_headless(tmp_path / "no_such.exe")

    def test_binary_without_flag_returns_false(self, tmp_path):
        f = tmp_path / "sp.exe"
        f.write_bytes(b"some binary content without the magic string")
        assert not sp_supports_headless(f)

    def test_binary_with_flag_returns_true(self, tmp_path):
        f = tmp_path / "sp.exe"
        f.write_bytes(b"options: --mesh --headless --help")
        assert sp_supports_headless(f)

    def test_flag_at_chunk_boundary(self, tmp_path):
        """청크 경계에 걸쳐 있는 --headless 도 감지해야 한다."""
        f = tmp_path / "sp.exe"
        # 1MB 청크 경계에 정확히 걸치도록 배치
        chunk = 1024 * 1024
        needle = b"--headless"
        # 청크 경계 직전에 절반, 직후에 절반
        split = 4
        prefix = b"x" * (chunk - split)
        data   = prefix + needle[:split] + needle[split:] + b"x" * 100
        f.write_bytes(data)
        assert sp_supports_headless(f)

    def test_empty_file_returns_false(self, tmp_path):
        f = tmp_path / "sp.exe"
        f.write_bytes(b"")
        assert not sp_supports_headless(f)


# ── _write_task / _read_results ───────────────────────────────────────────────

class TestTaskIO:
    def test_write_task_creates_json(self, tmp_path, monkeypatch):
        monkeypatch.setattr("core.sp_exporter.tempfile.gettempdir", lambda: str(tmp_path))
        tasks = [{"spp_path": "/a/b.spp", "out_path": "/a/b_preview.png"}]
        task_file, results_file = _write_task(tasks, 512)

        assert task_file.exists()
        data = json.loads(task_file.read_text(encoding="utf-8"))
        assert data["size"] == 512
        assert data["files"] == tasks

    def test_write_task_clears_old_results(self, tmp_path, monkeypatch):
        monkeypatch.setattr("core.sp_exporter.tempfile.gettempdir", lambda: str(tmp_path))
        task_file, results_file = _write_task([], 256)
        results_file.write_text("stale", encoding="utf-8")

        _write_task([], 256)
        assert not results_file.exists()

    def test_read_results_missing_file(self, tmp_path):
        assert _read_results(tmp_path / "no_results.json") == {}

    def test_read_results_corrupt_json(self, tmp_path):
        f = tmp_path / "results.json"
        f.write_text("not valid json", encoding="utf-8")
        assert _read_results(f) == {}

    def test_read_results_success_items(self, tmp_path):
        """성공 항목 중 out_path 파일이 실제 존재하는 것만 반환해야 한다."""
        out = tmp_path / "mat_preview.png"
        out.write_bytes(b"PNG_DATA")

        results_file = tmp_path / "results.json"
        results_file.write_text(json.dumps([
            {"spp_path": "/a/mat.spp", "success": True, "out_path": str(out)},
        ]), encoding="utf-8")

        mapping = _read_results(results_file)
        assert "/a/mat.spp" in mapping
        assert mapping["/a/mat.spp"] == out

    def test_read_results_missing_output_file(self, tmp_path):
        """out_path 파일이 없으면 결과에 포함되지 않아야 한다."""
        results_file = tmp_path / "results.json"
        results_file.write_text(json.dumps([
            {"spp_path": "/a/mat.spp", "success": True, "out_path": "/nonexistent/x.png"},
        ]), encoding="utf-8")
        assert _read_results(results_file) == {}

    def test_read_results_failed_items_excluded(self, tmp_path):
        """success=False 항목은 결과에서 제외해야 한다."""
        results_file = tmp_path / "results.json"
        results_file.write_text(json.dumps([
            {"spp_path": "/a/mat.spp", "success": False, "error": "some error"},
        ]), encoding="utf-8")
        assert _read_results(results_file) == {}

    def test_read_results_mixed(self, tmp_path):
        """성공 + 실패 혼재 시 성공 항목만 반환."""
        out = tmp_path / "ok_preview.png"
        out.write_bytes(b"PNG_DATA")

        results_file = tmp_path / "results.json"
        results_file.write_text(json.dumps([
            {"spp_path": "/ok.spp",   "success": True,  "out_path": str(out)},
            {"spp_path": "/fail.spp", "success": False, "error": "err"},
        ]), encoding="utf-8")

        mapping = _read_results(results_file)
        assert "/ok.spp" in mapping
        assert "/fail.spp" not in mapping


# ── 플러그인 스크립트 문법 유효성 ────────────────────────────────────────────

class TestPluginScriptSyntax:
    def _generate_script(self) -> str:
        return _PLUGIN_SCRIPT_TEMPLATE.format(
            task_file        = r"C:\\tmp\\task.json",
            results_file     = r"C:\\tmp\\results.json",
            plugin_file      = r"C:\\tmp\\plugin.py",
            loaded_file      = r"C:\\tmp\\loaded.flag",
            capture_delay_ms = 8000,
        )

    def test_plugin_script_is_valid_python(self):
        """생성된 플러그인 스크립트가 문법 오류 없이 파싱되어야 한다."""
        script = self._generate_script()
        try:
            ast.parse(script)
        except SyntaxError as exc:
            pytest.fail(f"플러그인 스크립트 문법 오류: {exc}")

    def test_plugin_script_contains_start_plugin(self):
        script = self._generate_script()
        assert "def start_plugin():" in script

    def test_plugin_script_contains_close_plugin(self):
        script = self._generate_script()
        assert "def close_plugin():" in script

    def test_plugin_script_contains_dismiss_logic(self):
        """다이얼로그 자동 수락 로직이 포함되어야 한다."""
        script = self._generate_script()
        assert "_dismiss_dialogs" in script
        assert "QDialog" in script
        assert "QPushButton" in script

    def test_plugin_script_contains_project_opened(self):
        """ProjectOpened 이벤트 연결이 포함되어야 한다."""
        script = self._generate_script()
        assert "ProjectOpened" in script

    def test_plugin_script_contains_loaded_file(self):
        """플러그인 로딩 진단 파일 경로가 포함되어야 한다."""
        script = self._generate_script()
        assert "_LOADED_FILE" in script
        assert "loaded_file" in script.lower()

    def test_plugin_script_contains_safe_quit(self):
        """에러 안전 종료 함수가 포함되어야 한다."""
        script = self._generate_script()
        assert "_safe_quit" in script

    def test_plugin_script_contains_capture_delay(self):
        """캡처 지연 값이 스크립트에 삽입되어야 한다."""
        script = self._generate_script()
        assert "8000" in script

    def test_plugin_script_with_different_delay(self):
        script = _PLUGIN_SCRIPT_TEMPLATE.format(
            task_file        = r"C:\\tmp\\task.json",
            results_file     = r"C:\\tmp\\results.json",
            plugin_file      = r"C:\\tmp\\plugin.py",
            loaded_file      = r"C:\\tmp\\loaded.flag",
            capture_delay_ms = 12000,
        )
        assert "12000" in script
        ast.parse(script)  # 문법 유효성


# ── SP 없을 때의 안전한 폴백 ─────────────────────────────────────────────────

class TestFallbackBehavior:
    def test_headless_no_sp_returns_empty(self, tmp_path):
        result = export_thumbnails_via_sp_headless(
            sp_app_path = tmp_path / "nonexistent_sp.exe",
            tasks       = [{"spp_path": "/a.spp", "out_path": "/a_p.png"}],
        )
        assert result == {}

    def test_headless_empty_tasks_returns_empty(self, tmp_path):
        result = export_thumbnails_via_sp_headless(
            sp_app_path = tmp_path / "sp.exe",
            tasks       = [],
        )
        assert result == {}

    def test_plugin_no_sp_returns_empty(self, tmp_path):
        result = export_thumbnails_via_sp_plugin(
            sp_app_path = tmp_path / "nonexistent_sp.exe",
            tasks       = [{"spp_path": "/a.spp", "out_path": "/a_p.png"}],
        )
        assert result == {}

    def test_plugin_empty_tasks_returns_empty(self, tmp_path):
        result = export_thumbnails_via_sp_plugin(
            sp_app_path = tmp_path / "sp.exe",
            tasks       = [],
        )
        assert result == {}

    def test_plugin_no_sp_dir_creates_temp(self, tmp_path):
        """tasks 와 sp_app_path 모두 없으면 빈 딕셔너리를 반환해야 한다."""
        result = export_thumbnails_via_sp_plugin(
            sp_app_path = tmp_path / "no_sp.exe",
            tasks       = [],
        )
        assert result == {}


# ── 플러그인 파일 생명 주기 ──────────────────────────────────────────────────

class TestPluginLifecycle:
    def test_plugin_file_cleaned_up_when_sp_missing(self, tmp_path, monkeypatch):
        """SP 실행 파일이 없어도 플러그인 파일 생성 시도 자체는 하지 않아야 한다."""
        result = export_thumbnails_via_sp_plugin(
            sp_app_path = tmp_path / "no_sp.exe",
            tasks       = [{"spp_path": str(tmp_path / "a.spp"),
                            "out_path": str(tmp_path / "a_p.png")}],
        )
        # sp가 없으면 {} 반환, 플러그인 파일 잔류 없음
        assert result == {}

    def test_plugin_file_written_and_cleaned_when_sp_not_executable(
        self, tmp_path, monkeypatch
    ):
        """
        SP 파일이 존재하지만 실행 불가(빈 파일) → OSError/timeout 발생 →
        finally 블록에서 플러그인 파일이 정리되어야 한다.
        플러그인은 임시 폴더(tempfile.gettempdir())에 생성된다.
        """
        import tempfile
        fake_sp = tmp_path / "sp.exe"
        fake_sp.write_bytes(b"")  # 실행 불가

        # tempfile.gettempdir() 를 tmp_path 로 패치해 플러그인 위치를 확정
        monkeypatch.setattr("core.sp_exporter.tempfile.gettempdir",
                            lambda: str(tmp_path))

        result = export_thumbnails_via_sp_plugin(
            sp_app_path = fake_sp,
            tasks       = [{"spp_path": str(tmp_path / "a.spp"),
                            "out_path": str(tmp_path / "a_p.png")}],
            timeout     = 2,
        )

        assert result == {}
        # 플러그인 파일이 정리(삭제)되어 있어야 한다
        plugin_file = tmp_path / "sd_sp_plugins" / "sd_library_thumb_generator.py"
        assert not plugin_file.exists()
