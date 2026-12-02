"""모델 백엔드 어댑터.

지원 백엔드
- ``llamacpp`` (기본) : GGUF 파일로 llama.cpp ``llama-server`` 를 자동으로 띄워서 호출 (model_bench/llamacpp.py)
- ``openai``         : 이미 떠 있는 OpenAI 호환 서버 (직접 띄운 llama-server, LM Studio, vLLM 등)
- ``ollama``         : Ollama REST API (선택)

모델 스펙 문자열 (CLI ``--model``, pytest ``--ocr-model``, 플레이그라운드 '직접 입력')
- ``hf://unsloth/gemma-4-E2B-it-GGUF/gemma-4-E2B-it-UD-Q4_K_XL.gguf``  → llama.cpp (접두사 생략 가능)
- ``llamacpp:<gguf> + <mmproj>``                → llama.cpp + 비전 모듈
- ``openai:<모델>@http://127.0.0.1:8081/v1``     → 떠 있는 서버
- ``ollama:qwen3:1.7b``                          → Ollama
"""
from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

DEFAULT_OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
if not DEFAULT_OLLAMA_URL.startswith("http"):
    DEFAULT_OLLAMA_URL = "http://" + DEFAULT_OLLAMA_URL
DEFAULT_OPENAI_URL = "http://127.0.0.1:8081/v1"
TIMEOUT = httpx.Timeout(connect=10.0, read=900.0, write=60.0, pool=10.0)
BACKENDS = ("llamacpp", "openai", "ollama")


@dataclass
class ModelSpec:
    name: str                       # 결과/차트에 표시될 이름
    backend: str = "llamacpp"       # llamacpp | openai | ollama
    model: str = ""                 # openai/ollama: 서버에 전달할 모델 ID
    base_url: str | None = None     # openai/ollama: 서버 주소
    gguf: str | None = None         # llamacpp: hf://owner/repo/file.gguf 또는 로컬 경로
    mmproj: str | None = None       # llamacpp: 비전 모델의 이미지 인코더(mmproj) GGUF
    server: str | None = None       # llamacpp: 이 모델 전용 llama-server 실행 파일 (예: 패치 빌드)
    ctx: int | None = None          # llamacpp: 컨텍스트 길이 (-c). 기본 bench.yaml llamacpp.ctx
    args: list[str] = field(default_factory=list)   # llamacpp: llama-server 추가 인자 (예: ["-ngl", "20"])
    prompt: str | None = None       # 태스크 기본 프롬프트 override ("" = 프롬프트 없이 이미지만)
    system: str | None = None       # 시스템 프롬프트 (있으면 system 메시지로 전달 — 예: Surya 환각 억제)
    options: dict[str, Any] = field(default_factory=dict)  # temperature, num_predict(최대 출력 토큰) 등
    think: bool | None = None       # thinking(추론) 출력: False=끔, True=켬, None=모델 기본
    api_key: str | None = None

    @classmethod
    def parse(cls, s: str) -> "ModelSpec":
        s = s.strip()
        backend, rest = None, s
        for b in BACKENDS:
            if s.startswith(b + ":"):
                backend, rest = b, s[len(b) + 1:]
        if backend is None:
            backend = "llamacpp" if (s.startswith("hf://") or ".gguf" in s.lower()) else "ollama"
        if backend == "llamacpp":
            gguf, _, mmproj = (x.strip() for x in rest.partition(" + "))
            return cls(name=s, backend=backend, gguf=gguf, mmproj=mmproj or None)
        base_url = None
        if "@" in rest:
            rest, base_url = rest.rsplit("@", 1)
        return cls(name=s, backend=backend, model=rest, base_url=base_url)

    @classmethod
    def from_dict(cls, d: dict) -> "ModelSpec":
        d = dict(d)
        d.setdefault("name", d.get("model") or d.get("gguf") or "?")
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    @property
    def url(self) -> str:
        if self.base_url:
            return self.base_url.rstrip("/")
        return DEFAULT_OLLAMA_URL if self.backend == "ollama" else DEFAULT_OPENAI_URL


@dataclass
class GenResult:
    text: str
    wall_s: float
    ttft_s: float | None = None          # 첫 '답변' 토큰까지 시간
    first_token_s: float | None = None   # 첫 토큰(thinking 포함)까지 시간
    thinking: str = ""                   # thinking 모델의 숨은 추론 출력
    load_s: float | None = None          # 모델 로딩 시간
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    prompt_eval_s: float | None = None
    eval_s: float | None = None

    @property
    def tokens_per_s(self) -> float | None:
        if self.output_tokens and self.eval_s:
            return self.output_tokens / self.eval_s
        if self.output_tokens and self.ttft_s is not None and self.wall_s > self.ttft_s:
            return self.output_tokens / (self.wall_s - self.ttft_s)
        return None


