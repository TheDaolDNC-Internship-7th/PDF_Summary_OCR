// IF-01 스트리밍(?stream=1) NDJSON 파서. XHR responseText 처럼 누적 텍스트가 들어오면 새 완성 줄만 돌려준다.
export interface ExtractProgress {
  page: number
  pages: number
  step: string
  delta?: string   // IF-02 최종 요약 단계: 생성 중인 JSON 조각
}

export interface StreamFinal {
  done: true
  result?: unknown
  error?: { code?: string; msg_id?: string | null; message?: string; detail?: string }
}

export interface StreamState {
  seen: number   // 지금까지 소비한 누적 텍스트 길이
  buf: string    // 미완성 줄 보관
}

export function newStreamState(): StreamState {
  return { seen: 0, buf: '' }
}

/** 누적 전체 텍스트를 받아 새로 완성된 줄 객체들을 돌려준다. 깨진 줄은 버린다. */
export function pushText(state: StreamState, fullText: string): Record<string, unknown>[] {
  const chunk = fullText.slice(state.seen)
  state.seen = fullText.length
  const parts = (state.buf + chunk).split('\n')
  state.buf = parts.pop() ?? ''
  const out: Record<string, unknown>[] = []
  for (const line of parts) {
    const t = line.trim()
    if (!t) continue
    try {
      out.push(JSON.parse(t) as Record<string, unknown>)
    } catch {
      /* 미완성·깨진 줄 무시 */
    }
  }
  return out
}
