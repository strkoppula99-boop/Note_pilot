"""Parent side of the isolated worker: pre-checks memory, launches the worker,
samples the worker's memory (process and children), maps failures to errors."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from notepilot.errors import InsufficientMemoryError, ProviderError

MB = 1024 * 1024
GB = 1024 * MB

# Minimum free RAM before loading a model [Proposed Configuration]; adjust after measurement.
MIN_FREE_RAM_GB = {"tiny": 1.0, "base": 1.2, "small": 2.0}


def available_ram_gb() -> float:
    import psutil

    return psutil.virtual_memory().available / GB


def check_free_memory(model_size: str) -> float:
    override = os.environ.get("NOTEPILOT_MIN_FREE_RAM_GB")
    needed = float(override) if override else MIN_FREE_RAM_GB.get(model_size, 2.0)
    free = available_ram_gb()
    if free < needed:
        smaller = {"small": "base", "base": "tiny"}.get(model_size)
        hint = f" Close other applications or try the smaller model '{smaller}'." if smaller else " Close other applications."
        raise InsufficientMemoryError(
            f"Only {free:.2f} GB of RAM is free; model '{model_size}' needs at least {needed:.2f} GB.{hint}"
        )
    return free


class _TreeSampler(threading.Thread):
    """Samples RSS of a process and all its children every `interval` seconds."""

    def __init__(self, pid: int, interval: float = 0.1):
        super().__init__(daemon=True)
        self.pid, self.interval = pid, interval
        self.peak_mb = 0.0
        self.samples = 0
        self._halt = threading.Event()  # not "_stop": that name is a Thread method in Python <= 3.12

    def run(self) -> None:
        import psutil

        try:
            root = psutil.Process(self.pid)
        except psutil.Error:
            return
        while not self._halt.is_set():
            try:
                procs = [root, *root.children(recursive=True)]
                total = 0
                for p in procs:
                    try:
                        total += p.memory_info().rss
                    except psutil.Error:
                        pass
                self.peak_mb = max(self.peak_mb, total / MB)
                self.samples += 1
            except psutil.Error:
                break
            self._halt.wait(self.interval)

    def stop(self) -> None:
        self._halt.set()


def run_worker(request: dict[str, Any], timeout_seconds: float = 6 * 3600) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="notepilot-worker-") as tmp:
        req_path, res_path = Path(tmp) / "request.json", Path(tmp) / "result.json"
        req_path.write_text(json.dumps(request), encoding="utf-8")
        env = {**os.environ, "HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONIOENCODING": "utf-8"}
        t0 = time.perf_counter()
        proc = subprocess.Popen(
            [sys.executable, "-m", "notepilot.stt.worker", str(req_path), str(res_path)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        )
        sampler = _TreeSampler(proc.pid)
        sampler.start()
        try:
            _, stderr = proc.communicate(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            proc.kill()
            _, stderr = proc.communicate()
            raise ProviderError(f"Local transcription timed out after {timeout_seconds:.0f}s") from None
        finally:
            sampler.stop()
            sampler.join(timeout=2)
        wall = time.perf_counter() - t0

        result: dict[str, Any]
        if res_path.exists():
            result = json.loads(res_path.read_text(encoding="utf-8"))
        else:
            result = {"status": "error", "message": "worker produced no result", "memory": {}}
        result.setdefault("memory", {})
        result["memory"]["parent_sampled_peak_tree_mb"] = round(sampler.peak_mb, 1)
        result["memory"]["parent_samples"] = sampler.samples
        result["worker_wall_seconds"] = round(wall, 3)
        result["worker_exit_code"] = proc.returncode
        result["stderr_tail"] = stderr.decode("utf-8", "replace")[-2000:]

    status = result.get("status")
    if status == "insufficient_memory" or proc.returncode == 7:
        raise InsufficientMemoryError(
            f"Ran out of memory during local transcription ({result.get('message', '')[:200]}). "
            "No transcript was saved. Try a smaller model or close other applications."
        )
    if status != "ok":
        raise ProviderError(
            f"Local transcription failed: {result.get('error_type', 'error')}: {result.get('message', '')[:300]}"
        )
    return result
