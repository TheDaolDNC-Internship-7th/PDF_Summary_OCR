// 화면 오른쪽 가장자리 '‹ 모델' 탭 → 현재 사용 중인 모델 목록 패널 (› 로 닫기)
// 데이터: /api/config 의 ai 상태 (백엔드 config.yaml 기준). OCR 은 위에서부터 준비된 첫 모델이 쓰인다.
import { useEffect, useState } from 'react'
import type { ClientConfig, ModelState } from '../api/types'

const OPEN_KEY = 'pdfbrief.modelPanelOpen'

interface Row { role: string; model: ModelState; status: 'active' | 'standby' | 'off'; note?: string }

function rows(cfg: ClientConfig): Row[] {
  const out: Row[] = []
  const activeOcr = cfg.ai.ocr.findIndex((m) => m.available)
  cfg.ai.ocr.forEach((m, i) => out.push({
    role: i === 0 ? 'OCR' : '',
    model: m,
    status: i === activeOcr ? 'active' : m.available ? 'standby' : 'off',
    note: i === activeOcr ? '스캔 쪽·이미지 글자 인식' : m.available ? '예비 (앞 모델이 없을 때 사용)' : undefined,
  }))
  if (cfg.ai.figure) {
    out.push({ role: '그림 읽기', model: cfg.ai.figure, status: cfg.ai.figure.available ? 'active' : 'off',
      note: '그래프·인포그래픽 속 글자·숫자' })
  }
  const llm = cfg.ai.llm
  if (llm.local) out.push({ role: '요약 LLM', model: llm.local, status: llm.local.available ? 'active' : 'off', note: '로컬 모델' })
  if (cfg.ai.embedding) {
    out.push({ role: '임베딩', model: cfg.ai.embedding, status: cfg.ai.embedding.available ? 'active' : 'off', note: '유사 문서 검색' })
  }
  if (cfg.hwp) {
    out.push({ role: 'HWP 변환', model: { name: 'rhwp', available: cfg.hwp.available, reason: cfg.hwp.available ? null : cfg.hwp.detail },
      status: cfg.hwp.available ? 'active' : 'off', note: '한글 → PDF' })
  }
  if (cfg.office) {
    out.push({ role: 'Office 변환', model: { name: 'LibreOffice', available: cfg.office.available, reason: cfg.office.available ? null : cfg.office.detail },
      status: cfg.office.available ? 'active' : 'off', note: 'Word·Excel·PPT → PDF' })
  }
  return out
}

const LABEL = { active: '사용 중', standby: '대기', off: '준비 안 됨' } as const

export function ModelPanel({ cfg, onRefresh }: { cfg: ClientConfig | null; onRefresh: () => void }) {
  const [open, setOpen] = useState(() => localStorage.getItem(OPEN_KEY) === '1')
  useEffect(() => { localStorage.setItem(OPEN_KEY, open ? '1' : '0') }, [open])
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  // 탭은 항상 같은 버튼 — 닫혀 있으면 화면 가장자리에 '‹ 모델', 열리면 패널 왼쪽에 붙어 '› 닫기'
  const tab = (
    <button
      type="button"
      className={`model-tab${open ? ' open' : ''}`}
      onClick={() => setOpen(!open)}
      aria-label={open ? '모델 목록 닫기' : '모델 목록 열기'}
      aria-expanded={open}
      title={open ? '닫기 (Esc)' : '현재 사용 중인 모델 보기'}
    >
      <span aria-hidden="true">{open ? '›' : '‹'}</span>
      <span className="model-tab-text">{open ? '닫기' : '모델'}</span>
    </button>
  )
  if (!open) return tab
  return (
    <>
    {tab}
    <aside className="model-panel" aria-label="현재 사용 중인 모델">
      <div className="model-panel-head">
        <strong>사용 중인 모델</strong>
        <button type="button" className="btn sm" onClick={onRefresh} title="백엔드에서 다시 확인">새로고침</button>
      </div>
      {!cfg ? (
        <div className="muted small model-empty">서버에 연결되지 않아 모델 정보를 불러올 수 없습니다.</div>
      ) : (
        <>
          {cfg.ai.mode === 'fake' && (
            <div className="notice small">가짜 AI 모드 — 아래 이름은 실제 모델이 아닙니다.</div>
          )}
          <ul className="model-list">
            {rows(cfg).map((r, i) => (
              <li key={i} className={r.role ? 'first' : ''}>
                {r.role && <div className="model-role">{r.role}</div>}
                <div className="model-row">
                  <span className={`dot ${r.status}`} aria-hidden="true" />
                  <span className="model-name" title={r.model.name}>{r.model.name}</span>
                  <span className={`model-status ${r.status}`}>{LABEL[r.status]}</span>
                </div>
                {r.note && <div className="muted small model-note">{r.note}</div>}
                {r.status === 'off' && r.model.reason && <div className="err small model-note">{r.model.reason}</div>}
              </li>
            ))}
          </ul>
          <div className="muted small model-foot">모델 변경: backend/config.yaml → 백엔드 재시작</div>
        </>
      )}
    </aside>
    </>
  )
}
