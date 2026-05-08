"""
cli.py — SD Library Tool CLI 헤드리스 모드

렌더팜, CI/CD 파이프라인, 자동화 스크립트 연동용.

사용 예:
  python cli.py --input D:/Assets --sd-path "C:/Program Files/Adobe/.../sbsrender.exe"
  python cli.py --input D:/Assets --force-all --workers 8
"""
import argparse
import sys
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="sd_library_cli",
        description="SD Library Tool - CLI 배치 렌더링",
    )
    p.add_argument("--input",       required=True,  help="탐색할 루트 폴더 경로")
    p.add_argument("--sd-path",     default="",     help="sbsrender.exe 경로 (생략 시 자동 탐색)")
    p.add_argument("--sbsar-output",default="",     help="SBSAR 출력 폴더 (생략 시 SBS 파일 폴더)")
    p.add_argument("--resolution",  type=int, default=512, choices=[256, 512, 1024])
    p.add_argument("--tessellation",type=int, default=4)
    p.add_argument("--exposure",    type=float, default=0.0)
    p.add_argument("--workers",     type=int, default=0, help="병렬 워커 수 (0 = CPU 코어수 x 50%%)")
    p.add_argument("--force-all",   action="store_true", help="해시 무관 전체 재렌더링")
    p.add_argument("--no-validate", action="store_true", help="불량 이미지 제거 비활성화")
    return p


def main(argv: list[str] | None = None) -> int:
    import multiprocessing
    multiprocessing.freeze_support()

    parser = build_parser()
    args   = parser.parse_args(argv)

    root = Path(args.input)
    if not root.exists():
        print(f"[ERROR] 폴더 없음: {root}", file=sys.stderr)
        return 1

    # SD 경로 탐색
    from core.sd_finder import find_sd_paths, make_paths_from_dir
    if args.sd_path:
        sd_paths = make_paths_from_dir(Path(args.sd_path).parent)
    else:
        sd_paths = find_sd_paths()

    if not sd_paths:
        print("[ERROR] Substance Designer를 찾을 수 없습니다. --sd-path 를 지정하세요.", file=sys.stderr)
        return 1

    missing = sd_paths.validate()
    if missing:
        print("[ERROR] SD 도구 파일 없음:", file=sys.stderr)
        for m in missing:
            print(f"  {m}", file=sys.stderr)
        return 1

    # 설정 구성
    from core.config import AppConfig
    cfg = AppConfig(
        sd_install_path       = str(sd_paths.sbsrender.parent),
        sbsar_output_mode     = "custom" if args.sbsar_output else "same_as_sbs",
        sbsar_custom_output   = args.sbsar_output,
        thumbnail_resolution  = args.resolution,
        tessellation          = args.tessellation,
        exposure              = args.exposure,
        worker_count          = args.workers,
        changed_only          = not args.force_all,
        validate_images       = not args.no_validate,
    )

    # 파일 스캔
    from core.scanner import scan_sbs_files
    from core.hasher import update_changed_flags
    infos = scan_sbs_files(root)
    infos = update_changed_flags(infos)

    targets = [i for i in infos if not cfg.changed_only or i.hash_changed]
    print(f"[INFO] 총 {len(infos)}개 SBS 발견, 처리 대상: {len(targets)}개")
    if not targets:
        print("[INFO] 변경된 파일 없음. --force-all 로 전체 재렌더링 가능.")
        return 0

    # 배치 처리 (CLI = 단순 순차 처리, 진행 상황 콘솔 출력)
    import time
    from core.batch_runner import _process_one, FileStatus

    sd_dict = {
        "sbsrender":   str(sd_paths.sbsrender),
        "sbscooker":   str(sd_paths.sbscooker),
        "sbsupdater":  str(sd_paths.sbsupdater),
        "sd_packages": str(sd_paths.sd_packages),
    }
    cfg_dict = cfg.to_dict()

    from core.batch_runner import BatchSummary, FileResult
    summary = BatchSummary(total=len(infos), skipped=len(infos) - len(targets))
    t0 = time.monotonic()

    import multiprocessing as mp
    worker_count = cfg.worker_count or max(1, __import__("os").cpu_count() // 2)

    def _to_dict(info):
        return {
            "sbs_path":       str(info.sbs_path),
            "sbsar_path":     str(info.sbsar_path) if info.sbsar_path else None,
            "thumbnail_path": str(info.thumbnail_path) if info.thumbnail_path else None,
            "hash_path":      str(info.hash_path),
            "file_size":      info.file_size,
            "modified_at":    info.modified_at.isoformat(),
            "hash_changed":   info.hash_changed,
        }

    args_list = [(_to_dict(info), sd_dict, cfg_dict) for info in targets]

    with mp.Pool(processes=min(worker_count, len(targets))) as pool:
        results = pool.map(_process_one, args_list)

    for i, result in enumerate(results, 1):
        icon = "✓" if result.is_success else "✗"
        print(f"[{i}/{len(targets)}] {icon} [{result.tag}] {result.info.sbs_path.name}")
        if result.error_msg:
            print(f"    → {result.error_msg}")
        summary.results.append(result)
        if result.status == FileStatus.SUCCESS:
            summary.success += 1
        elif result.status == FileStatus.BLANK_REMOVED:
            summary.blank_removed += 1
        else:
            summary.failed += 1

    summary.elapsed_seconds = time.monotonic() - t0

    # 리포트 저장
    from utils.report import save_failed_txt, save_report_json
    failed_txt  = save_failed_txt(summary, root)
    report_json = save_report_json(summary, root)

    print("\n── 완료 ──────────────────────────────")
    print(f"성공:    {summary.success}개")
    print(f"실패:    {summary.failed}개")
    print(f"불량:    {summary.blank_removed}개")
    print(f"건너뜀:  {summary.skipped}개")
    print(f"소요:    {summary.elapsed_seconds:.1f}초")
    if failed_txt:
        print(f"실패 목록: {failed_txt}")
    print(f"리포트:  {report_json}")

    return 0 if summary.failed == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
