// 저장 텍스트 속 마크다운 표를 찾아 텍스트 조각과 표로 나눈다 (SCR-04 원문 패널)
export type MdSeg = { kind: 'text'; text: string } | { kind: 'table'; head: string[]; rows: string[][] }

/** PyMuPDF의 파이프 표만 해석한다. HTML과 나머지 원문은 일반 문자열이다. */
function cells(line: string): string[] | null {
  let value = line.trim()
  if (!value.includes('|')) return null
  if (value.startsWith('|')) value = value.slice(1)
  if (value.endsWith('|') && !value.endsWith('\\|')) value = value.slice(0, -1)
  return value.split(/(?<!\\)\|/).map((cell) => cell.trim().replace(/\\\|/g, '|'))
}

const BR = /<br\s*\/?\s*>/gi

/** 키워드 위치 계산용 원문: 셀 줄바꿈 표시(<br>)를 줄바꿈으로, 이스케이프한 \\| 를 | 로 (화면에 보이는 글자와 맞춘다) */
export function plainText(text: string): string {
  return text.replace(BR, '\n').replace(/\\\|/g, '|')
}

export function splitTableSegments(text: string): MdSeg[] {
  const lines = text.split('\n')
  const blocks: MdSeg[] = []
  let body: string[] = []
  let afterTable = false
  const flush = (beforeTable: boolean) => {
    // 백엔드는 표 앞뒤에 빈 줄을 하나씩 둔다. 표 여백은 CSS 가 맡으므로 표에 붙은 빈 줄만 걷어낸다.
    if (beforeTable) while (body.length && !body[body.length - 1].trim()) body.pop()
    if (body.length) blocks.push({ kind: 'text', text: body.join('\n') })
    body = []
  }
  for (let i = 0; i < lines.length; i++) {
    const header = cells(lines[i])
    const divider = cells(lines[i + 1] ?? '')
    if (!header || !divider || header.length !== divider.length || !divider.every((c) => /^:?-{3,}:?$/.test(c))) {
      if (!(afterTable && !body.length && !lines[i].trim())) body.push(lines[i])
      continue
    }
    flush(true)
    afterTable = true
    const rows = [header]
    i++
    while (i + 1 < lines.length) {
      const row = cells(lines[i + 1])
      if (!row || row.length !== header.length) break
      rows.push(row)
      i++
    }
    const converted = rows.map((row) => row.map((cell) => cell.replace(BR, '\n')))
    blocks.push({ kind: 'table', head: converted[0], rows: converted.slice(1) })
  }
  flush(false)
  return blocks.length ? blocks : [{ kind: 'text', text }]
}
