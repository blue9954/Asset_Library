"""
sd_export_textures.py — SD --headless --python-script 로 실행되는 SD Python SDK 스크립트

사용법:
  "Adobe Substance 3D Designer.exe" --headless --python-script sd_export_textures.py \
      -- <sbs_path> <output_dir> <stem> <resolution> <result_json>

결과:
  result_json 에 {"exported": ["path1", ...], "error": ""} 형태로 저장
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# usage 문자열 → 채널 이름 매핑 (소문자 키)
_TARGET_USAGES: dict[str, str] = {
    "basecolor":  "BaseColor",
    "basecolour": "BaseColor",
    "diffuse":    "BaseColor",
    "albedo":     "BaseColor",
    "normal":     "Normal",
    "roughness":  "Roughness",
    "metallic":   "Metallic",
    "metalness":  "Metallic",
}


# ──────────────────────────────────────────────────
# 인자 파싱
# ──────────────────────────────────────────────────
def _parse_args() -> tuple[str, Path, str, int, Path]:
    argv = sys.argv
    sep = argv.index("--") + 1 if "--" in argv else 1
    args = argv[sep:]
    if len(args) < 5:
        raise SystemExit(
            f"Usage: sd_export_textures.py -- sbs_path output_dir stem resolution result_json\n"
            f"Got: {args}"
        )
    return (
        args[0],           # sbs_path (str, SD API는 str 요구)
        Path(args[1]),     # output_dir
        args[2],           # stem
        int(args[3]),      # resolution
        Path(args[4]),     # result_json
    )


# ──────────────────────────────────────────────────
# usage 헬퍼
# ──────────────────────────────────────────────────
def _usage_to_channel(usage_str: str) -> str | None:
    u = usage_str.lower().strip()
    # "usage:baseColor" 형태 처리
    if ":" in u:
        u = u.rsplit(":", 1)[-1]
    return _TARGET_USAGES.get(u)


def _get_node_usages(node) -> list[str]:
    """노드 annotation property 에서 usage 문자열 목록을 추출합니다."""
    from sd.api.sdproperty import SDPropertyCategory

    usages: list[str] = []
    try:
        prop = node.getPropertyFromId("usages", SDPropertyCategory.Annotation)
        if prop is None:
            return usages
        val = node.getPropertyValue(prop)
        if val is None:
            return usages
        # SDValueArray: getSize / getItem
        try:
            for i in range(val.getSize()):
                usages.append(str(val.getItem(i)))
        except AttributeError:
            usages.append(str(val))
    except Exception:
        pass
    return usages


def _is_output_node(node) -> bool:
    try:
        return "output" in node.getDefinition().getId().lower()
    except Exception:
        return False


# ──────────────────────────────────────────────────
# 텍스처 저장 헬퍼 (API 버전별 다중 시도)
# ──────────────────────────────────────────────────
def _save_texture_value(tex_value, out_path: Path) -> bool:
    if tex_value is None:
        return False

    # 방법 1: .get().save()
    try:
        texture = tex_value.get()
        if texture is not None:
            texture.save(str(out_path))
            if out_path.exists():
                return True
    except Exception:
        pass

    # 방법 2: SDValueSerializer
    try:
        from sd.api.sdvalueserializer import SDValueSerializer
        SDValueSerializer.sToTextureFile(tex_value, str(out_path), False)
        if out_path.exists():
            return True
    except Exception:
        pass

    # 방법 3: tex_value.save()
    try:
        tex_value.save(str(out_path))
        if out_path.exists():
            return True
    except Exception:
        pass

    return False


def _force_node_outputsize(graph, res_log2: int) -> None:
    """
    그래프 내 모든 노드의 $outputsize를 강제 설정합니다.

    SBS 파일의 출력 노드가 "Absolute size"(절대 크기)로 지정된 경우,
    그래프 레벨 $outputsize 변경만으로는 해상도가 반영되지 않습니다.
    각 노드에 직접 $outputsize를 설정해 1024×1024로 고정합니다.
    """
    from sd.api.sdvalueint2 import SDValueInt2

    size_val = SDValueInt2.sNew([res_log2, res_log2])
    try:
        for node in graph.getNodeList():
            try:
                node.setInputPropertyValueFromId("$outputsize", size_val)
            except Exception:
                pass
    except Exception:
        pass


def _resize_if_oversized(path: Path, resolution: int) -> None:
    """저장된 파일이 resolution×resolution보다 크면 PIL로 리사이즈합니다."""
    try:
        from PIL import Image
        with Image.open(path) as img:
            if img.width > resolution or img.height > resolution:
                resized = img.convert("RGB").resize((resolution, resolution), Image.LANCZOS)
                resized.save(str(path), "PNG")
    except Exception:
        pass


def _compute_and_save(graph, graph_output, out_path: Path) -> bool:
    """그래프 출력을 계산하여 파일로 저장합니다."""
    # 방법 1: graph.compute(graph_output)
    try:
        result = graph.compute(graph_output)
        if _save_texture_value(result, out_path):
            return True
    except Exception:
        pass

    # 방법 2: 출력 노드의 Output property
    try:
        from sd.api.sdproperty import SDPropertyCategory
        node = (graph_output.getNode()
                if hasattr(graph_output, "getNode")
                else None)
        if node is not None:
            props = node.getProperties(SDPropertyCategory.Output)
            for prop in (props or []):
                tex_val = node.getPropertyValue(prop)
                if _save_texture_value(tex_val, out_path):
                    return True
    except Exception:
        pass

    return False


# ──────────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────────
def main() -> None:
    sbs_path_str, output_dir, stem, resolution, result_json = _parse_args()
    output_dir.mkdir(parents=True, exist_ok=True)

    exported: list[str] = []
    error: str = ""

    try:
        import sd
        from sd.api.sbs.sdsbscompgraph import SDSBSCompGraph
        from sd.api.sdvalueint2 import SDValueInt2

        ctx = sd.getContext()
        app = ctx.getSDApplication()
        pkg_mgr = app.getPackageMgr()

        pkg = pkg_mgr.loadUserPackage(sbs_path_str)
        if pkg is None:
            raise RuntimeError(f"패키지 로드 실패: {sbs_path_str}")

        res_log2 = {256: 8, 512: 9, 1024: 10}.get(resolution, 9)

        seen_channels: set[str] = set()

        for resource in pkg.getChildrenResources(isRecursive=False):
            if not isinstance(resource, SDSBSCompGraph):
                continue

            graph: SDSBSCompGraph = resource

            # 해상도 설정 — 그래프 레벨
            try:
                graph.setInputPropertyValueFromId(
                    "$outputsize",
                    SDValueInt2.sNew([res_log2, res_log2]),
                )
            except Exception:
                pass

            # 해상도 설정 — 노드 레벨 강제
            # (Absolute size 오버라이드가 있는 노드는 그래프 설정을 무시하므로 개별 적용)
            _force_node_outputsize(graph, res_log2)

            # 그래프 출력 목록
            try:
                graph_outputs = graph.getGraphOutputs()
            except Exception:
                graph_outputs = []

            # 출력 노드를 순회하며 usage 매칭
            for node in graph.getNodeList():
                if not _is_output_node(node):
                    continue

                usages = _get_node_usages(node)
                channel_name: str | None = None
                for usage in usages:
                    channel_name = _usage_to_channel(usage)
                    if channel_name:
                        break

                if channel_name is None or channel_name in seen_channels:
                    continue

                out_path = output_dir / f"{stem}_{channel_name}.png"

                # 이 노드에 연결된 graph_output 찾기
                saved = False
                node_id = None
                try:
                    node_id = node.getIdentifier()
                except Exception:
                    pass

                for go in graph_outputs:
                    try:
                        go_node = go.getNode() if hasattr(go, "getNode") else None
                        if go_node is None:
                            continue
                        if go_node.getIdentifier() == node_id:
                            saved = _compute_and_save(graph, go, out_path)
                            break
                    except Exception:
                        continue

                # graph_output 매칭 실패 → 노드 Output property 직접 시도
                if not saved:
                    try:
                        from sd.api.sdproperty import SDPropertyCategory
                        props = node.getProperties(SDPropertyCategory.Output)
                        for prop in (props or []):
                            tex_val = node.getPropertyValue(prop)
                            if _save_texture_value(tex_val, out_path):
                                saved = True
                                break
                    except Exception:
                        pass

                if saved:
                    # 절대 크기 노드가 더 큰 해상도로 렌더된 경우 사후 보정
                    _resize_if_oversized(out_path, resolution)
                    seen_channels.add(channel_name)
                    exported.append(str(out_path))

        try:
            pkg_mgr.unloadUserPackage(pkg)
        except Exception:
            pass

    except Exception as exc:
        error = str(exc)

    result_json.write_text(
        json.dumps({"exported": exported, "error": error}, ensure_ascii=False),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
