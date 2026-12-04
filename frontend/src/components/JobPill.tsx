// 헤더 알약: 지금 하는 작업 1건을 띄우고, 클릭하면 스크롤 목록 드롭다운
import { useEffect, useRef, useState } from 'react'
import type { JobInfo } from '../api/types'
import { Fragment } from 'react'
import { groupJobsByParent, jobBadge, pillPrimaryJob, stageDetail, waitList } from '../lib/jobs'
import { jobTime } from '../lib/format'

interface Props {
  jobs: JobInfo[]        // 진행중 + 읽지 않은 실패 (드롭다운 표시용, 잘린 목록일 수 있음)
  totalActive: number
  connected: boolean
  /** 지금 화면이 따라가는 작업 — 있으면 실행중보다 먼저 보여준다 (보는 중인 대기가 실행중에 묻히지 않게) */
  focusJobId?: string | null
  onOpen: (job: JobInfo | null) => void
  orderJobs?: JobInfo[]  // 대기 순번 계산용 전체 목록 (jobs 가 잘렸으면 순번이 어긋나므로)
  onDismiss?: (job: JobInfo) => void   // 실패 항목 X (읽음 표시 → 알약에서 빠짐)
}

export function JobPill({ jobs, totalActive, connected, focusJobId, onOpen, orderJobs, onDismiss }: Props) {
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
  const first = pillPrimaryJob(jobs, focusJobId)
  const order = orderJobs ?? jobs
  // 대기 뱃지는 전체 대기자 수 (헤더가 대기열 안을 봐도 본인을 빼지 않는다 — 총수가 흔들리면 둔갑해 보임)
  const waiting = waitList(order)
  const waitingIdx = new Map(waitList(order).map((j, i) => [j.job_id, i]))
  // 실패만 남았으면 알약에 빨간 점 + 실패 표시 (X 누르기 전까지 유지)
  const label = first.status === 'failed'
    ? `실패 · ${first.file_name}`
    : `${stageDetail(first)} · ${first.file_name}`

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
            {(() => {
              // 부모별 묶음 (같은 이름 파일이 여러 건이어도 가족끼리 붙는다).
              // 클릭은 자식 UUID 그대로 — 묶음은 표시 전용, 따라가기는 그대로 UUID로.
              let n = 0
              return groupJobsByParent(jobs).map((fam) => (
                <Fragment key={fam.key}>
                  {fam.jobs.length > 1 && (
                    <div className="muted small" aria-hidden="true">
                      {fam.jobs[0].file_name} · {fam.jobs.length}건
                    </div>
                  )}
                  {fam.jobs.map((j) => {
                    const i = n++
                    return (
                      <button key={j.job_id} type="button" className="job-drop-item" role="menuitem"
                        style={{ animationDelay: `${Math.min(i, 8) * 25}ms` }}
                        title={j.status === 'failed' ? (j.error?.message ?? '실패 — 클릭하면 오류 다시 보기') : '클릭하면 해당 작업 화면으로 이동'}
                        onClick={() => { setOpen(false); onOpen(j) }}>
                        <span className={`queue-status ${j.status}`}>{jobBadge(j, waitingIdx.get(j.job_id) ?? -1)}</span>
                        <span className="queue-name">{j.file_name}</span>
                        <span className="muted small">{j.mode === 'sections' ? '구간별' : '기본'}</span>
                        {/* 같은 이름 파일 구분용: 생성 시각 (작업 ID는 툴팁으로) */}
                        <span className="muted small" title={`작업 ID ${j.job_id}`}>{jobTime(j.created_at)}</span>
                        {j.status === 'failed' && onDismiss && (
                          <span className="queue-x" role="button" tabIndex={0} title="알림 지우기 (읽음 표시)"
                            onClick={(e) => { e.stopPropagation(); onDismiss(j) }}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); onDismiss(j) }
                            }}>×</span>
                        )}
                      </button>
                    )
                  })}
                </Fragment>
              ))
            })()}
          </div>
        </div>
      )}
    </div>
  )
}
