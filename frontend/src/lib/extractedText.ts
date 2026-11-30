export type TextBlock = { type: 'text'; text: string } | { type: 'table'; rows: string[][] }

/** PyMuPDF의 파이프 표만 해석한다. HTML과 나머지 원문은 일반 문자열이다. */
function cells(line: string): string[] | null {
  const value = line.trim()
  if (!value.startsWith('|') || !value.endsWith('|')) return null
  return value.slice(1, -1).split(/(?<!\\)\|/).map((cell) => cell.trim().replace(/\\\|/g, '|'))
}

export function parseExtractedText(text: string): TextBlock[] {
  const lines = text.split('\n')
  const blocks: TextBlock[] = []
  let body: string[] = []
  const flush = () => {
    if (body.length) blocks.push({ type: 'text', text: body.join('\n') })
    body = []
  }
  for (let i = 0; i < lines.length; i++) {
    const header = cells(lines[i])
    const divider = cells(lines[i + 1] ?? '')
    if (!header || !divider || header.length !== divider.length || !divider.every((c) => /^:?-{3,}:?$/.test(c))) {
      body.push(lines[i])
      continue
    }
    flush()
    const rows = [header]
    i++
    while (i + 1 < lines.length) {
      const row = cells(lines[i + 1])
      if (!row || row.length !== header.length) break
      rows.push(row)
      i++
    }
    blocks.push({ type: 'table', rows: rows.map((row) => row.map((cell) => cell.replace(/<br\s*\/?\s*>/gi, '\n'))) })
  }
  flush()
  return blocks
}
