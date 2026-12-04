// 전역 타이밍·기한 정책 (지시 9: 매직넘버 단일화).
// 서버가 기한의 주인이다 (jobs.timeout_s·stuck_timeout_s — backend/config.yaml).
// 프론트 숫자는 "서버 기한을 따라가기 위한 여유·간격"만 둔다. 초 단위는 여기서 ms 로 바꿔 쓴다.
export const POLICY = {
  /** 서버 job_timeout_s 에 얹는 프론트 대기 여유 (초). WS 뭉치·스케줄 지연분. */
  serverSlackS: 60,
  /** 업로드 HTTP 전송 타임아웃 (추출 대기는 waitForJobLink 가 서버 기한으로). */
  uploadTimeoutMs: 120_000,
  /** WS 재연결 백오프 시작·상한. */
  wsRetryBaseMs: 2_000,
  wsRetryMaxMs: 30_000,
  /** 문서 연결 대기(waitForJobLink) 폴링 간격. 차례를 받으면 실행 기한이 리셋된다. */
  linkPollMs: 1_000,
  /** 따라가기 꼬리(draft-tail) 1회 요청 타임아웃·틱. */
  draftTailRequestMs: 10_000,
  draftTailTickMs: 80,
  /** 토스트 자동 닫힘. */
  toastMs: 2_500,
  /** 목록 탭 자동 새로고침 쿨다운. */
  listRefreshCooldownMs: 5_000,
  /** 본 세션에 뜬 완료 알림 중복 방지 상한. */
  seenCap: 200,
  /** WS가 끊겼을 때 HTTP 로 스냅샷을 메우는 간격 (ms). 붙어 있을 땐 쉬고, 끊겼을 때만 돈다. */
  jobsBackupMs: 3_000,
  /** 제어 호출 상한 (ms). 시작·따라가기 경로의 짧은 API 호출(process·등록·조회·원본)에 건다.
   *  무제한 대기가 run 을 영원히 붙잡아 가드 키가 안 풀리는 것 방지. 서버 기한(수 분)보다 짧게. */
  apiTimeoutMs: 120_000,
  /** 시작 중복 가드 키 수명 (ms). 등록(작업 UUID 확보)되면 키를 바로 지우므로 평소엔 수 초만 산다.
   *  등록 전 단계가 이 시간을 넘기면 만료된 것으로 보고 무시한다 (무기한 "이미 대기중" 방지). */
  runGuardTtlMs: 90_000,
  /** 선택 시점 적재 응답 대기 상한 (ms). 응답 없이 멈춘 적재를 하염없이 기다리면
   *  시작이 무한로딩처럼 보인다 — 만료되면 적재 만료로 보고 직접 올리기로 진행한다. */
  stageWaitMs: 30_000,
} as const

/** 구 서버(job_timeout_s 없음)용 대기 추측식. 신 서버는 waitMs 가 서버 기한을 따른다.
 *  mult: 구간별 10 (구간마다 LLM 호출) · 기본 3. 여유는 serverSlackS 로 통일. */
export function legacyWaitMs(aiTimeoutS: number, mult: number): number {
  return (aiTimeoutS * mult + POLICY.serverSlackS) * 1_000
}
