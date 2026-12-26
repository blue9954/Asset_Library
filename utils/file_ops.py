"""
utils/file_ops.py — 파일 탐색기 열기, 경로 복사 등 OS 연동 유틸리티
"""
from __future__ import annotations

import stat
import subprocess
import sys
from pathlib import Path

from PySide6.QtGui import QClipboard
from PySide6.QtWidgets import QApplication, QFileDialog, QWidget

from core.cancellation import OperationCancelled, check_cancelled
from core.scanner import iter_paths


def _run_cancellable(command: list[str]) -> None:
    """외부 명령이 끝나기를 기다립니다. 취소되면 명령을 종료합니다."""
    process = subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        while True:
            try:
                process.wait(timeout=0.1)
                return
            except subprocess.TimeoutExpired:
                check_cancelled()
    except OperationCancelled:
        process.kill()
        process.wait()
        raise


def clear_readonly(root: Path) -> int:
    """
    root 하위 모든 파일·폴더(dependencies 포함)의 읽기 전용을 해제하고
    읽기+쓰기 권한을 부여합니다.

    Windows: attrib -R "root\\*" /S /D 로 일괄 처리 후 chmod 로 보완.
    반환값: 처리한 파일 수.
    """
    if sys.platform == "win32":
        # root\* 와일드카드 + /S(하위 재귀) + /D(폴더 포함)
        _run_cancellable(["attrib", "-R", str(root / "*"), "/S", "/D"])

    _RW = stat.S_IREAD | stat.S_IWRITE
    count = 0
    for item in iter_paths(root):         # dependencies 포함, 제외 없음
        try:
            item.chmod(item.stat().st_mode | _RW)
            if item.is_file():
                count += 1
        except OSError:
            pass
    return count


def open_in_explorer(path: Path) -> None:
    """
    파일/폴더를 OS 기본 파일 탐색기에서 엽니다.
    파일이면 해당 파일을 선택한 채로 탐색기를 엽니다.
    """
    if not path.exists():
        path = path.parent

    if sys.platform == "win32":
        if path.is_file():
            subprocess.run(["explorer", "/select,", str(path)], shell=False)
        else:
            subprocess.run(["explorer", str(path)], shell=False)
    elif sys.platform == "darwin":
        subprocess.run(["open", "-R" if path.is_file() else "-", str(path)], shell=False)
    else:
        folder = path.parent if path.is_file() else path
        subprocess.run(["xdg-open", str(folder)], shell=False)


def copy_to_clipboard(text: str) -> None:
    """텍스트를 클립보드에 복사합니다."""
    app = QApplication.instance()
    if app:
        clipboard: QClipboard = app.clipboard()
        clipboard.setText(text)


_NO_NATIVE = QFileDialog.Option.DontUseNativeDialog


def pick_directory(parent: QWidget | None, title: str, start: str = "") -> str:
    """
    폴더 선택 다이얼로그를 엽니다.
    DontUseNativeDialog 로 Windows Python 3.12+ KeyboardInterrupt 버그를 회피합니다.
    선택 취소 시 빈 문자열 반환.
    """
    return QFileDialog.getExistingDirectory(parent, title, start, _NO_NATIVE)


def pick_file(
    parent: QWidget | None,
    title: str,
    filter_: str,
    start: str = "",
) -> str:
    """
    파일 선택 다이얼로그를 엽니다.
    선택 취소 시 빈 문자열 반환.
    """
    path, _ = QFileDialog.getOpenFileName(parent, title, start, filter_, options=_NO_NATIVE)
    return path


def show_file_properties(path: Path) -> None:
    """Windows 탐색기 파일 속성 창을 엽니다."""
    if sys.platform != "win32":
        return
    try:
        import win32com.shell.shell as shell
        # SEE_MASK_INVOKEIDLIST = 0x0C (win32con 에는 없는 shell 전용 상수)
        shell.ShellExecuteEx(
            fMask=0x0C,
            lpVerb="properties",
            lpFile=str(path),
            nShow=5,  # SW_SHOW
        )
    except Exception:
        open_in_explorer(path.parent if path.is_file() else path)


def convert_to_jpg(src_path: Path) -> Path | None:
    """
    이미지 파일을 최고 품질 JPG로 변환합니다.

    - PSD  → psd-tools 합성(전체 해상도) → {stem}.jpg  (같은 폴더)
    - JPG  → EXIF Orientation 보정 후 재인코딩 → {stem}_hq.jpg (같은 폴더)

    quality=95, subsampling=0 (4:4:4, 최고 품질)
    성공 시 출력 경로, 실패 시 None 반환.
    """
    from PIL import Image, ImageOps

    suffix = src_path.suffix.lower()
    try:
        if suffix == ".psd":
            img = None
            try:
                from psd_tools import PSDImage
                psd = PSDImage.open(str(src_path))
                img = psd.composite()
            except Exception:
                pass
            if img is None:
                img = Image.open(str(src_path))
                img.load()
            output_path = src_path.with_suffix(".jpg")
        else:
            img = Image.open(str(src_path))
            img.load()
            img = ImageOps.exif_transpose(img)
            output_path = src_path.with_stem(src_path.stem + "_hq")

        if img is None:
            return None

        img.convert("RGB").save(
            str(output_path), "JPEG",
            quality=95, subsampling=0,
        )
        return output_path
    except Exception:
        return None


def format_size(size_bytes: int) -> str:
    """바이트를 사람이 읽기 좋은 문자열로 변환합니다."""
    for unit in ("B", "KB", "MB", "GB"):
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} TB"
