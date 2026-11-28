"""llama.cpp 기본 백엔드: GGUF 다운로드 + llama-server 프로세스 자동 관리.

모델 파일 참조 형식 (bench.yaml 의 gguf / mmproj)
- ``hf://<owner>/<repo>/<file>.gguf``  → Hugging Face 에서 받아 HF 캐시(~/.cache/huggingface)에 저장
- ``/abs/path/model.gguf`` 또는 ``models/x.gguf`` (bench/ 기준 상대경로)

동작
- 모델을 실행하면 해당 GGUF 로 ``llama-server`` 를 띄우고(/health 준비 대기) OpenAI 호환 API 로 호출한다.
- 기본은 동시에 1개 서버만 유지(max_loaded=1) → 다른 모델을 부르면 기존 서버를 내린다 (3GB GPU 대응, 측정 오염 방지).
- 서버 로그: bench/.logs/<모델>.log
"""
from __future__ import annotations

import atexit
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from .config import BENCH_DIR, load_config, resolve

LOG_DIR = BENCH_DIR / ".logs"


class LlamaCppError(RuntimeError):
    pass


# ------------------------------------------------------------------ 모델 파일
def _split_hf(ref: str) -> tuple[str, str]:
    body = ref[len("hf://"):]
    owner, repo, *rest = body.split("/")
    if not rest:
        raise ValueError(f"hf:// 형식은 hf://<owner>/<repo>/<file> 이어야 합니다: {ref}")
    return f"{owner}/{repo}", "/".join(rest)


def local_path(ref: str | None) -> Path | None:
    """이미 받아둔 파일 경로 (없으면 None)."""
    if not ref:
        return None
    if ref.startswith("hf://"):
        from huggingface_hub import hf_hub_download
        repo, fname = _split_hf(ref)
        try:
            return Path(hf_hub_download(repo, fname, local_files_only=True))
        except Exception:
            return None
    p = resolve(ref)
    return p if p.exists() else None


def download(ref: str) -> Path:
    if not ref.startswith("hf://"):
        p = resolve(ref)
        if not p.exists():
            raise FileNotFoundError(f"로컬 GGUF 파일이 없습니다: {p}")
        return p
    from huggingface_hub import hf_hub_download
    repo, fname = _split_hf(ref)
    return Path(hf_hub_download(repo, fname))


def list_repo_ggufs(repo: str) -> list[dict]:
    """HF 저장소의 GGUF 파일 목록 [{file, size_mb, mmproj}]."""
    from huggingface_hub import HfApi
    info = HfApi().model_info(repo, files_metadata=True)
    out = []
    for s in info.siblings or []:
        if s.rfilename.lower().endswith(".gguf"):
            out.append({"file": s.rfilename, "size_mb": round((s.size or 0) / 2**20),
                        "mmproj": "mmproj" in s.rfilename.lower()})
    return sorted(out, key=lambda x: (x["mmproj"], x["size_mb"]))


def file_mb(*refs: str | None) -> float | None:
    paths = [local_path(r) for r in refs if r]
    if not paths or any(p is None for p in paths):
        return None
    return round(sum(p.stat().st_size for p in paths) / 2**20, 1)


# ----------------------------------------------------------------- 실행 파일
# 다른 앱(예: backend/)이 bench.yaml 대신 자기 설정을 쓰도록 주입하는 지점. None 이면 bench.yaml 의 llamacpp 섹션.
SETTINGS_OVERRIDE: dict | None = None


def configure(settings: dict | None) -> None:
    """llama.cpp 설정(server_bin, ctx, max_loaded, extra_args, startup_timeout)을 주입한다."""
    global SETTINGS_OVERRIDE
    SETTINGS_OVERRIDE = settings


def llamacpp_settings() -> dict:
    if SETTINGS_OVERRIDE is not None:
        return SETTINGS_OVERRIDE
    return load_config().get("llamacpp") or {}


