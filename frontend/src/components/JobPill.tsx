// 헤더 알약: 지금 하는 작업 1건을 띄우고, 클릭하면 스크롤 목록 드롭다운
import { useEffect, useRef, useState } from 'react'
import type { JobInfo } from '../api/types'
import { jobBadge, stageDetail, waitList } from '../lib/jobs'

interface Props {
  jobs: JobInfo[]        // 진행중(업로드·추출·대기·실행) 우선, 생성순
  totalActive: number
  connected: boolean
  onOpen: (job: JobInfo | null) => void
}

export function JobPill({ jobs, totalActive, connected, onOpen }: Props) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDown = (e: PointerEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  if (jobs.length === 0) return null
  const running = jobs.find((j) => j.status === 'running')
  const first = running ?? jobs[0]
  const waiting = waitList(jobs).filter((j) => j.job_id !== first.job_id)
  const waitingIdx = new Map(waitList(jobs).map((j, i) => [j.job_id, i]))
  const label = `${stageDetail(first)} · ${first.file_name}`

  return (
    <div className="job-pill-slot" ref={box}>
      <button type="button" className="job-pill" aria-haspopup="menu" aria-expanded={open}
        title={totalActive > 0 ? `요약 작업 ${totalActive}건 진행중 — 클릭하면 목록` : '요약 작업 목록'}
        onClick={() => setOpen((v) => !v)}>
        <span className={`job-dot ${first.status}`} aria-hidden="true" />
        <span className="job-pill-name">{label}</span>
        {waiting.length > 0 && <span className="job-pill-queue">대기 {waiting.length}</span>}
      </button>
      {open && (
        <div className="job-drop" role="menu">
          <div className="job-drop-head">
            <strong>요약 작업 {totalActive > 0 ? `${totalActive}건 진행중` : ''}</strong>
            <span className={`queue-dot ${connected ? 'on' : 'off'}`}>{connected ? '● 실시간' : '○ 연결 중'}</span>
          </div>
          <div className="job-drop-list">
            {jobs.map((j, i) => (
              <button key={j.job_id} type="button" className="job-drop-item" role="menuitem"
                style={{ animationDelay: `${Math.min(i, 8) * 25}ms` }}
                title="클릭하면 해당 작업 화면으로 이동"
                onClick={() => { setOpen(false); onOpen(j) }}>
                <span className={`queue-status ${j.status}`}>{jobBadge(j, waitingIdx.get(j.job_id) ?? -1)}</span>
                <span className="queue-name">{j.file_name}</span>
                <span className="muted small">{j.mode === 'sections' ? '구간별' : '기본'}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
