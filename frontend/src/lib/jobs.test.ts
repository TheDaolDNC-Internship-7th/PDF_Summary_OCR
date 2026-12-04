import { describe, expect, it } from 'vitest'
import { groupJobsByParent, isFollowableJob, isPillJob, jobBadge, jobParentKey, jobsByDoc, jobsSnapshotDiff, parentMark, pillPrimaryJob, siblingSyncAllowed, stageVerb, toggleDocId, visibleJobs, waitIndex, waitList } from './jobs'
import type { JobInfo } from '../api/types'

const j = (over: Partial<JobInfo> = {}): JobInfo => ({
  job_id: 'a', document_id: 1, file_name: 'r.pdf', content_hash: null, mode: 'default', llm: 'local',
  status: 'queued', progress: null, result: null, error: null,
  created_at: 1, queued_at: null, started_at: null, finished_at: null, ...over,
})

describe('jobs helpers', () => {
  it('스냅샷 diff: 새 작업·상태 변경·문서 연결만 true', () => {
    const prev = new Map<string, string>()
    const a = j({ job_id: 'a', status: 'queued', document_id: null })
    expect(jobsSnapshotDiff(prev, [a])).toBe(true)          // 새 작업
    expect(jobsSnapshotDiff(prev, [a])).toBe(false)        // 변화 없음
    const aRun = { ...a, status: 'running' as const }
    expect(jobsSnapshotDiff(prev, [aRun])).toBe(true)      // 상태 변경
    const aDoc = { ...aRun, document_id: 7 }
    expect(jobsSnapshotDiff(prev, [aDoc])).toBe(true)      // 문서 연결
    expect(jobsSnapshotDiff(prev, [aDoc])).toBe(false)
    expect(jobsSnapshotDiff(prev, [])).toBe(false)          // 사라짐은 조용히 정리
    expect(prev.size).toBe(0)
  })

  it('문서별 목록은 진행중 작업을 문서에 묶는다', () => {
    const m = jobsByDoc([
      j({ job_id: 'a', status: 'running', document_id: 1 }),
      j({ job_id: 'b', status: 'queued', document_id: 1 }),
      j({ job_id: 'u', status: 'uploading', document_id: null }),
      j({ job_id: 'd', status: 'done', document_id: 2 }),
    ])
    expect(m.get(1)?.map((x) => x.job_id)).toEqual(['a', 'b'])
    expect(m.has(2)).toBe(false)   // 완료분은 목록 뱃지 대상이 아님
  })

  it('서버 작업 분류: 알약은 업로드부터, 이어보기는 문서 연결된 요약만', () => {
    expect(isPillJob(j({ status: 'uploading', document_id: null }))).toBe(true)
    expect(isPillJob(j({ status: 'extracting', document_id: null }))).toBe(true)
    expect(isPillJob(j({ status: 'extracted' }))).toBe(false)
    expect(isPillJob(j({ status: 'queued' }))).toBe(true)
    expect(isFollowableJob(j({ status: 'uploading', document_id: null }))).toBe(false)
    expect(isFollowableJob(j({ status: 'queued' }))).toBe(true)
    expect(stageVerb(j({ status: 'uploading', progress: null }))).toBe('업로드중')
    expect(stageVerb(j({ status: 'extracting', progress: { stage: 'extracting', step: 'convert' } }))).toBe('추출중')
    // 문서 없는 업로드 작업은 이어보기 대상에서 제외
    expect(isFollowableJob(j({ job_id: 'u', status: 'uploading', document_id: null }))).toBe(false)
    expect(isFollowableJob(j({ job_id: 'q', status: 'queued', document_id: 7 }))).toBe(true)
  })

  it('대기·구간 뱃지', () => {
    // 병합 후 형식 (IF-02 ?stream=1 과 같은 step/page/pages)
    expect(jobBadge(j({ status: 'running', progress: { stage: 'summarizing', step: 'section', page: 2, pages: 5 } }), 0))
      .toBe('요약중 2/5구간')
    expect(jobBadge(j({ status: 'running', progress: { stage: 'summarizing', step: 'note', page: 1, pages: 3 } }), 0))
      .toBe('요약중 1/3묶음')
    expect(jobBadge(j({ status: 'running', progress: { stage: 'summarizing', step: 'final', page: 0, pages: 0 } }), 0))
      .toBe('최종 요약 작성중')
    expect(jobBadge(j({ status: 'queued' }), 1)).toBe('대기 2번째')
    expect(jobBadge(j({ status: 'failed' }), 0)).toBe('실패')
    expect(jobBadge(j({ status: 'running', progress: { stage: 'summarizing', section: 2, sections: 8 } }), 0))
      .toBe('요약중 2/8구간')
    expect(jobBadge(j({ status: 'running', progress: { stage: 'summarizing', part: 1, parts: 3 } }), 0))
      .toBe('요약중 1/3묶음')
    expect(jobBadge(j({ status: 'running', progress: { stage: 'uploading' } }), 0)).toBe('업로드중')
    expect(jobBadge(j({ status: 'running', progress: { stage: 'extracting' } }), 0)).toBe('추출중')
    expect(jobBadge(j({ status: 'running', progress: { stage: 'extracting', step: 'convert', page: 0, pages: 0 } }), 0))
      .toBe('변환중…')
    expect(jobBadge(j({ status: 'running', progress: { stage: 'extracting', step: 'ocr', page: 3, pages: 10 } }), 0))
      .toBe('글자 인식중… 3/10쪽')
    expect(jobBadge(j({ status: 'running', progress: { stage: 'extracting', step: 'figures', page: 2, pages: 5 } }), 0))
      .toBe('그림·표 읽는 중… 2/5그림')
  })

  it('활성 우선 정렬', () => {
    const out = visibleJobs([j({ job_id: 'd', status: 'done', finished_at: 5 }), j({ job_id: 'q', status: 'queued' })])
    expect(out[0].job_id).toBe('q')
  })

  it('대기열은 백엔드 FIFO와 같은 순 (요약은 큐 진입 시각 기준)', () => {
    // 먼저 올린 파일(X)을 뒤늦게 요약 등록해도, 먼저 큐에 들어간 요약(Y)보다 앞에 서지 않는다
    const rows = [
      j({ job_id: 'x', status: 'queued', created_at: 1, queued_at: 10 }),
      j({ job_id: 'y', status: 'queued', created_at: 5, queued_at: 6 }),
    ]
    expect(waitList(rows).map((r) => r.job_id)).toEqual(['y', 'x'])
    expect(waitIndex(rows, rows[0])).toBe(1)   // x 는 두 번째
    expect(jobBadge(rows[0], 1)).toBe('대기 2번째')
  })

  it('대기열은 추출 대기와 요약 대기를 섞어서 따진다', () => {
    const rows = [
      j({ job_id: 'e', status: 'waiting', document_id: null, created_at: 2 }),
      j({ job_id: 'q', status: 'queued', created_at: 3, queued_at: 9 }),
    ]
    expect(waitList(rows).map((r) => r.job_id)).toEqual(['e', 'q'])
  })

  it('맨 앞 대기가 시작하면 뒤 순번이 하나씩 당겨진다', () => {
    const rows = [
      j({ job_id: 'a', status: 'queued', created_at: 1, queued_at: 2 }),
      j({ job_id: 'b', status: 'queued', created_at: 3, queued_at: 4 }),
      j({ job_id: 'c', status: 'queued', created_at: 5, queued_at: 6 }),
    ]
    expect(waitIndex(rows, rows[2])).toBe(2)
    const after = [{ ...rows[0], status: 'running' as const }, rows[1], rows[2]]
    expect(waitList(after).map((r) => r.job_id)).toEqual(['b', 'c'])
    expect(waitIndex(after, rows[2])).toBe(1)   // 2 → 1 로 하나 당겨짐
  })

  it('알약 헤더는 보는 중인 작업을 먼저 (없으면 실행중·첫 항목)', () => {
    const rows = [
      j({ job_id: 'a', status: 'running' }),
      j({ job_id: 'b', status: 'queued' }),
    ]
    expect(pillPrimaryJob(rows, 'b').job_id).toBe('b')   // 대기 보는 중이면 대기가 뜸
    expect(pillPrimaryJob(rows, null).job_id).toBe('a')
    expect(pillPrimaryJob(rows, 'gone').job_id).toBe('a')   // 목록에 없으면 폴백
    expect(pillPrimaryJob([rows[1]], 'b').job_id).toBe('b')
  })

  it('#값이 같으면 같은 부모 (내용 해시 기준)', () => {
    const a = j({ job_id: 'aaaa11', content_hash: 'cafe01xxxx' })
    const b = j({ job_id: 'bbbb22', content_hash: 'cafe01yyyy' })
    const c = j({ job_id: 'cccc33', content_hash: 'beef02zzzz' })
    expect(parentMark(a)).toBe(parentMark(b))   // 같은 바이트 → 같은 값
    expect(parentMark(a)).not.toBe(parentMark(c))
    expect(parentMark(j({ job_id: 'dddd44', content_hash: null }))).toBe('dddd44'.slice(0, 6))
  })

  it('알약은 연결된 문서별로 묶인다 (미연결 업로드는 각자 별개)', () => {
    const rows = [
      j({ job_id: 'u1', document_id: null, content_hash: 'hh', mode: 'default' }),
      j({ job_id: 'u2', document_id: null, content_hash: 'hh', mode: 'sections' }),
      j({ job_id: 's1', document_id: 7, content_hash: 'hh', mode: 'default' }),
      j({ job_id: 's2', document_id: 7, content_hash: 'hh', mode: 'sections' }),
    ]
    expect(jobParentKey(rows[0])).not.toBe(jobParentKey(rows[1]))   // 미연결은 바이트가 같아도 별개
    expect(jobParentKey(rows[2])).toBe(jobParentKey(rows[3]))   // 같은 문서는 한 가족
    const fams = groupJobsByParent(rows)
    expect(fams.map((f) => f.jobs.map((x) => x.job_id))).toEqual([['u1'], ['u2'], ['s1', 's2']])
    expect(groupJobsByParent([])).toEqual([])
  })

  it('토글은 보고 있던 부모를 우선 (대상 진행중이면 유지)', () => {
    // 알약으로 D를 보고 토글해도 대상 슬롯의 낡은 E가 아니라 D로 간다
    expect(toggleDocId({ srcDocId: 7, dstBusy: false, dstDocId: 9 })).toBe(7)
    expect(toggleDocId({ srcDocId: 7, dstBusy: false, dstResultDocId: 9 })).toBe(7)
    // 대상이 진행중·로딩·오류면 그 화면을 유지한다 (살아있는 진행을 토글이 지우지 않음)
    expect(toggleDocId({ srcDocId: 7, dstBusy: true, dstDocId: 9 })).toBe(9)
    expect(toggleDocId({ srcDocId: 7, dstBusy: true, dstTrackedDocId: 9 })).toBe(9)
    // 볼 것 없으면 기존 순서 (대상 문서 → 따라가던 작업 → 저장 결과)
    expect(toggleDocId({ dstBusy: false, dstDocId: 9, dstTrackedDocId: 10, dstResultDocId: 11 })).toBe(9)
    expect(toggleDocId({ dstBusy: false, dstTrackedDocId: 10, dstResultDocId: 11 })).toBe(10)
    expect(toggleDocId({ dstBusy: false, dstResultDocId: 11 })).toBe(11)
    expect(toggleDocId({ dstBusy: false })).toBeUndefined()
  })

  it('옆 슬롯 동기화는 빈 슬롯에만 (진행중·선택·결과·다른 문서는 손대지 않음)', () => {
    const empty = { stage: 'idle', docId: null, hasResult: false, hasPick: false }
    expect(siblingSyncAllowed(empty, 7)).toBe(true)                          // 완전히 빔
    expect(siblingSyncAllowed({ ...empty, stage: 'awaiting' }, 7)).toBe(true)
    expect(siblingSyncAllowed({ ...empty, docId: 7 }, 7)).toBe(true)         // 같은 문서 시작 전
    expect(siblingSyncAllowed({ ...empty, docId: 9 }, 7)).toBe(false)        // 다른 문서
    expect(siblingSyncAllowed({ ...empty, hasPick: true }, 7)).toBe(false)   // 고른 파일 있음
    expect(siblingSyncAllowed({ ...empty, hasResult: true }, 7)).toBe(false) // 결과 보는 중
    for (const stage of ['uploading', 'extracting', 'summarizing', 'loading', 'error']) {
      expect(siblingSyncAllowed({ ...empty, stage, docId: 7 }, 7)).toBe(false)  // 진행중·오류
    }
  })
})
