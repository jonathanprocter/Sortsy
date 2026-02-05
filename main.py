#!/usr/bin/env python3
"""Sortsy — CLI file organization utility.

Usage:
    sortsy scan [SOURCE...]           Scan and report files
    sortsy analyze [SOURCE...]        Scan + analyze metadata
    sortsy organize [SOURCE...]       Full pipeline: scan → classify → analyze → dedup → move
    sortsy duplicates [SOURCE...]     Find duplicates only
    sortsy undo [--all | -n N]        Reverse last N moves
    sortsy config                     Print effective configuration
"""

import argparse
import csv
import io
import json
import sys
from pathlib import Path

from config_loader import load_config
from document_analyzer import DocumentAnalyzer
from duplicate_checker import DuplicateChecker
from file_scanner import FileScanner
from image_analyzer import ImageAnalyzer
from logger_setup import get_logger, setup_logging
from models import AnalysisDepth, FileCategory, FileInfo, ScanResult
from mover import FileMover
from renamer import FileRenamer
from type_detector import TypeDetector
from undo_log import UndoLog
from video_analyzer import VideoAnalyzer


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sortsy",
        description="Sortsy — smart file organization utility",
    )
    parser.add_argument("--config", metavar="PATH", help="Path to config YAML file")
    parser.add_argument("--dry-run", action="store_true", help="Preview actions without moving files")
    parser.add_argument("--verbose", "-v", action="store_true", help="Enable debug output")
    parser.add_argument("--quiet", "-q", action="store_true", help="Suppress all output except errors")
    parser.add_argument("--output", "-o", choices=["text", "json", "csv"], default="text",
                        help="Output format (default: text)")

    sub = parser.add_subparsers(dest="command")

    # Shared parent for subcommands that take sources + common flags
    source_parent = argparse.ArgumentParser(add_help=False)
    source_parent.add_argument("sources", nargs="*", help="Source directories to scan")
    source_parent.add_argument("--dry-run", action="store_true", dest="sub_dry_run",
                               help="Preview actions without moving files")
    source_parent.add_argument("--output", "-o", choices=["text", "json", "csv"],
                               default=None, dest="sub_output",
                               help="Output format (default: text)")

    # scan
    sub.add_parser("scan", help="Scan and report files", parents=[source_parent])

    # analyze
    sub.add_parser("analyze", help="Scan and analyze file metadata", parents=[source_parent])

    # organize
    sub.add_parser("organize", help="Full pipeline: scan, classify, analyze, dedup, move",
                   parents=[source_parent])

    # duplicates
    sub.add_parser("duplicates", help="Find duplicate files", parents=[source_parent])

    # undo
    p_undo = sub.add_parser("undo", help="Reverse previous moves")
    p_undo.add_argument("--all", action="store_true", help="Undo all recorded moves")
    p_undo.add_argument("--dry-run", action="store_true", dest="sub_dry_run",
                        help="Preview undo without moving files")
    p_undo.add_argument("-n", type=int, default=0, help="Number of moves to undo (0 = last session)")
    p_undo.add_argument("--output", "-o", choices=["text", "json", "csv"],
                        default=None, dest="sub_output", help="Output format")

    # config
    p_cfg = sub.add_parser("config", help="Print effective configuration")
    p_cfg.add_argument("--output", "-o", choices=["text", "json", "csv"],
                       default=None, dest="sub_output", help="Output format")

    return parser


def get_sources(args, config: dict) -> list[str]:
    """Resolve source directories from args or config."""
    if hasattr(args, "sources") and args.sources:
        return args.sources
    return config.get("sources", [])


# ── Pipeline stages ──────────────────────────────────────────

def stage_scan(config: dict, sources: list[str]) -> ScanResult:
    """Stage 1: Scan source directories."""
    scanner = FileScanner(config)
    return scanner.scan(sources)


def stage_classify(config: dict, files: list[FileInfo]) -> list[FileInfo]:
    """Stage 2: Classify files by type."""
    detector = TypeDetector(config)
    return detector.classify_all(files)


def stage_analyze(config: dict, files: list[FileInfo]) -> list[FileInfo]:
    """Stage 3: Analyze file metadata based on depth setting."""
    depth_str = config.get("analysis_depth", "standard")
    try:
        depth = AnalysisDepth(depth_str)
    except ValueError:
        depth = AnalysisDepth.STANDARD

    if depth == AnalysisDepth.NONE:
        return files

    doc_analyzer = DocumentAnalyzer()
    img_analyzer = ImageAnalyzer()
    vid_analyzer = VideoAnalyzer()

    log = get_logger("pipeline")
    log.info("Analyzing %d files (depth=%s)", len(files), depth.value)

    for f in files:
        if f.category == FileCategory.DOCUMENTS:
            doc_analyzer.analyze(f)
        elif f.category == FileCategory.IMAGES:
            img_analyzer.analyze(f)
        elif f.category == FileCategory.VIDEOS:
            vid_analyzer.analyze(f)
        elif f.category == FileCategory.AUDIO:
            vid_analyzer.analyze(f)  # ffprobe handles audio too

    return files


