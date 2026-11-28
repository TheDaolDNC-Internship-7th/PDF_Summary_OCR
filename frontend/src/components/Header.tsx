// 상단 헤더: 화면 제목 + 메뉴 탭 (SCR-01 구성 요소 1·2)
export type Tab = 'upload' | 'list'

export function Header({ tab, onTab, fakeMode }: { tab: Tab; onTab: (t: Tab) => void; fakeMode: boolean }) {
  return (
    <header className="header">
      <h1>
        PDF 요약 도구
        {fakeMode && (
          <span className="badge warn" title="백엔드가 가짜 AI 모드로 실행 중입니다. 실제 모델 결과가 아닙니다.">가짜 AI 모드</span>
        )}
      </h1>
      <nav className="tabs">
        <button className={tab === 'upload' ? 'active' : ''} onClick={() => onTab('upload')}>요약하기</button>
        <button className={tab === 'list' ? 'active' : ''} onClick={() => onTab('list')}>문서 목록</button>
      </nav>
    </header>
  )
}
