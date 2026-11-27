"""추론 중 자원 사용량 샘플링.

모델은 별도 서버 프로세스(ollama / llama-server 등)에서 돌기 때문에, 이 프로세스가 아니라
**추론 서버 프로세스**의 RSS/CPU 와 시스템 메모리, (있다면) NVIDIA GPU 를 샘플링한다.
Apple Silicon 은 통합 메모리라 GPU 메모리가 RSS/시스템 메모리에 포함된다.

대상 프로세스 = 백엔드 URL 의 포트를 LISTEN 중인 프로세스 + 그 자식(모델 러너).
(LM Studio 등 다른 추론 서버가 동시에 떠 있어도 섞이지 않도록) 못 찾으면 이름 키워드로 대체.
"""
from __future__ import annotations

import shutil
import subprocess
import threading
import time

import psutil

SERVER_PROC_KEYWORDS = ("ollama", "llama-server", "llama_server", "llama", "sglang", "vllm", "lm studio", "lms")


def _is_server(p: psutil.Process) -> bool:
    try:
        name = (p.info.get("name") or "").lower()
        return any(k in name for k in SERVER_PROC_KEYWORDS)
    except (psutil.Error, AttributeError):
        return False


def _nvidia_smi() -> tuple[float, float] | None:
    """(사용 중인 VRAM MB, GPU 사용률 %) — 첫 번째 GPU 기준."""
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3,
        ).stdout.strip().splitlines()[0]
        mem, util = (float(x) for x in out.split(","))
        return mem, util
    except Exception:
        return None


def find_listener(port: int) -> psutil.Process | None:
    """port 를 LISTEN 중인 로컬 프로세스 (root 권한 없이 동일 사용자 프로세스 범위에서 탐색)."""
    try:
        for c in psutil.net_connections(kind="tcp"):
            if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port and c.pid:
                return psutil.Process(c.pid)
    except (psutil.AccessDenied, PermissionError):
        pass
    for p in psutil.process_iter():
        try:
            for c in p.net_connections(kind="tcp"):
                if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port:
                    return p
        except (psutil.Error, PermissionError):
            continue
    return None


class ResourceMonitor:
    def __init__(self, interval: float = 0.25, port: int | None = None):
        self.interval = interval
        self.root = find_listener(port) if port else None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._procs: dict[int, psutil.Process] = {}
        self.samples: list[dict] = []
        self._gpu = shutil.which("nvidia-smi") is not None

    def _refresh_procs(self):
        if self.root is not None:
            try:
                for p in [self.root, *self.root.children(recursive=True)]:
                    if p.pid not in self._procs:
                        p.cpu_percent(None)
                        self._procs[p.pid] = p
            except psutil.Error:
                pass
            return
        for p in psutil.process_iter(["name"]):
            if p.pid not in self._procs and _is_server(p):
                try:
                    p.cpu_percent(None)  # priming
                    self._procs[p.pid] = p
                except psutil.Error:
                    pass

    def _sample(self):
        rss, cpu = 0.0, 0.0
        for pid, p in list(self._procs.items()):
            try:
                rss += p.memory_info().rss
                cpu += p.cpu_percent(None)
            except psutil.Error:
                self._procs.pop(pid, None)
        s = {"t": time.perf_counter(), "proc_rss_mb": rss / 2**20, "proc_cpu_pct": cpu,
             "sys_used_mb": psutil.virtual_memory().used / 2**20}
        if self._gpu and (g := _nvidia_smi()):
            s["gpu_mem_mb"], s["gpu_util_pct"] = g
        self.samples.append(s)

    def _run(self):
        last_refresh = 0.0
        while not self._stop.is_set():
            now = time.perf_counter()
            if now - last_refresh > 1.0:   # 런너 프로세스가 늦게 뜨는 경우 대비
                self._refresh_procs()
                last_refresh = now
            self._sample()
            self._stop.wait(self.interval)

    def __enter__(self):
        self.baseline_sys_mb = psutil.virtual_memory().used / 2**20
        g = _nvidia_smi() if self._gpu else None
        self.baseline_gpu_mb = g[0] if g else None
        self._refresh_procs()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        self._sample()

    def summary(self) -> dict:
        if not self.samples:
            return {}
        cpu = [s["proc_cpu_pct"] for s in self.samples[1:]] or [0.0]
        out = {
            "peak_proc_rss_mb": round(max(s["proc_rss_mb"] for s in self.samples), 1),
            "avg_proc_cpu_pct": round(sum(cpu) / len(cpu), 1),
            "peak_proc_cpu_pct": round(max(cpu), 1),
            "peak_sys_mem_mb": round(max(s["sys_used_mb"] for s in self.samples), 1),
            "sys_mem_delta_mb": round(max(s["sys_used_mb"] for s in self.samples) - self.baseline_sys_mb, 1),
            "n_samples": len(self.samples),
            "proc_match": "port" if self.root is not None else "name",
        }
        gpu = [s for s in self.samples if "gpu_mem_mb" in s]
        if gpu:
            util = [s["gpu_util_pct"] for s in gpu]
            out |= {
                "peak_gpu_mem_mb": round(max(s["gpu_mem_mb"] for s in gpu), 1),
                "gpu_mem_delta_mb": round(max(s["gpu_mem_mb"] for s in gpu) - (self.baseline_gpu_mb or 0), 1),
                "avg_gpu_util_pct": round(sum(util) / len(util), 1),
            }
        return out
