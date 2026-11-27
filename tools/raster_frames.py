"""Bounded parallel rasterization of the director's numbered SVG frames."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys


def worker_count(value=None):
    if value is None or value == "":
        available = getattr(os, "process_cpu_count", os.cpu_count)() or 1
        return min(8, available)
    try:
        count = int(value)
    except ValueError as exc:
        raise ValueError("EIDOLON_RASTER_JOBS must be an integer from 1 to 64") from exc
    if not 1 <= count <= 64:
        raise ValueError("EIDOLON_RASTER_JOBS must be an integer from 1 to 64")
    return count


def frame_path(work, index, extension):
    return work / f"frame-{index:06d}.{extension}"


def render_group(work, executable, indices):
    index = indices[0]
    source = frame_path(work, index, "svg")
    output = frame_path(work, index, "png")
    result = subprocess.run(
        [executable, "--output", str(output), str(source), "--keep-aspect-ratio"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace",
    )
    if result.returncode or not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError(f"Rasterization failed for {source.name}: {result.stderr.strip()}")
    for duplicate in indices[1:]:
        target = frame_path(work, duplicate, "png")
        target.unlink(missing_ok=True)
        try:
            os.link(output, target)
        except OSError:
            shutil.copyfile(output, target)


def render_frames(work, executable, count, jobs):
    work = Path(work)
    if count < 1:
        raise ValueError("Frame count must be positive")
    groups = {}
    for index in range(count):
        source = frame_path(work, index, "svg")
        digest = hashlib.sha256(source.read_bytes()).digest()
        groups.setdefault(digest, []).append(index)
    with ThreadPoolExecutor(max_workers=min(jobs, len(groups))) as pool:
        for _ in pool.map(lambda indices: render_group(work, executable, indices), groups.values()):
            pass
    return len(groups)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("count", type=int)
    args = parser.parse_args()
    try:
        jobs = worker_count(os.environ.get("EIDOLON_RASTER_JOBS"))
        unique = render_frames(args.work, os.environ["EIDOLON_RSVG"], args.count, jobs)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f"eidolon: {exc}", file=sys.stderr)
        return 1
    print(f"eidolon: rasterized {unique}/{args.count} unique frames ({jobs} workers configured)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