@dataclass
class EmbedResult:
    vectors: list[list[float]]
    wall_s: float
    load_s: float | None = None
    prompt_tokens: int | None = None


class BackendError(RuntimeError):
    pass


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def explain_error(e: Exception, spec: ModelSpec) -> str:
    """비전문가도 다음 행동을 알 수 있게 오류를 풀어쓴다."""
    if isinstance(e, httpx.ConnectError):
        if spec.backend == "ollama":
            return f"Ollama 서버에 연결할 수 없습니다 ({spec.url}). Ollama 앱을 실행했는지 확인하세요."
        if spec.backend == "openai":
            return (f"모델 서버에 연결할 수 없습니다 ({spec.url}). 이 모델은 서버를 직접 띄워야 하는 방식입니다. "
                    "서버를 켜거나, 설정에서 backend 를 llamacpp 로 바꾸세요.")
        return f"llama-server 에 연결할 수 없습니다: {e}"
    if isinstance(e, httpx.ReadTimeout):
        return "모델 응답 시간 초과 — 문서가 너무 길거나 장비 대비 모델이 큽니다. 더 작은 양자화(Q4 등)를 시도하세요."
    return f"{e.__class__.__name__}: {e}"


class Client:
    """ModelSpec 하나를 감싸 generate/embed 를 백엔드와 무관하게 호출."""

    def __init__(self, spec: ModelSpec, timeout: float | None = None):
        """timeout: 모델 응답 대기 최대 초 (None 이면 900초)."""
        self.spec = spec
        headers = {"Authorization": f"Bearer {spec.api_key}"} if spec.api_key else {}
        t = TIMEOUT if timeout is None else httpx.Timeout(connect=10.0, read=timeout, write=60.0, pool=10.0)
        self.http = httpx.Client(timeout=t, headers=headers)
        self._pending_load: float | None = None

    # ------------------------------------------------------------- 준비/상태
    def available(self) -> tuple[bool, str]:
        """(사용 가능 여부, 사유 — 다음에 할 일 포함)."""
        s = self.spec
        if s.backend == "llamacpp":
            from .llamacpp import find_server_bin, local_path
            if not s.gguf:
                return False, "gguf 경로가 설정되지 않음"
            if not find_server_bin(s.server):
                if s.server:
                    return False, f"전용 llama-server 가 없음 ({s.server}) → 이 모델용 빌드 필요 (BENCH_GUIDE.md 참고)"
                return False, "llama-server 미설치 → BENCH_GUIDE.md '1. 설치' 참고"
            missing = [r for r in (s.gguf, s.mmproj) if r and local_path(r) is None]
            if missing:
                return False, "모델 파일 미설치 → '모델 설치' 탭 또는 `uv run bench pull`"
            return True, "ok"
        try:
            if s.backend == "ollama":
                tags = self.http.get(f"{s.url}/api/tags", timeout=5).json()
                names = {m["name"] for m in tags.get("models", [])}
                if s.model in names or f"{s.model}:latest" in names:
                    return True, "ok"
                return False, f"Ollama에 모델이 없음 → `ollama pull {s.model}`"
            r = self.http.get(f"{s.url}/models", timeout=5)
            r.raise_for_status()
            return True, "ok"
        except httpx.HTTPError as e:
            return False, explain_error(e, s)

    def start(self, embedding: bool = False) -> float | None:
        """모델을 메모리에 올린다 (llamacpp: 서버 기동). 새로 띄웠으면 로딩 시간(초) 반환."""
        if self.spec.backend != "llamacpp":
            return None
        from .llamacpp import manager
        srv = manager.ensure(self.spec, embedding)
        if srv.load_reported:
            return None
        srv.load_reported = True
        return srv.load_s

    def endpoint(self, embedding: bool = False) -> str:
        """OpenAI 호환 API 의 base URL (…/v1)."""
        if self.spec.backend == "llamacpp":
            from .llamacpp import manager
            return manager.ensure(self.spec, embedding).url + "/v1"
        return self.spec.url

    def server_port_url(self, embedding: bool = False) -> str:
        """자원 측정용: 실제 추론 서버 주소."""
        if self.spec.backend == "llamacpp":
            from .llamacpp import manager
            return manager.ensure(self.spec, embedding).url
        return self.spec.url

    def loaded_info(self, embedding: bool = False) -> dict:
        """로드된 모델의 메모리/GPU 적재 정보."""
        s = self.spec
        if s.backend == "llamacpp":
            from .llamacpp import file_mb, llamacpp_settings, manager
            srv = manager.servers.get(manager.key_for(s, embedding))
            out = {"model_file_mb": file_mb(s.gguf, s.mmproj)}
            if srv and srv.offload:
                out["gpu_layers"] = f"{srv.offload[0]}/{srv.offload[1]}"
                out["gpu_offload_pct"] = round(100 * srv.offload[0] / srv.offload[1], 1) if srv.offload[1] else None
            if srv and srv.mem:
                gpu, host = srv.mem.get("gpu", {}), srv.mem.get("host", {})
                mm = file_mb(s.mmproj) if s.mmproj else None   # 비전 모듈은 메모리 표에 안 잡혀 파일 크기로 추정해 더함
                mm_cpu = "--no-mmproj-offload" in [*(s.args or []), *(llamacpp_settings().get("extra_args") or [])]
                gpu_mm, host_mm = (0, mm or 0) if mm_cpu else (mm or 0, 0)
                out |= {"gpu_mem_mb": (gpu.get("self") or 0) + gpu_mm or None, "mmproj_mb": mm,
                        "mmproj_on": "cpu" if mm_cpu else "gpu",
                        "gpu_model_mb": gpu.get("model"),
                        "gpu_kv_mb": gpu.get("context"), "gpu_compute_mb": gpu.get("compute"),
                        "gpu_device": gpu.get("device"), "host_mem_mb": host.get("self")}
                out["host_mem_mb"] = (host.get("self") or 0) + host_mm or None
                out["total_mem_mb"] = (gpu.get("self") or 0) + (host.get("self") or 0) + (mm or 0)
            return out
        if s.backend != "ollama":
            return {}
        try:
            for m in self.http.get(f"{s.url}/api/ps", timeout=5).json().get("models", []):
                if m.get("name") in (s.model, f"{s.model}:latest"):
                    size, vram = m.get("size", 0), m.get("size_vram", 0)
                    return {"model_mem_mb": round(size / 2**20, 1),
                            "gpu_offload_pct": round(100 * vram / size, 1) if size else None}
        except httpx.HTTPError:
            pass
        return {}

    def unload_others(self, embedding: bool = False) -> None:
        """측정 대상 외의 모델을 내린다 (메모리 측정 오염 방지)."""
        if self.spec.backend == "llamacpp":
            from .llamacpp import manager
            manager.stop_others(self.spec, embedding)
            return
        if self.spec.backend != "ollama":
            return
        try:
            for m in self.http.get(f"{self.spec.url}/api/ps", timeout=5).json().get("models", []):
                if m.get("name") not in (self.spec.model, f"{self.spec.model}:latest"):
                    self.http.post(f"{self.spec.url}/api/generate", json={"model": m["name"], "keep_alive": 0}, timeout=30)
        except httpx.HTTPError:
            pass

    def unload(self, embedding: bool = False) -> None:
        """이 모델을 내린다 (콜드 스타트 측정용)."""
        if self.spec.backend == "llamacpp":
            from .llamacpp import manager
            manager.stop(manager.key_for(self.spec, embedding))
        elif self.spec.backend == "ollama":
            try:
                self.http.post(f"{self.spec.url}/api/generate", json={"model": self.spec.model, "keep_alive": 0}, timeout=30)
            except httpx.HTTPError:
                pass

    # ---------------------------------------------------------------- generate
    def generate(self, prompt: str | None, images: list[bytes] | None = None,
                 system: str | None = None, options: dict | None = None, on_text=None) -> GenResult:
        """on_text: 생성되는 본문 조각을 받을 때마다 호출 (화면 스트리밍용)."""
        opts = {**self.spec.options, **(options or {})}
        load = self.start()
        if self.spec.backend == "ollama":
            g = self._ollama_chat(prompt, images or [], system, opts, on_text)
        else:
            g = self._openai_chat(self.endpoint(), prompt, images or [], system, opts, on_text)
        if load is not None:
            g.load_s = load
        return g

    def _ollama_chat(self, prompt, images, system, opts, on_text=None) -> GenResult:
        msgs = []
        if system:
            msgs.append({"role": "system", "content": system})
        user: dict[str, Any] = {"role": "user", "content": prompt or ""}
        if images:
            user["images"] = [_b64(i) for i in images]
        msgs.append(user)
        body: dict[str, Any] = {"model": self.spec.model, "messages": msgs, "stream": True, "options": opts}
        if self.spec.think is not None:
            body["think"] = self.spec.think

        t0 = time.perf_counter()
        ttft, first, parts, thinks, final = None, None, [], [], {}
        with self.http.stream("POST", f"{self.spec.url}/api/chat", json=body) as r:
            if r.status_code != 200:
                raise BackendError(f"Ollama {r.status_code}: {r.read().decode(errors='ignore')[:300]}")
            for line in r.iter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                if "error" in chunk:
                    raise BackendError(chunk["error"])
                msg = chunk.get("message", {})
                piece, think = msg.get("content", ""), msg.get("thinking", "")
                if (piece or think) and first is None:
                    first = time.perf_counter() - t0
                if think:
                    thinks.append(think)
                if piece:
                    if ttft is None:
                        ttft = time.perf_counter() - t0
                    parts.append(piece)
                    if on_text:
                        on_text(piece)
                if chunk.get("done"):
                    final = chunk
        ns = 1e9
        return GenResult(
            text="".join(parts), wall_s=time.perf_counter() - t0, ttft_s=ttft, first_token_s=first,
            thinking="".join(thinks),
            load_s=final.get("load_duration", 0) / ns if final.get("load_duration") else None,
            prompt_tokens=final.get("prompt_eval_count"), output_tokens=final.get("eval_count"),
            prompt_eval_s=final.get("prompt_eval_duration", 0) / ns if final.get("prompt_eval_duration") else None,
            eval_s=final.get("eval_duration", 0) / ns if final.get("eval_duration") else None,
        )

    def _openai_chat(self, base, prompt, images, system, opts, on_text=None) -> GenResult:
        content: list[dict] = [
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_b64(i)}"}} for i in images
        ]
        if prompt:
            content.append({"type": "text", "text": prompt})
        msgs = []
        if system:
            msgs.append({"role": "system", "content": system})
        msgs.append({"role": "user", "content": content if images else (prompt or "")})
        body: dict[str, Any] = {"model": self.spec.model or self.spec.name, "messages": msgs, "stream": True,
                                "stream_options": {"include_usage": True}}
        if self.spec.backend == "llamacpp":
            body["cache_prompt"] = False          # 반복 실행 시 프롬프트 캐시 재사용 방지 (공정한 측정)
        mapping = {"num_predict": "max_tokens"}   # Ollama 스타일 이름도 허용
        for k, v in opts.items():
            if k != "num_ctx":
                body[mapping.get(k, k)] = v

        t0 = time.perf_counter()
        ttft, first, parts, thinks, usage, timings = None, None, [], [], {}, {}
        with self.http.stream("POST", f"{base}/chat/completions", json=body) as r:
            if r.status_code != 200:
                raise BackendError(f"서버 오류 {r.status_code}: {r.read().decode(errors='ignore')[:300]}")
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                for ch in chunk.get("choices") or []:
                    delta = ch.get("delta") or {}
                    piece, think = delta.get("content") or "", delta.get("reasoning_content") or ""
                    if (piece or think) and first is None:
                        first = time.perf_counter() - t0
                    if think:
                        thinks.append(think)
                    if piece:
                        if ttft is None:
                            ttft = time.perf_counter() - t0
                        parts.append(piece)
                        if on_text:
                            on_text(piece)
                usage = chunk.get("usage") or usage
                timings = chunk.get("timings") or timings   # llama-server 전용
        return GenResult(
            text="".join(parts), wall_s=time.perf_counter() - t0, ttft_s=ttft, first_token_s=first,
            thinking="".join(thinks),
            prompt_tokens=timings.get("prompt_n") or usage.get("prompt_tokens"),
            output_tokens=timings.get("predicted_n") or usage.get("completion_tokens"),
            prompt_eval_s=timings["prompt_ms"] / 1000 if timings.get("prompt_ms") else None,
            eval_s=timings["predicted_ms"] / 1000 if timings.get("predicted_ms") else None,
        )

    # ------------------------------------------------------------------- embed
    def embed(self, texts: list[str]) -> EmbedResult:
        load = self.start(embedding=True)
        t0 = time.perf_counter()
        if self.spec.backend == "ollama":
            r = self.http.post(f"{self.spec.url}/api/embed",
                               json={"model": self.spec.model, "input": texts, "options": self.spec.options})
            if r.status_code != 200:
                raise BackendError(f"Ollama {r.status_code}: {r.text[:300]}")
            j = r.json()
            return EmbedResult(j["embeddings"], time.perf_counter() - t0,
                               load_s=j.get("load_duration", 0) / 1e9 or None,
                               prompt_tokens=j.get("prompt_eval_count"))
        base = self.endpoint(embedding=True)
        r = self.http.post(f"{base}/embeddings", json={"model": self.spec.model or self.spec.name, "input": texts})
        if r.status_code != 200:
            raise BackendError(f"서버 오류 {r.status_code}: {r.text[:300]}")
        j = r.json()
        vecs = [d["embedding"] for d in sorted(j["data"], key=lambda d: d.get("index", 0))]
        return EmbedResult(vecs, time.perf_counter() - t0, load_s=load,
                           prompt_tokens=(j.get("usage") or {}).get("prompt_tokens"))


def list_ollama_models(url: str = DEFAULT_OLLAMA_URL) -> list[str]:
    try:
        return sorted(m["name"] for m in httpx.get(f"{url}/api/tags", timeout=2).json().get("models", []))
    except httpx.HTTPError:
        return []
