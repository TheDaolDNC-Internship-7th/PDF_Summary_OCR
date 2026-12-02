// 상단 헤더: 프로그램 이름(Dr.Doc · 한국어 똑똑) + 메뉴 탭 (SCR-01 구성 요소 1·2). 제목을 누르면 홈(요약하기 첫 화면)으로.
// center: 시작 후 헤더 빈 공간에 들어가는 알약 바
import type { ReactNode } from 'react'
export type Tab = 'upload' | 'list'

interface Props { tab: Tab; onTab: (t: Tab) => void; onHome: () => void; homeTitle: string; fakeMode: boolean; center?: ReactNode; jobPill?: ReactNode }

export function Header({ tab, onTab, onHome, homeTitle, fakeMode, center, jobPill }: Props) {
  return (
    <header className="header">
      <h1>
        <button type="button" className="home-link" onClick={onHome} title={homeTitle}>Dr.Doc <span className="brand-ko">똑똑</span></button>
        {fakeMode && (
          <span className="badge warn" title="백엔드가 가짜 AI 모드로 실행 중입니다. 실제 모델 결과가 아닙니다.">가짜 AI 모드</span>
        )}
      </h1>
      {center && <div className="header-center">{center}</div>}
      <nav className="tabs">
        {jobPill}
        <button className={tab === 'upload' ? 'active' : ''} onClick={() => onTab('upload')}>요약하기</button>
        <button className={tab === 'list' ? 'active' : ''} onClick={() => onTab('list')}>문서 목록</button>
      </nav>
    </header>
  )
}
