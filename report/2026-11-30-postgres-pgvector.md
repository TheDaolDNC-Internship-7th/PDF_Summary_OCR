# 2026-11-30 DB 전환: SQLite → PostgreSQL 16 + pgvector (v0.06 예정)

## 체크리스트
- [x] 산출물 확인: 물리 ERD(260, 컬럼 정의), 아키텍처 정의서(220), 운영자 매뉴얼(530), 시퀀스·프로그램 목록의 DF/MIG 항목
- [x] `backend/schema.sql` — ERD 3장 그대로: IDENTITY PK, CHECK(file_type·source·llm·양수), JSONB(array), INTEGER[], VECTOR(1024),
      FK ON DELETE CASCADE, 인덱스(created_at, trgm GIN 3, pages GIN, model, HNSW cosine), 확장 vector·pg_trgm
- [x] `app/db.py` psycopg 3 + psycopg_pool + pgvector 어댑터, 함수 형태 유지 (라우터·서비스 변경 최소)
- [x] 목록 검색 ILIKE 이스케이프 (DF-04 / MIG-05), 목록·유사 검색의 문서별 반복 조회 제거
- [x] 유사 검색 pgvector `<=>` + HNSW, 문서 기준은 `AVG(embedding)`, 임베딩 차원 사전 검사, 가짜 AI 임베딩 1024차원
- [x] 컬럼 길이 초과 잘라 저장(키워드·분류·파일명·모델명), TIMESTAMPTZ → 현지 시각 문자열
- [x] DB 접속 실패: 시작 시 이유 로그 후 중단 / 실행 중 503 MSG-05 (OperationalError, PoolTimeout)
- [x] `.env` DATABASE_URL (config.yaml 에 비밀번호 두지 않음), `.env.example` 갱신
- [x] 테스트 DB 분리 (MIG-09): `PDFBRIEF_TEST_DATABASE_URL`, 이름 `_test` 강제, 테스트마다 TRUNCATE, 없으면 이유 표시 후 skip
- [x] Postgres 전용 테스트 9건 (이스케이프, CHECK·CASCADE, 길이 제한, 시각, 벡터 차원·HNSW 존재, DB 끊김 MSG-05, 접속 실패 메시지, SQLite 이전)
- [x] SQLite → PostgreSQL 이전 스크립트 `app.migrate_sqlite` (ID 유지·identity 재설정·재실행 안전·차원 다른 청크 건너뜀)
- [x] 실제 SQLite 데이터 **복사본**을 테스트 DB 로 이전해 확인 후 비움 (원본 미변경)
- [x] README·ARCHITECTURE(D12, ERD 표)·PRD·DEV_PLAN·DEVLOG·CLAUDE.md

## 요약
**무엇을**: 팀이 정한 DB(PostgreSQL + pgvector)로 백엔드 저장소를 바꿨다. API 형식은 그대로라 프론트엔드 변경은 없다.

**왜 이렇게**: 아키텍처 정의서·물리 ERD·운영자 매뉴얼이 이미 전환 후 구조(이미지·컨테이너 이름·포트·.env·인덱스·테스트 DB)를 정해두어 그대로 따랐다.
검색은 DB 가 맡도록(아키텍처 정의서 4.1) 목록은 pg_trgm, 유사 검색은 HNSW 를 쓴다.

## 검증 결과
테스트용 컨테이너 `pdfbrief-test-db` (pgvector/pgvector:pg16 → PostgreSQL 16.16, pgvector 0.8.7, pg_trgm 1.6, 127.0.0.1:55432) 에서:

| 범위 | 결과 |
|---|---|
| backend pytest | **41 passed** (기존 32 + Postgres 9) · 테스트 DB 미설정 시 12 passed / 29 skipped(이유 표시) · `_test` 아닌 DB 지정 시 거부 |
| 화면 스모크 (Postgres + 가짜 AI) | 23/23 |
| SQLite 이전 (실데이터 복사본) | 문서 1·키워드 7·청크 3(1024차원) 이전 확인 |
| bench 테스트 | 영향 없음 |

## 산출물과 맞지 않는 점 (확인 필요)
1. **ERD 다이어그램(슬라이드 1)** chunks.embedding 이 `VARCHAR(1024)` — 컬럼 정의(슬라이드 8)는 `VECTOR(1024)`. 구현은 VECTOR.
2. ERD **슬라이드 7이 슬라이드 6(keywords)과 중복**. 다이어그램의 `Conclusion`·`Llm`·`Model` 대문자 표기 (컬럼 정의는 소문자).
3. 아키텍처 정의서·매뉴얼이 가리키는 **'ERD 문서 03_ERD' 9장 MIG-01~09 와 DDL 부록이 저장소에 없음**. 확인된 MIG-01(db.py 전환)·05(이스케이프)·09(테스트 DB)는
   반영했고, 나머지 MIG 항목은 문서를 보고 대조 필요.
4. 운영자 매뉴얼의 `docker cp schema.sql … psql -f` 단계는 백엔드 자동 적용으로 선택 사항이 됨. 매뉴얼의 'v0.05 는 SQLite' 안내·DB 전환 전/후 구분 문구 갱신 필요.
5. 아키텍처 정의서 GAP(DB 전환 미구현)·시퀀스 다이어그램의 `→ SQLite` 표기 갱신 필요.

## 남은 이슈
- 운영 DB `pdfbrief-db` 생성과 기존 데이터 이전은 사용자가 (비밀번호 직접 설정): README '1. 설치 → DB 만들기'
- 테스트 컨테이너 `pdfbrief-test-db` 는 작업 후 삭제함 (아래 참고)
- DF-01(임베딩 색인 실패 `batch size: 512`)은 DB 와 무관 — 별도 수정 필요 (bge-m3 서버의 `-b/-ub` 를 키우거나 청크를 줄이기)
- 임베딩 모델을 1024차원이 아닌 모델로 바꾸면 `chunks.embedding` 타입 변경 + 재색인 필요

## 추가 — 운영 DB 생성 (사용자 요청)
- [x] `docker run` 이 `address already in use (5432)` 로 실패 → 원인: `/Library/PostgreSQL/17` (EDB 설치형, `postgres` 계정으로 실행 중)이 5432 사용.
      다른 프로젝트가 쓸 수 있어 중지하지 않음
- [x] 시작 못 한 `pdfbrief-db`(Created 상태, 데이터 없음) 삭제 후 **127.0.0.1:5434** 로 재생성 (볼륨 `pdfbrief-pgdata` 동일), `pdfbrief_test` 생성
- [x] `backend/.env` 작성 (DATABASE_URL, PDFBRIEF_TEST_DATABASE_URL — 5434)
- [x] pytest 41 passed (`.env` 의 테스트 DB 사용)
- [x] `app.migrate_sqlite` 로 SQLite → pdfbrief 이전: 문서 1, 키워드 7, 청크 3 / vector 0.8.7, pg_trgm 1.6
- [x] README: 포트 충돌 시 포트 변경 안내 + 문제 해결 표
- 산출물 반영 필요: 운영자 매뉴얼(530)의 DB 생성 절차·PRB 표에 '5432 사용 중이면 다른 포트' 추가