def stage_dedup(config: dict, files: list[FileInfo]) -> list[FileInfo]:
    """Stage 4: Detect and handle duplicates."""
    checker = DuplicateChecker(config)
    return checker.filter_files(files)


def stage_rename(config: dict, files: list[FileInfo]) -> list[FileInfo]:
    """Stage 5: Apply naming templates."""
    renamer = FileRenamer(config)
    return renamer.rename_all(files)


def stage_move(config: dict, files: list[FileInfo], dry_run: bool) -> tuple[int, int]:
    """Stage 6: Move files to organized destinations."""
    undo = UndoLog()
    mover = FileMover(config, undo=undo, dry_run=dry_run)
    return mover.move_all(files)


# ── Commands ─────────────────────────────────────────────────

def cmd_scan(config: dict, sources: list[str], output: str, **_) -> None:
    result = stage_scan(config, sources)
    result.files = stage_classify(config, result.files)

    # Recompute category counts after classification
    result.category_counts.clear()
    for f in result.files:
        cat = f.category.value
        result.category_counts[cat] = result.category_counts.get(cat, 0) + 1

    _output_scan_result(result, output)


def cmd_analyze(config: dict, sources: list[str], output: str, **_) -> None:
    result = stage_scan(config, sources)
    result.files = stage_classify(config, result.files)
    result.files = stage_analyze(config, result.files)
    _output_files(result.files, output, include_metadata=True)


def cmd_organize(config: dict, sources: list[str], dry_run: bool, output: str, **_) -> None:
    log = get_logger("pipeline")

    # Full pipeline
    result = stage_scan(config, sources)
    if not result.files:
        log.info("No files found to organize")
        return

    result.files = stage_classify(config, result.files)
    result.files = stage_analyze(config, result.files)
    result.files = stage_dedup(config, result.files)
    result.files = stage_rename(config, result.files)
    success, errors = stage_move(config, result.files, dry_run)

    if output == "json":
        print(json.dumps({
            "moved": success,
            "errors": errors,
            "dry_run": dry_run,
            "files": [_file_to_dict(f) for f in result.files],
        }, indent=2))
    elif output == "csv":
        _output_files(result.files, "csv", include_metadata=False)
    else:
        action = "Would move" if dry_run else "Moved"
        print(f"\n{'=' * 50}")
        print(f"  {action} {success} files ({errors} errors)")
        if dry_run:
            print("  (dry run — no files were actually moved)")
        print(f"{'=' * 50}")
        if result.files:
            for f in result.files:
                dest = f.destination or "?"
                print(f"  {f.path} → {dest}")


def cmd_duplicates(config: dict, sources: list[str], output: str, **_) -> None:
    result = stage_scan(config, sources)
    result.files = stage_classify(config, result.files)

    checker = DuplicateChecker(config)
    dup_groups = checker.find_duplicates(result.files)

    if not dup_groups:
        print("No duplicates found.")
        return

    if output == "json":
        out = {}
        for h, group in dup_groups.items():
            out[h] = [{"path": str(f.path), "size": f.size, "name": f.name} for f in group]
        print(json.dumps(out, indent=2))
    elif output == "csv":
        writer = csv.writer(sys.stdout)
        writer.writerow(["hash", "path", "size", "name"])
        for h, group in dup_groups.items():
            for f in group:
                writer.writerow([h[:12], str(f.path), f.size, f.name])
    else:
        total = sum(len(g) - 1 for g in dup_groups.values())
        wasted = sum(g[0].size * (len(g) - 1) for g in dup_groups.values())
        print(f"\nFound {len(dup_groups)} duplicate sets ({total} duplicate files)")
        print(f"Wasted space: {_human_size(wasted)}\n")
        for h, group in dup_groups.items():
            print(f"  [{h[:12]}...] {_human_size(group[0].size)} × {len(group)} copies:")
            for f in group:
                marker = " (original)" if not f.is_duplicate else ""
                print(f"    {f.path}{marker}")
            print()


def cmd_undo(config: dict, dry_run: bool, undo_all: bool = False, n: int = 0, **_) -> None:
    undo = UndoLog()
    count = 0 if undo_all else n
    results = undo.undo(n=count, dry_run=dry_run)
    if not results:
        print("Nothing to undo.")
        return
    success = sum(1 for _, _, ok in results if ok)
    failed = len(results) - success
    action = "Would undo" if dry_run else "Undone"
    print(f"\n{action}: {success} moves ({failed} failed)")
    for src, dst, ok in results:
        status = "OK" if ok else "FAILED"
        print(f"  [{status}] {src} → {dst}")


