"""
core/blend_screenshot.py - Windows Explorer .blend thumbnail extraction.

The public function keeps the old name for compatibility, but it no longer
opens Blender or captures the screen. It asks the Windows Shell thumbnail
provider for the same preview Explorer shows for .blend files.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import time
from pathlib import Path

from PIL import Image, ImageStat


SIIGBF_RESIZETOFIT = 0x00
SIIGBF_BIGGERSIZEOK = 0x01
SIIGBF_THUMBNAILONLY = 0x08

DIB_RGB_COLORS = 0
BI_RGB = 0


class SIZE(ctypes.Structure):
    _fields_ = [
        ("cx", ctypes.c_long),
        ("cy", ctypes.c_long),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    def __init__(
        self,
        data1: int,
        data2: int,
        data3: int,
        data4: tuple[int, int, int, int, int, int, int, int],
    ) -> None:
        super().__init__()
        self.Data1 = data1
        self.Data2 = data2
        self.Data3 = data3
        self.Data4 = (ctypes.c_ubyte * 8)(*data4)


class BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wt.LONG),
        ("bmWidth", wt.LONG),
        ("bmHeight", wt.LONG),
        ("bmWidthBytes", wt.LONG),
        ("bmPlanes", wt.WORD),
        ("bmBitsPixel", wt.WORD),
        ("bmBits", wt.LPVOID),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", wt.LONG),
        ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", wt.DWORD * 3),
    ]


_IID_ISHELL_ITEM_IMAGE_FACTORY = GUID(
    0xBCC18B79,
    0xBA16,
    0x442F,
    (0x80, 0xC4, 0x8A, 0x59, 0xC3, 0x0C, 0x46, 0x3B),
)


def _is_blank_image(img: Image.Image, threshold: float = 235.0) -> bool:
    """Return True for nearly all-white thumbnails."""
    stat = ImageStat.Stat(img.convert("L"))
    return stat.mean[0] >= threshold


def _wait_for_signal(signal_path: Path, timeout: float) -> bool:
    """Compatibility helper kept for older tests and callers."""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        if signal_path.exists():
            return True
        time.sleep(0.5)
    return False


def _check_hresult(hr: int) -> bool:
    return hr >= 0


def _release_com_object(ptr: ctypes.c_void_p | None) -> None:
    if not ptr:
        return
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
    release(ptr)


def _create_shell_image_factory(path: Path) -> ctypes.c_void_p | None:
    shell32 = ctypes.windll.shell32
    shell32.SHCreateItemFromParsingName.argtypes = [
        wt.LPCWSTR,
        ctypes.c_void_p,
        ctypes.POINTER(GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    shell32.SHCreateItemFromParsingName.restype = ctypes.c_long

    factory = ctypes.c_void_p()
    hr = shell32.SHCreateItemFromParsingName(
        str(path.resolve()),
        None,
        ctypes.byref(_IID_ISHELL_ITEM_IMAGE_FACTORY),
        ctypes.byref(factory),
    )
    return factory if _check_hresult(hr) and factory.value else None


def _get_shell_hbitmap(factory: ctypes.c_void_p, resolution: int) -> wt.HBITMAP | None:
    vtbl = ctypes.cast(factory, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    get_image = ctypes.WINFUNCTYPE(
        ctypes.c_long,
        ctypes.c_void_p,
        SIZE,
        ctypes.c_int,
        ctypes.POINTER(wt.HBITMAP),
    )(vtbl[3])

    hbitmap = wt.HBITMAP()
    flags = SIIGBF_THUMBNAILONLY | SIIGBF_BIGGERSIZEOK
    hr = get_image(factory, SIZE(resolution, resolution), flags, ctypes.byref(hbitmap))

    if not _check_hresult(hr) or not hbitmap.value:
        hbitmap = wt.HBITMAP()
        hr = get_image(
            factory,
            SIZE(resolution, resolution),
            SIIGBF_RESIZETOFIT,
            ctypes.byref(hbitmap),
        )

    return hbitmap if _check_hresult(hr) and hbitmap.value else None


def _hbitmap_to_image(hbitmap: wt.HBITMAP) -> Image.Image | None:
    gdi32 = ctypes.windll.gdi32
    user32 = ctypes.windll.user32

    bitmap = BITMAP()
    if not gdi32.GetObjectW(hbitmap, ctypes.sizeof(bitmap), ctypes.byref(bitmap)):
        return None
    if bitmap.bmWidth <= 0 or bitmap.bmHeight <= 0:
        return None

    width = int(bitmap.bmWidth)
    height = abs(int(bitmap.bmHeight))
    stride = width * 4
    buffer_size = stride * height
    pixels = ctypes.create_string_buffer(buffer_size)

    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = width
    bmi.bmiHeader.biHeight = -height
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB
    bmi.bmiHeader.biSizeImage = buffer_size

    hdc = user32.GetDC(None)
    try:
        rows = gdi32.GetDIBits(
            hdc,
            hbitmap,
            0,
            height,
            pixels,
            ctypes.byref(bmi),
            DIB_RGB_COLORS,
        )
    finally:
        user32.ReleaseDC(None, hdc)

    if rows != height:
        return None

    return Image.frombuffer(
        "RGBA",
        (width, height),
        pixels.raw,
        "raw",
        "BGRA",
        0,
        1,
    ).convert("RGB")


def _extract_explorer_thumbnail(blend_path: Path, resolution: int) -> Image.Image | None:
    if sys.platform != "win32":
        return None

    ctypes.windll.ole32.CoInitialize(None)
    factory: ctypes.c_void_p | None = None
    hbitmap: wt.HBITMAP | None = None
    try:
        factory = _create_shell_image_factory(blend_path)
        if not factory:
            return None

        hbitmap = _get_shell_hbitmap(factory, resolution)
        if not hbitmap:
            return None

        return _hbitmap_to_image(hbitmap)
    finally:
        if hbitmap:
            ctypes.windll.gdi32.DeleteObject(hbitmap)
        _release_com_object(factory)
        ctypes.windll.ole32.CoUninitialize()


def capture_blend_thumbnail(
    blend_path: Path,
    output_path: Path,
    blender_exe: Path | None = None,
    resolution: int = 512,
    load_wait: float = 20.0,
    window_timeout: float = 90.0,
) -> bool:
    """
    Save the Windows Explorer thumbnail for a .blend file to output_path.

    blender_exe, load_wait, and window_timeout are accepted for compatibility
    with the previous Blender viewport capture implementation.
    """
    del blender_exe, load_wait, window_timeout

    if not blend_path.exists():
        return False

    try:
        img = _extract_explorer_thumbnail(blend_path, int(resolution))
        if img is None:
            return False

        if img.size != (resolution, resolution):
            img = img.resize((resolution, resolution), Image.LANCZOS)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(output_path))
        return output_path.exists()
    except Exception:
        return False
