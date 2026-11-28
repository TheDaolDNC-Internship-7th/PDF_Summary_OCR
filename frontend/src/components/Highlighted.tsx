// 텍스트 안의 키워드를 분류 색(또는 굵게)으로 표시
import type { ReactNode } from 'react'
import type { Keyword } from '../api/types'
import { segment } from '../lib/keywords'

interface Props {
  text: string
  keywords: Keyword[]
  colors?: Map<string, { bg: string; fg: string }>
  mode?: 'color' | 'bold'
  selected?: number | null              // 이 키워드만 강조, 나머지는 흐리게
  /** 키워드가 처음 나온 자리마다 호출 — 반환값을 바로 뒤에 붙인다 (번호 표식 등) */
  afterFirst?: (kw: number) => ReactNode
  /** 처음 나온 자리에 붙일 id (스크롤 대상) */
  firstId?: (kw: number) => string
  /** 이 텍스트 안에서 '처음 나온 자리' 처리를 할 키워드 (여러 문단에 걸친 판단은 firstOccurrences 로 미리 계산) */
  firsts?: Set<number>
  flash?: number | null                 // 이 키워드의 첫 자리를 잠깐 깜빡임 (위치 이동 표시)
}

export function Highlighted({ text, keywords, colors, mode = 'color', selected = null, afterFirst, firstId, firsts, flash = null }: Props) {
  const done = new Set<number>()          // 이 렌더 안에서만 쓰는 지역 상태 (렌더가 반복돼도 같은 결과)
  return (
    <>
      {segment(text, keywords).map((s, i) => {
        if (s.kw === null) return <span key={i}>{s.text}</span>
        if (mode === 'bold') return <strong key={i}>{s.text}</strong>
        const k = keywords[s.kw]
        const c = colors?.get(k.category)
        const isFirst = (firsts ? firsts.has(s.kw) : true) && !done.has(s.kw)
        if (isFirst) done.add(s.kw)
        const dim = selected !== null && selected !== s.kw
        return (
          <span key={i}>
            <mark
              id={isFirst && firstId ? firstId(s.kw) : undefined}
              className={`kw${dim ? ' dim' : ''}${selected === s.kw ? ' on' : ''}${isFirst && flash === s.kw ? ' flash' : ''}`}
              style={{ background: c?.bg, color: c?.fg }}
              title={`${k.category} · ${k.word}`}
            >
              {s.text}
            </mark>
            {isFirst && afterFirst?.(s.kw)}
          </span>
        )
      })}
    </>
  )
}
