// 좌우 크기 조절 막대: 오른쪽으로 끌면 왼쪽(미리보기)이 커지고, 왼쪽으로 끌면 작아진다.
// 키보드 ←/→ 로도 조절, 더블클릭하면 기본 폭으로.
import { useRef, type KeyboardEvent, type PointerEvent } from 'react'

interface Props {
  width: number
  min: number
  max: number
  defaultWidth: number
  onChange: (w: number) => void
}

const STEP = 40

export function Splitter({ width, min, max, defaultWidth, onChange }: Props) {
  const start = useRef<{ x: number; w: number } | null>(null)
  const clamp = (w: number) => Math.round(Math.min(max, Math.max(min, w)))

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    e.preventDefault()
    start.current = { x: e.clientX, w: width }
    e.currentTarget.setPointerCapture(e.pointerId)       // 막대 밖으로 나가도 계속 끌림
    document.body.classList.add('resizing')
  }
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    if (start.current) onChange(clamp(start.current.w + e.clientX - start.current.x))
  }
  const end = () => {
    start.current = null
    document.body.classList.remove('resizing')
  }
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'ArrowRight') onChange(clamp(width + STEP))
    else if (e.key === 'ArrowLeft') onChange(clamp(width - STEP))
    else if (e.key === 'Home') onChange(min)
    else if (e.key === 'End') onChange(max)
    else return
    e.preventDefault()
  }

  return (
    <div
      className="splitter"
      role="separator"
      aria-orientation="vertical"
      aria-label="미리보기 크기 조절"
      aria-valuenow={width}
      aria-valuemin={min}
      aria-valuemax={max}
      tabIndex={0}
      title="끌어서 미리보기 크기 조절 (더블클릭: 기본 크기)"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={end}
      onPointerCancel={end}
      onDoubleClick={() => onChange(clamp(defaultWidth))}
      onKeyDown={onKeyDown}
    >
      <span className="grip" />
    </div>
  )
}
