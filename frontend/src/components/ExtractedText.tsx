import { useMemo, type ComponentProps } from 'react'
import { parseExtractedText } from '../lib/extractedText'
import { firstOccurrences } from '../lib/keywords'
import { Highlighted } from './Highlighted'

/** 추출 원문 한 페이지: 파이프 표는 table 로, 나머지는 줄바꿈을 살린 글로 보여 주고 키워드를 강조한다. */
export function ExtractedText(props: ComponentProps<typeof Highlighted>) {
  const { text, keywords, firsts: pageFirsts } = props
  // 파싱과 '처음 나온 자리' 계산은 원문·키워드가 바뀔 때만 (칩 선택·깜빡임으로 다시 그릴 때는 재사용)
  const { blocks, texts, offsets, tableNos, allowed } = useMemo(() => {
    const blocks = parseExtractedText(text)
    const texts: string[] = []
    const offsets: number[] = []                   // 블록 i 의 첫 조각이 texts 에서 몇 번째인지
    const tableNos: number[] = []                  // 블록 i 가 몇 번째 표인지 (표만 센다, 글 블록은 0)
    let tables = 0
    for (const b of blocks) {
      offsets.push(texts.length)
      tableNos.push(b.type === 'table' ? ++tables : 0)
      if (b.type === 'text') texts.push(b.text)
      else texts.push(...b.rows.flat())
    }
    const allowed = firstOccurrences(texts, keywords).map((here) =>
      pageFirsts ? new Set([...here].filter((kw) => pageFirsts.has(kw))) : here)
    return { blocks, texts, offsets, tableNos, allowed }
  }, [text, keywords, pageFirsts])

  const piece = (index: number) => <Highlighted {...props} text={texts[index]} firsts={allowed[index]} />
  return <div className="extracted-text">
    {blocks.map((block, i) => {
      if (block.type === 'text') return <div className="pre" key={i}>{piece(offsets[i])}</div>
      const label = `원문 표 ${tableNos[i]}`
      const width = block.rows[0].length
      return <div className="extracted-table-scroll" key={i} tabIndex={0} role="region" aria-label={label}>
        <table className="extracted-table">
          <thead><tr>{block.rows[0].map((_, c) => <th scope="col" key={c}>{piece(offsets[i] + c)}</th>)}</tr></thead>
          <tbody>{block.rows.slice(1).map((row, r) => <tr key={r}>
            {row.map((_, c) => <td key={c}>{piece(offsets[i] + (r + 1) * width + c)}</td>)}
          </tr>)}</tbody>
        </table>
      </div>
    })}
  </div>
}