def find_server_bin(override: str | None = None) -> str | None:
    """우선순위: 모델별 server > 환경변수 LLAMA_SERVER > bench.yaml llamacpp.server_bin > PATH."""
    cands = [override, os.environ.get("LLAMA_SERVER"), llamacpp_settings().get("server_bin")]
    for c in cands:
        if c:
            p = resolve(c)
            for q in (p, p.with_suffix(".exe")):
                if q.exists():
                    return str(q)
            if override:            # 모델이 특정 바이너리를 요구하는데 없으면 PATH 로 대체하지 않는다
                return None
    return shutil.which("llama-server")


# ------------------------------------------------------------- 서버 관리
@dataclass
class Server:
    key: tuple
    name: str
    proc: subprocess.Popen
    port: int
    log: Path
    started: float
    load_s: float = 0.0
    offload: tuple[int, int] | None = None   # (GPU 에 올라간 층, 전체 층)
    load_reported: bool = False               # 로딩 시간을 첫 측정 결과에 한 번만 기록
    mem: dict | None = None                   # llama.cpp 메모리 분석 {"gpu": {...}, "host": {...}}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def alive(self) -> bool:
        return self.proc.poll() is None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _tail(path: Path, n: int = 15) -> str:
    try:
        return "\n".join(path.read_text(errors="ignore").splitlines()[-n:])
    except OSError:
        return ""


_OFFLOAD = re.compile(r"offloaded (\d+)/(\d+) layers to GPU")
_BREAKDOWN_ROW = re.compile(r"common_memory_breakdown_print: \|\s+- (.+?)\s+\|(.*)")
_SELF = re.compile(r"(\d+) =\s+(\d+) \+\s+(\d+) \+\s+(\d+)")


def parse_memory(log_text: str) -> dict:
    """llama.cpp 'memory breakdown' 표 → {"gpu": {...}, "host": {...}} (MiB).

    self = model(가중치) + context(KV 캐시) + compute(연산 버퍼). gpu = 그래픽 메모리(VRAM, Mac 은 통합 메모리의 GPU 몫),
    host = 시스템 RAM 에 두는 몫. 로드 직전 llama.cpp 가 계산한 값으로, 실제 필요 메모리를 가장 정확히 보여준다.
    """
    rows: dict[str, dict] = {}
    for line in log_text.splitlines():
        m = _BREAKDOWN_ROW.search(line)
        if not m:
            continue
        name, rest = m.group(1).strip(), m.group(2)
        v = _SELF.search(rest)
        if v and not name.startswith("memory breakdown"):
            rows[name] = dict(zip(("self", "model", "context", "compute"), map(int, v.groups())), device=name)
    out = {}
    for name, v in rows.items():
        out["host" if name.lower().startswith("host") else "gpu"] = v
    return out


