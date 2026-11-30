import type { ComponentProps } from 'react'
import { parseExtractedText } from '../lib/extractedText'
import { firstOccurrences } from '../lib/keywords'
import { Highlighted } from './Highlighted'

export function ExtractedText(props: ComponentProps<typeof Highlighted>) {
  const blocks = parseExtractedText(props.text)
  const texts = blocks.flatMap((b) => b.type === 'text' ? [b.text] : b.rows.flat())
  const firsts = firstOccurrences(texts, props.keywords)
  const highlighted = texts.map((text, index) => {
    const here = firsts[index]
    const allowed = props.firsts ? new Set([...here].filter((kw) => props.firsts!.has(kw))) : here
    return <Highlighted key={index} {...props} text={text} firsts={allowed} />
  })
  const offsets = blocks.map((_, i) => blocks.slice(0, i).reduce((n, b) => n + (b.type === 'text' ? 1 : b.rows.flat().length), 0))
  return <div className="extracted-text">
    {blocks.map((block, i) => block.type === 'text'
      ? <div className="pre" key={i}>{highlighted[offsets[i]]}</div>
      : <div className="extracted-table-scroll" key={i} tabIndex={0} role="region" aria-label={`원문 표 ${i + 1}`}>
          <table className="extracted-table" aria-label={`원문 표 ${i + 1}`}>
            <thead><tr>{block.rows[0].map((_, c) => <th scope="col" key={c}>{highlighted[offsets[i] + c]}</th>)}</tr></thead>
            <tbody>{block.rows.slice(1).map((row, r) => <tr key={r}>
              {row.map((_, c) => <td key={c}>{highlighted[offsets[i] + (r + 1) * block.rows[0].length + c]}</td>)}
            </tr>)}</tbody>
          </table>
        </div>)}
  </div>
}
