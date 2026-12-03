// IF-02 ?stream=1 의 최종 요약 조각({delta})을 이어 붙인 '덜 완성된 JSON' 에서 화면에 보일 부분만 꺼낸다.
export interface DraftSummary { overview: string; points: { title: string; description: string }[] }

/** start 위치의 문자열 값을 읽는다. 닫는 따옴표가 아직 안 왔으면 지금까지 온 만큼 */
function readString(raw: string, start: number): string {
  let out = ''
  for (let i = start; i < raw.length; i++) {
    const c = raw[i]
    if (c === '"') return out
    if (c !== '\\') { out += c; continue }
    const n = raw[++i]
    if (n === undefined) break
    if (n === 'u') { const hex = raw.slice(i + 1, i + 5); if (hex.length < 4) break; out += String.fromCharCode(parseInt(hex, 16)); i += 4 }
    else out += ({ n: '\n', t: '\t', r: '' } as Record<string, string>)[n] ?? n
  }
  return out
}

// 백엔드 정리(summarize._INLINE_MARKER)와 같은 문서 구조 표시 — 최종 결과처럼 미리보기에서도 지운다
const MARKER = /\[(제목|본문|표|그림|차트|수식|목록|그림 설명|머리글|바닥글)\]\s?/g

/** "key": " 뒤의 값들을 나온 순서대로 */
function values(raw: string, key: string): string[] {
  const re = new RegExp(`"${key}"\\s*:\\s*"`, 'g')
  return [...raw.matchAll(re)].map((m) => readString(raw, m.index + m[0].length).replace(MARKER, ''))
}

export function partialSummary(raw: string): DraftSummary {
  const points = raw.includes('"key_points"') ? raw.slice(raw.indexOf('"key_points"')) : ''
  const titles = values(points, 'title')
  const descs = values(points, 'description')
  return { overview: values(raw, 'overview')[0] ?? '', points: titles.map((title, i) => ({ title, description: descs[i] ?? '' })) }
}
