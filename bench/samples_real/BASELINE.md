# 레이아웃 벤치 기준선 (2026-11-30)

하이브리드 파이프라인(fast CPU 경로 + VLM) 실측. 측정기: Apple Silicon, 로컬 모델.
채점: `model_bench/layout_bench.py`. 게이트: `backend/tests/test_layout_bench.py`
(모델 있으면 fast 5종 실행, `PDFBRIEF_LAYOUT_FULL=1`이면 9종 전체).

| 문서 | 경로 | 소요 (전: 무조건 OCR) | 결과 |
|---|---|---|---|
| census_infographic.png | VLM | 246.8s (253.7s) | 15/15 |
| project_roadmap.jpg | VLM | 28.2s (27.2s) | 14/14 |
| bar_chart.png | VLM | 10.5s (10.4s) | 6/6 (차트 빈칸이 기대값 — 미인식 잔존) |
| ko_layout_p1.png | VLM | 6.3s (5.8s) | 6/6 |
| scholarship.hwp | fast | 1.9s (41.7s) | 11/11 |
| scholarship_converted.pdf | fast | 0.2s (37.9s) | 11/11 |
| arch_10p.pdf | fast 9p + VLM 1p | 71.6s (183.8s) | 10/10 |
| ko_report.pdf | fast | 0.1s (12.0s) | 5/5 |
| ko_report_p1_scan.jpg | VLM | 9.5s (7.9s) | 4/4 |
| **합계** | | | **82/82** |

알려진 잔여물: bar_chart 수치 미인식, 페이지-level 오자('돌봉'), 빽빽한 VLM 페이지는 수 분 소요.
이 점수를 깨뜨리면 회귀다 (bar_chart 빈칸 기대값은 판독 성공 시 GT 갱신).

## v0.14 추가 (2026-12-01, dev_lsh 통합)

- `census_infographic.json` 에 `chart_values`(그래프 안에만 있는 값 6개: 60.4%·54.4%·69.1%·64.5%·92.9%·7.1%)를 추가했다.
  위 기준선(82/82)은 이 항목이 없을 때 측정한 값이라, 통합 파이프라인(PyMuPDF 구조 분석 + Surya 1회 판독)으로 다시 측정해 이 표를 갱신한다.
- 실행: `cd backend && PDFBRIEF_LAYOUT_BENCH=1 [PDFBRIEF_LAYOUT_FULL=1] uv run pytest tests/test_layout_bench.py -s`

### 통합 파이프라인 1차 실측 (2026-12-01, M1 Pro, Unlimited-OCR-2 Q6_K + Surya 2.5 Q8_0 1회 판독)

| 문서 | 경로 | 소요 (ojh-sub 기준선) | 결과 | 비고 |
|---|---|---|---|---|
| census_infographic.png | OCR + 그림 9 | **54.5s** (246.8s, Surya 도입 후 74s) | 20/21 | 그래프 값 `chart:*` 6/6 통과. 실패 `blocks:image>=8` → 7: 그림 블록을 Surya 결과로 **바꿔 끼워** 생긴 구조 문제 → 그림 블록을 남기도록 수정(재측정 필요). 그림 9 중 쪽 전체 다시 읽기 18.5s(블록 밖 잉크 35%), 빈 그림 10개 중 8개만 읽음(`max_per_page: 8`) |
| bar_chart.png | OCR + 그림 4 | 14.9s (10.5s) | 14/16 | 수치 10개 모두 통과(이전 기준선은 '차트 빈칸'). 실패 `tables>=2`·`blocks:table>=2` → 1: 3개 차트 중 1개만 표 형태로 나옴 (값은 글로 나옴). **사용자 결정: 표 기대값 2→1** (값은 must_contain 이 검사, 2 는 LM 표 복원 기준이었음) |
| project_roadmap.jpg | OCR + 그림 2 | 24.2s (28.2s) | 14/14 | |
| ko_layout_p1.png | OCR | 11.8s (6.3s) | 6/6 | |
| ko_report_p1_scan.jpg | OCR | 14.3s (9.5s) | 4/4 | |
| arch_10p.pdf | 텍스트 10쪽 | **2.4s** (71.6s) | 10/10 | 표를 마크다운으로 (D17). ojh-sub 는 도표 1쪽을 VLM 으로 |
| scholarship.hwp | 변환 + 텍스트 | 2.1s (1.9s) | 11/11 | |
| scholarship_converted.pdf | 텍스트 | 0.3s (0.2s) | 11/11 | |
| ko_report.pdf | 텍스트 | 0.2s (0.1s) | 5/5 | |
| **합계** | | 전체 2분 5초 | **95/98** (census 구조 문제 수정 전) | |

**재측정 (같은 날, 수정 후)**: census_infographic **21/21, 55.0s** (그림 블록 유지 수정), bar_chart **16/16, 14.3s** (표 기대값 1) → **9종 전체 통과 (100/100)**.

이미지 문서의 OCR 자체 시간은 Unlimited Q6_K(이쪽) vs Q4_K(기준선) 차이도 섞여 있다.