def cmd_config(config: dict, output: str, **_) -> None:
    if output == "json":
        print(json.dumps(config, indent=2, default=str))
    else:
        print("\nEffective configuration:")
        print("-" * 40)
        for key, value in sorted(config.items()):
            print(f"  {key}: {value}")
        print()


# ── Output helpers ───────────────────────────────────────────

def _output_scan_result(result: ScanResult, output: str) -> None:
    if output == "json":
        print(json.dumps({
            "total_files": result.total_files,
            "total_size": result.total_size,
            "total_size_human": _human_size(result.total_size),
            "categories": result.category_counts,
            "errors": result.errors,
        }, indent=2))
    elif output == "csv":
        writer = csv.writer(sys.stdout)
        writer.writerow(["category", "count"])
        for cat, count in sorted(result.category_counts.items()):
            writer.writerow([cat, count])
    else:
        print(f"\nScan Results")
        print(f"{'=' * 40}")
        print(f"  Total files: {result.total_files}")
        print(f"  Total size:  {_human_size(result.total_size)}")
        print()
        if result.category_counts:
            print("  Categories:")
            for cat, count in sorted(result.category_counts.items(), key=lambda x: -x[1]):
                print(f"    {cat:15s} {count:>6d}")
        if result.errors:
            print(f"\n  Warnings: {len(result.errors)}")
            for err in result.errors[:10]:
                print(f"    - {err}")
        print()


def _output_files(files: list[FileInfo], output: str, include_metadata: bool = False) -> None:
    if output == "json":
        print(json.dumps([_file_to_dict(f, include_metadata) for f in files], indent=2))
    elif output == "csv":
        writer = csv.writer(sys.stdout)
        headers = ["path", "name", "category", "size", "mime_type"]
        if include_metadata:
            headers.append("metadata")
        writer.writerow(headers)
        for f in files:
            row = [str(f.path), f.name, f.category.value, f.size, f.mime_type]
            if include_metadata:
                row.append(json.dumps(f.metadata))
            writer.writerow(row)
    else:
        for f in files:
            meta = ""
            if include_metadata and f.metadata:
                meta_parts = []
                for k, v in f.metadata.items():
                    if k != "exif" and v:
                        meta_parts.append(f"{k}={v}")
                meta = f"  [{', '.join(meta_parts)}]" if meta_parts else ""
            print(f"  [{f.category.value:11s}] {_human_size(f.size):>10s}  {f.name}{meta}")


def _file_to_dict(f: FileInfo, include_metadata: bool = True) -> dict:
    d = {
        "path": str(f.path),
        "name": f.name,
        "extension": f.extension,
        "size": f.size,
        "category": f.category.value,
        "mime_type": f.mime_type,
    }
    if f.destination:
        d["destination"] = str(f.destination)
    if f.new_name:
        d["new_name"] = f.new_name
    if f.is_duplicate:
        d["is_duplicate"] = True
        d["duplicate_of"] = str(f.duplicate_of) if f.duplicate_of else None
    if include_metadata and f.metadata:
        d["metadata"] = {k: v for k, v in f.metadata.items() if k != "exif"}
    return d


def _human_size(nbytes: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if nbytes < 1024:
            return f"{nbytes:.1f} {unit}"
        nbytes /= 1024
    return f"{nbytes:.1f} PB"


# ── Main ─────────────────────────────────────────────────────

def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 0

    # Setup
    log_file = Path.home() / ".sortsy" / "sortsy.log"
    setup_logging(verbose=args.verbose, quiet=args.quiet, log_file=log_file)
    log = get_logger("main")
    config = load_config(args.config)

    # Apply CLI overrides (flags accepted both before and after subcommand)
    dry_run = args.dry_run or getattr(args, "sub_dry_run", False) or config.get("dry_run", False)
    output = getattr(args, "sub_output", None) or args.output

    log.debug("Command: %s, dry_run=%s, output=%s", args.command, dry_run, output)

    try:
        if args.command == "config":
            cmd_config(config, output=output)

        elif args.command == "scan":
            sources = get_sources(args, config)
            cmd_scan(config, sources, output=output)

        elif args.command == "analyze":
            sources = get_sources(args, config)
            cmd_analyze(config, sources, output=output)

        elif args.command == "organize":
            sources = get_sources(args, config)
            cmd_organize(config, sources, dry_run=dry_run, output=output)

        elif args.command == "duplicates":
            sources = get_sources(args, config)
            cmd_duplicates(config, sources, output=output)

        elif args.command == "undo":
            cmd_undo(config, dry_run=dry_run, undo_all=args.all, n=args.n)

    except KeyboardInterrupt:
        log.info("Interrupted by user")
        return 130
    except Exception as exc:
        log.error("Fatal error: %s", exc, exc_info=args.verbose)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
