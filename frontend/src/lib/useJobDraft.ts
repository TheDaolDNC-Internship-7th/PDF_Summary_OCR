// 따라가기용 최종 요약 실시간 꼬리. WS(0.5초)·폴링(2초) 뭉텅이를 80ms 꼬리 폴링으로 메운다.
// 구독한 컴포넌트만 다시 렌더되므로 App 전체를 12Hz로 돌리지 않는다.
import { useEffect, useState } from 'react'
import { ApiError, api } from '../api/client'
import { POLICY } from './policy'

const TAIL_MS = POLICY.draftTailTickMs

export function useJobDraft(jobId: string | undefined, timeoutMs: number): string {
  const [draft, setDraft] = useState('')
  useEffect(() => {
    // 슬롯(작업)이 바뀌면 이전 작업의 꼬리를 먼저 비운다 — 같은 문서의 다른 방식이
    // 나란히 돌 때 토글 직후 남의 생성 중 요약문이 같은 화면처럼 보이는 오염 방지
    setDraft('')
    if (!jobId) return
    let alive = true
    let since = 0
    let acc = ''
    // 서버가 응답하는 한 계속 따라간다 — 서버 침묵이 timeoutMs 를 넘길 때만 멈춘다.
    // (서버가 기한을 넘기면 스스로 실패로 닫고 done 을 보내므로, 응답만 오면 기다려도 된다)
    let deadline = Date.now() + timeoutMs
    ;(async () => {
      for (;;) {
        if (!alive || Date.now() > deadline) return
        try {
          const t = await api.jobDraftTail(jobId, since, { timeoutMs: POLICY.draftTailRequestMs })
          if (!alive) return
          deadline = Date.now() + timeoutMs
          acc = t.len < since ? t.text : acc + t.text   // 잘림·재시작이면 통째로 교체
          since = t.len
          const snap = acc
          setDraft(snap)
          if (t.done) return
        } catch (e) {
          if (e instanceof ApiError && (e.code === 'HTTP_404' || e.code === 'NOT_FOUND')) return   // 없는 작업이면 폴링 중단
          /* 다음 틱에 재시도 */
        }
        await new Promise((r) => setTimeout(r, TAIL_MS))
      }
    })()
    return () => { alive = false }
  }, [jobId, timeoutMs])
  return draft
}
