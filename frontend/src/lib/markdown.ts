// 저장 텍스트 속 마크다운 표를 찾아 텍스트 조각과 표로 나눈다 (SCR-04 원문 패널)
export type MdSeg =
  | { kind: 'text'; text: string }
  | { kind: 'table'; head: string[]; rows: string[][] }

const isSep = (l: string): boolean => /^\|?[\s:|-]+\|?$/.test(l) && l.includes('-')

function cells(line: string): string[] {
  let t = line.trim()
  if (t.startsWith('|')) t = t.slice(1)
  if (t.endsWith('|') && !t.endsWith('\\|')) t = t.slice(0, -1)
  return (t.match(/(?:\\.|[^|])+/g) ?? []).map((c) => c.replace(/\\\|/g, '|').trim())
}

/** 표가 없으면 텍스트 조각 하나만 돌려준다 (기존 렌더와 동일). */
export function splitTableSegments(src: string): MdSeg[] {
  const lines = src.split('\n')
  const segs: MdSeg[] = []
  let buf: string[] = []
  const flush = (): void => {
    if (buf.length) {
      segs.push({ kind: 'text', text: buf.join('\n') })
      buf = []
    }
  }
  let i = 0
  while (i < lines.length) {
    if (lines[i].includes('|') && i + 1 < lines.length && isSep(lines[i + 1])) {
      flush()
      const head = cells(lines[i])
      i += 2
      const rows: string[][] = []
      while (i < lines.length && lines[i].includes('|') && !isSep(lines[i])) {
        rows.push(cells(lines[i]))
        i++
      }
      segs.push({ kind: 'table', head, rows })
    } else {
      buf.push(lines[i])
      i++
    }
  }
  flush()
  return segs.length ? segs : [{ kind: 'text', text: src }]
}
