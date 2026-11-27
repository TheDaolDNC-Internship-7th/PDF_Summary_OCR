"""임베딩 모델 단위 테스트: 한국어(+영어) 질의 → 문단 검색 정확도."""
import pytest

from model_bench.backends import Client
from model_bench.metrics import cosine
from model_bench.tasks import run_embedding

pytestmark = pytest.mark.model


def test_embedding_retrieval(embed_spec, cfg, record, require):
    require(embed_spec)
    rec = run_embedding(embed_spec, cfg=cfg, record=record)
    assert rec["ok"], rec["error"]
    m = rec["metrics"]
    print(f"\n[{embed_spec.name}] {m}\n{rec['resources']}")

    k = cfg["embedding"].get("top_k", 3)
    assert m["dim"] > 0
    assert m[f"recall@{k}"] >= cfg["embedding"].get("min_recall_at_k", 0.6)


def test_embedding_semantic_order(embed_spec, require):
    """의미가 같은 문장 쌍이 무관한 문장보다 가까워야 한다 (기본 sanity)."""
    require(embed_spec)
    v = Client(embed_spec).embed(["회의가 내일 오후 3시로 연기되었습니다.",
                                  "미팅이 다음날 15시로 미뤄졌어요.",
                                  "고양이는 하루에 열두 시간 이상 잔다."]).vectors
    assert cosine(v[0], v[1]) > cosine(v[0], v[2])
