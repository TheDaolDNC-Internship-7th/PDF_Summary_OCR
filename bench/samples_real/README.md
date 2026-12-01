# samples_real — 실문서 레이아웃 벤치 코퍼스

Datalab OmniParseBench식 PASS/FAIL 회귀 벤치용 실문서 모음. 합성 샘플(`../samples/`)은
정확도가 포화되어 변별력이 없으므로, 실제 문서로 텍스트·읽기순서·표·블록을 검사한다.

## 문서 (개인정보 없음 확인, 2026-11-30)

| 파일 | 종류 | 내용 |
|---|---|---|
| census_infographic.png | 인포그래픽 | 2025 인구주택총조사 (2단·표·차트·그림) |
| project_roadmap.jpg | 스캔/캡처 | 프로젝트 로드맵 (글머리·로드맵 표·UI 캡처) |
| bar_chart.png | 차트 캡처 | 막대 차트 (알려진 미인식 케이스) |
| ko_layout_p1.png (+ .gt.txt) | 합성 | 2단+표, CER 계산용 정답 포함 |
| scholarship.hwp | HWP 실문서 | 장학금 공지 (표+본문, rhwp 필요) |
| scholarship_converted.pdf | 변환 PDF | 위 HWP의 변환본 (HWP 없이 PDF 경로만 시험) |
| arch_10p.pdf | 디지털 PDF 10쪽 | 아키텍처 정의서 (표 다수) |
| ../samples/ko_report.pdf | 디지털 PDF | 기존 샘플 재사용 (GT 포함) |
| ../samples/ko_report_p1_scan.jpg | 스캔본 | 기존 샘플 재사용 (GT 포함) |

## 채점

- 기대값: `expected/<stem>.json` (포함 문구·순서·최소 블록/표 수·CER 상한·시간 상한)
- 채점기: `model_bench/layout_bench.py` (`check_record`)
- 기준선: [BASELINE.md](BASELINE.md) (현행 무조건-OCR 파이프라인 실측)

```bash
cd bench && uv run python -c "
from pathlib import Path
from model_bench.layout_bench import check_record, load_expected
# rec = extract(...) 결과 페이지 목록
print(check_record(pages, load_expected('samples_real/expected/census_infographic.json'),
                   Path('samples_real/expected'), took_s=...))"
```
