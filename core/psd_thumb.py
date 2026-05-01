"""
core/psd_thumb.py — PSD 파일에서 썸네일 추출 (3단계 폴백 + Contain 스케일링)

추출 우선순위:
  1. PSD 헤더 내 JFIF 임베디드 썸네일 (ImageResourceID 0x0409 / 0x040C)
  2. psd-tools 라이브러리 합성 (설치된 경우)
  3. Pillow 직접 오픈 (merged composite)
"""
from __future__ import annotations

import struct
from io import BytesIO
from pathlib import Path


def _extract_embedded_thumb(psd_path: Path):
    """
    PSD 이미지 리소스 섹션에서 JFIF/JPEG 임베디드 썸네일을 추출합니다.
    성공 시 PIL.Image (RGBA), 실패 시 None 반환.

    PSD ImageResource 0x0409 헤더 구조 (28 bytes):
      format(4) + width(4) + height(4) + widthBytes(4)
      + totalSize(4) + compressedSize(4) + bitsPerPixel(2) + planes(2)
    이후 JFIF 데이터.
    """
    try:
        from PIL import Image

        with psd_path.open("rb") as f:
            # PSD 파일 헤더 검증 (26 bytes)
            header = f.read(26)
            if len(header) < 26 or header[:4] != b"8BPS":
                return None

            # Color Mode Data 섹션 건너뜀
            (color_mode_len,) = struct.unpack(">I", f.read(4))
            f.seek(color_mode_len, 1)

            # Image Resources 섹션 순회
            (res_len,) = struct.unpack(">I", f.read(4))
            res_end = f.tell() + res_len

            while f.tell() < res_end:
                raw = f.read(4)
                if len(raw) < 4:
                    break
                if raw != b"8BIM":
                    break

                (res_id,) = struct.unpack(">H", f.read(2))

                # Pascal string (패딩 포함 짝수 바이트)
                name_len = ord(f.read(1))
                # name_len=0이면 1바이트 패딩, name_len>0이면 name_len+1 (홀수이면 +1 패딩)
                skip = name_len if name_len % 2 == 1 else name_len + 1
                f.seek(skip, 1)

                (data_len,) = struct.unpack(">I", f.read(4))
                data_start = f.tell()
                padded_len = data_len + (data_len % 2)  # even padding

                if res_id in (0x0409, 0x040C):
                    data = f.read(data_len)
                    # 0x0409: 28바이트 헤더 + JFIF
                    # 0x040C: JPEG 데이터 직접
                    jpeg_data = data[28:] if res_id == 0x0409 and len(data) > 28 else data
                    try:
                        img = Image.open(BytesIO(jpeg_data))
                        img.load()
                        return img.convert("RGBA")
                    except Exception:
                        pass

                f.seek(data_start + padded_len)

    except Exception:
        pass
    return None


def _render_with_psd_tools(psd_path: Path):
    """
    psd-tools 라이브러리로 PSD를 합성하여 PIL.Image (RGBA)를 반환합니다.
    psd-tools 미설치 또는 합성 실패 시 None 반환.
    """
    try:
        from psd_tools import PSDImage
        from PIL import Image

        psd = PSDImage.open(str(psd_path))
        img = psd.composite()
        if img is None:
            return None
        if not isinstance(img, Image.Image):
            return None
        return img.convert("RGBA")
    except ImportError:
        pass
    except Exception:
        pass
    return None


def _open_with_pillow(psd_path: Path):
    """Pillow로 PSD merged composite를 읽습니다. 실패 시 None 반환."""
    try:
        from PIL import Image
        img = Image.open(str(psd_path))
        img.load()
        return img.convert("RGBA")
    except Exception:
        pass
    return None


def _make_contain_thumb(img, size: int):
    """
    Contain 스케일링: 가장 긴 변이 size px에 맞도록 축소 후
    다크 그레이(#282828) 정사각형 캔버스 중앙에 배치합니다.
    원본 비율이 유지되며 여백은 배경색으로 채워집니다.
    """
    from PIL import Image

    w, h = img.size
    if max(w, h) == 0:
        return Image.new("RGBA", (size, size), (40, 40, 40, 255))

    scale = size / max(w, h)
    new_w = max(1, round(w * scale))
    new_h = max(1, round(h * scale))
    resized = img.resize((new_w, new_h), Image.LANCZOS)

    canvas = Image.new("RGBA", (size, size), (40, 40, 40, 255))
    x = (size - new_w) // 2
    y = (size - new_h) // 2
    # RGBA 이미지는 알파 채널을 마스크로 사용
    mask = resized if resized.mode == "RGBA" else None
    canvas.paste(resized, (x, y), mask)
    return canvas


def generate_thumbnail(psd_path: Path, output_path: Path, size: int = 512) -> bool:
    """
    PSD 파일에서 썸네일을 생성하고 output_path 에 PNG로 저장합니다.

    3단계 추출 전략:
      1. PSD 헤더 내 JFIF 임베디드 썸네일
      2. psd-tools 라이브러리 합성
      3. Pillow 직접 오픈

    Returns
    -------
    bool
        성공 시 True, 실패 시 False
    """
    img = _extract_embedded_thumb(psd_path)
    if img is None:
        img = _render_with_psd_tools(psd_path)
    if img is None:
        img = _open_with_pillow(psd_path)
    if img is None:
        return False

    try:
        result = _make_contain_thumb(img, size)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        result.convert("RGB").save(str(output_path), "PNG")
        return True
    except Exception:
        return False
