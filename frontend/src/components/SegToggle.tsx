// 두 옵션 토글 (기본 ↔ 구간별, 키워드 ↔ 유사문서 …): 선택된 라벨을 실측해 thumb가 늘었다 줄었다 하며 미끄러짐
import { useId, useLayoutEffect, useRef, useState } from 'react'
import type { SegOption } from '../lib/seg'

interface Props {
  options: [SegOption, SegOption]
  value: string
  disabled?: boolean
  onChange: (v: string) => void
}

export function SegToggle({ options, value, disabled, onChange }: Props) {
  const name = useId()
  const segRef = useRef<HTMLFieldSetElement>(null)
  const refA = useRef<HTMLLabelElement>(null)
  const refB = useRef<HTMLLabelElement>(null)
  const [thumb, setThumb] = useState({ left: 0, width: 0 })
  useLayoutEffect(() => {
    const seg = segRef.current
    const target = value === options[0].value ? refA.current : refB.current
    if (!seg || !target) return
    const update = () => setThumb({ left: target.offsetLeft, width: target.offsetWidth })
    update()
    const ro = new ResizeObserver(update)
    ro.observe(seg)
    ro.observe(target)
    return () => ro.disconnect()
  }, [value, options])
  const [a, b] = options
  return (
    <fieldset ref={segRef} className="seg" disabled={disabled} aria-label={a.label + ' / ' + b.label}>
      <span className="seg-thumb" aria-hidden="true" style={thumb.width > 0 ? { left: thumb.left, width: thumb.width } : { opacity: 0 }} />
      <label ref={refA} title={a.title}>
        <input type="radio" name={name}
          checked={value === a.value} onChange={() => onChange(a.value)} />
        {a.label}
      </label>
      <label ref={refB} title={b.title}>
        <input type="radio" name={name}
          checked={value === b.value} onChange={() => onChange(b.value)} />
        {b.label}
      </label>
    </fieldset>
  )
}
