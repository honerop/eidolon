"""Rasterize independent SVG frames concurrently and reuse exact duplicates."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor


def worker_count(value=None):
    if value is not None:
        count = int(value)
        if count < 1:
            raise ValueError("EIDOLON_THREADS must be a positive integer")
        return count
    try:
        available = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        available = os.cpu_count() or 1
    # Keep memory and subprocess pressure bounded on very large machines.
    return max(1, min(8, available))


def rasterize(directory, frame_count, converter, workers):
    if frame_count < 1 or workers < 1:
        raise ValueError("frame count and worker count must be positive")
    directory = Path(directory)
    started = time.monotonic()
    groups = {}
    for index in range(frame_count):
        svg = directory / f"frame-{index:06d}.svg"
        digest = hashlib.sha256(svg.read_bytes()).digest()
        groups.setdefault(digest, []).append(svg)

    def convert(group):
        source, *duplicates = group
        target = source.with_suffix(".png")
        subprocess.run(
            [converter, "--output", str(target), str(source), "--keep-aspect-ratio"],
            check=True,
        )
        if not target.is_file() or target.stat().st_size == 0:
            raise RuntimeError(f"rasterizer did not produce {target}")
        for duplicate in duplicates:
            dest = duplicate.with_suffix(".png")
            # Replace stale output when rerunning in the same directory.
            dest.unlink(missing_ok=True)
            try:
                os.link(target, dest)
            except OSError:
                shutil.copyfile(target, dest)

    actual = min(workers, len(groups))
    with ThreadPoolExecutor(max_workers=actual) as pool:
        # Consume results so subprocess failures propagate to the director.
        for _ in pool.map(convert, groups.values()):
            pass
    elapsed = time.monotonic() - started
    return {"frames": frame_count, "unique": len(groups), "workers": actual,
            "seconds": elapsed}


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: raster_frames.py WORK_DIRECTORY FRAME_COUNT")
    stats = rasterize(sys.argv[1], int(sys.argv[2]), os.environ["EIDOLON_RSVG"],
                      worker_count(os.environ.get("EIDOLON_THREADS")))
    print("eidolon: rasterized {frames} frames ({unique} unique) with "
          "{workers} workers in {seconds:.2f}s".format(**stats))


if __name__ == "__main__":
    main()
