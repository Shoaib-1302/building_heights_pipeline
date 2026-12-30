"""Run `obh ee-export --mode direct` for a list of tiles with several workers.

  python run_parallel_direct.py tiles.txt --workers 2 --chunk 20
tiles.txt: one tile id per line (T0069_0051 ...). Safe to stop and rerun: finished tiles are
remembered in parallel_done.txt and skipped. Each worker writes logs/worker<N>.log.
"""
import argparse
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

DEFAULT_CMD = [sys.executable, "-m", "obh", "-c", "config_run.yaml", "ee-export", "--mode", "direct", "--tiles"]
lock = threading.Lock()


def make_chunks(tiles, size):
    return [tiles[i:i + size] for i in range(0, len(tiles), size)]


def read_ids(path):
    p = Path(path)
    if not p.exists():
        return []
    return [l.strip() for l in p.read_text().splitlines() if l.strip()]


def worker(n, q, cmd, done_file, retries, results):
    Path("logs").mkdir(exist_ok=True)
    log = open(Path("logs") / f"worker{n}.log", "a", encoding="utf-8")
    while True:
        try:
            chunk = q.get_nowait()
        except queue.Empty:
            break
        ok = False
        for attempt in range(1, retries + 2):
            log.write(f"\n=== {time.strftime('%H:%M:%S')} chunk {chunk[0]}..{chunk[-1]} ({len(chunk)} tiles) attempt {attempt}\n")
            log.flush()
            import shlex
            c_list = shlex.split(cmd[0], posix=False) if len(cmd) == 1 else cmd
            rc = subprocess.run(c_list + chunk, stdout=log, stderr=subprocess.STDOUT).returncode
            if rc == 0:
                ok = True
                break
            if attempt <= retries:
                time.sleep(30 * attempt)
        with lock:
            results.append((chunk, ok))
            if ok:
                with open(done_file, "a") as f:
                    f.write("\n".join(chunk) + "\n")
            print(f"{time.strftime('%H:%M:%S')} worker {n}: {chunk[0]}..{chunk[-1]} {'ok' if ok else 'FAILED'}", flush=True)
    log.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("tiles_file")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--chunk", type=int, default=20, help="tiles per command (keep the command line short)")
    p.add_argument("--stagger", type=int, default=20, help="seconds between worker starts")
    p.add_argument("--retries", type=int, default=1)
    p.add_argument("--done-file", default="parallel_done.txt")
    p.add_argument("--cmd", nargs="+", help="override the command; tile ids are appended")
    a = p.parse_args()

    done = set(read_ids(a.done_file))
    tiles = [t for t in dict.fromkeys(read_ids(a.tiles_file)) if t not in done]
    print(f"{len(tiles)} tiles to do ({len(done)} already done), {a.workers} workers")
    q = queue.Queue()
    for c in make_chunks(tiles, a.chunk):
        q.put(c)
    results, threads = [], []
    for i in range(a.workers):
        t = threading.Thread(target=worker, args=(i + 1, q, a.cmd or DEFAULT_CMD, a.done_file, a.retries, results))
        t.start()
        threads.append(t)
        time.sleep(a.stagger)
    for t in threads:
        t.join()
    bad = [c for c, ok in results if not ok]
    print(f"\nFinished. {sum(len(c) for c, ok in results if ok)} tiles ok, {sum(len(c) for c in bad)} failed")
    if bad:
        Path("parallel_failed.txt").write_text("\n".join(t for c in bad for t in c) + "\n")
        print("Failed tiles are in parallel_failed.txt; rerun with that file.")


if __name__ == "__main__":
    main()