class ServerManager:
    def __init__(self):
        self.servers: dict[tuple, Server] = {}
        self.lock = threading.RLock()

    def _settings(self) -> dict:
        return {"ctx": 8192, "max_loaded": 1, "extra_args": [], "startup_timeout": 600,
                **llamacpp_settings()}

    def key_for(self, spec, embedding: bool) -> tuple:
        st = self._settings()
        return (spec.server or "", spec.gguf, spec.mmproj or "", spec.ctx or st["ctx"],
                spec.think, embedding, tuple(spec.args or ()), tuple(st["extra_args"] or ()))

    def command(self, spec, embedding: bool, port: int) -> list[str]:
        st = self._settings()
        binary = find_server_bin(spec.server)
        if not binary:
            raise LlamaCppError(
                f"llama-server 실행 파일을 찾을 수 없습니다 ({spec.server or 'PATH'}). BENCH_GUIDE.md '설치' 참고")
        gguf = local_path(spec.gguf)
        if gguf is None:
            raise LlamaCppError(f"모델 파일이 아직 없습니다: {spec.gguf} → 플레이그라운드 '모델 설치' 탭 또는 `uv run bench pull`")
        cmd = [binary, "-m", str(gguf), "--host", "127.0.0.1", "--port", str(port),
               "-c", str(spec.ctx or st["ctx"]), "-np", "1", "-lv", "4"]   # -lv 4: 메모리 분석 로그 출력
        if spec.mmproj:
            mm = local_path(spec.mmproj)
            if mm is None:
                raise LlamaCppError(f"비전 모듈(mmproj)이 아직 없습니다: {spec.mmproj} → `uv run bench pull`")
            cmd += ["--mmproj", str(mm)]
        if embedding:
            cmd += ["--embeddings"]
        if spec.think is False:
            cmd += ["--reasoning", "off"]
        elif spec.think is True:
            cmd += ["--reasoning", "on"]
        return cmd + [str(a) for a in (st["extra_args"] or [])] + [str(a) for a in (spec.args or [])]

    def ensure(self, spec, embedding: bool = False) -> Server:
        """spec 에 맞는 서버가 떠 있으면 재사용, 아니면 띄운다."""
        with self.lock:
            key = self.key_for(spec, embedding)
            srv = self.servers.get(key)
            if srv and srv.alive():
                return srv
            self.servers.pop(key, None)
            st = self._settings()
            while len(self.servers) >= max(1, int(st["max_loaded"])):
                self.stop(next(iter(self.servers)))

            port = _free_port()
            cmd = self.command(spec, embedding, port)
            LOG_DIR.mkdir(exist_ok=True)
            # 포트를 붙여 다른 프로세스(CLI/플레이그라운드)가 같은 모델을 띄워도 로그가 덮어써지지 않게 함
            log = LOG_DIR / (re.sub(r"[^\w.-]+", "_", spec.name) + f".{port}.log")
            fh = open(log, "w", encoding="utf-8")
            fh.write("$ " + " ".join(cmd) + "\n\n")
            fh.flush()
            t0 = time.perf_counter()
            proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
            srv = Server(key, spec.name, proc, port, log, time.time())
            deadline = t0 + float(st["startup_timeout"])
            while True:
                if proc.poll() is not None:
                    raise LlamaCppError(f"llama-server 가 시작 중 종료됨 (code {proc.returncode}). 로그 {log}:\n{_tail(log)}")
                try:
                    if httpx.get(f"{srv.url}/health", timeout=2).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.perf_counter() > deadline:
                    proc.kill()
                    raise LlamaCppError(f"llama-server 준비 시간 초과. 로그 {log}:\n{_tail(log)}")
                time.sleep(0.3)
            srv.load_s = time.perf_counter() - t0
            text = log.read_text(errors="ignore")
            m = _OFFLOAD.findall(text)
            if m:
                srv.offload = (int(m[-1][0]), int(m[-1][1]))
            srv.mem = parse_memory(text) or None
            self.servers[key] = srv
            return srv

    def stop(self, key: tuple | None = None):
        with self.lock:
            keys = [key] if key is not None else list(self.servers)
            for k in keys:
                srv = self.servers.pop(k, None)
                if srv and srv.alive():
                    srv.proc.terminate()
                    try:
                        srv.proc.wait(10)
                    except subprocess.TimeoutExpired:
                        srv.proc.kill()

    def stop_others(self, spec, embedding: bool = False):
        keep = self.key_for(spec, embedding)
        for k in [k for k in self.servers if k != keep]:
            self.stop(k)

    def status(self) -> list[dict]:
        return [{"model": s.name, "port": s.port, "alive": s.alive(), "load_s": round(s.load_s, 1),
                 "log": str(s.log), "gpu_layers": f"{s.offload[0]}/{s.offload[1]}" if s.offload else None,
                 "gpu_mem_mb": ((s.mem or {}).get("gpu", {}).get("self") or 0)
                               + (file_mb(s.key[2]) if s.key[2] and "--no-mmproj-offload" not in (*s.key[6], *s.key[7]) else 0) or None,
                 "host_mem_mb": (s.mem or {}).get("host", {}).get("self")}
                for s in self.servers.values()]


manager = ServerManager()
atexit.register(manager.stop)
