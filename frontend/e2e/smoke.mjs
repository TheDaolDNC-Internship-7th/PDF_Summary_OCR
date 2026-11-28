// 화면 흐름 스모크 테스트 (설치된 Chrome 을 헤드리스로 사용, 모델 불필요)
// 준비: 백엔드를 가짜 AI 모드로 실행 (PDFBRIEF_FAKE_AI=1) + 프론트 dev 서버(3000)
// 실행: node e2e/smoke.mjs [스크린샷 폴더]
import { chromium } from 'playwright-core'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const BASE = process.env.APP_URL ?? 'http://localhost:3000'
const OUT = process.argv[2] ?? path.join(os.tmpdir(), 'pdfbrief-e2e')
const SAMPLES = path.resolve(import.meta.dirname, '../../bench/samples')
const CHROME = process.env.CHROME_PATH ?? {
  darwin: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  win32: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
}[process.platform] ?? '/usr/bin/google-chrome'

fs.mkdirSync(OUT, { recursive: true })
const results = []
const check = (name, ok, extra = '') => { results.push({ name, ok }); console.log(`${ok ? '✓' : '✗'} ${name}${extra ? ` — ${extra}` : ''}`) }
const shot = (page, name) => page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: false })

const browser = await chromium.launch({ executablePath: CHROME, headless: true })
const page = await browser.newPage({ viewport: { width: 1400, height: 900 }, acceptDownloads: true })
const consoleErrors = []
// 테스트가 일부러 만든 502(요약 실패)는 제외
page.on('console', (m) => m.type() === 'error' && !m.text().includes('502') && consoleErrors.push(m.text()))
page.on('pageerror', (e) => consoleErrors.push(String(e)))

try {
  await page.goto(BASE)
  await page.getByText('PDF 요약 도구').first().waitFor()
  await shot(page, '01-initial')
  check('SCR-01 초기: 요약하기 비활성', await page.getByRole('button', { name: '요약하기' }).last().isDisabled())

  // MSG-01: 허용되지 않은 형식
  const input = page.locator('input[type=file]')
  await input.setInputFiles({ name: 'memo.hwp', mimeType: 'application/octet-stream', buffer: Buffer.from('x') })
  check('MSG-01 형식 오류', await page.getByText('PDF 또는 이미지 파일만').isVisible())

  // 정상 PDF 선택 → 미리보기
  await input.setInputFiles(path.join(SAMPLES, 'ko_report.pdf'))
  await page.locator('.thumb').nth(1).waitFor({ timeout: 15000 })
  check('FR-02 미리보기 썸네일 2쪽', (await page.locator('.thumb').count()) === 2)
  await page.locator('.thumb').nth(1).click()
  check('썸네일 클릭 → 페이지 이동', await page.getByText('2 / 2').isVisible())
  await shot(page, '02-selected')

  // ChatGPT 선택 시 MSG-07 (가짜 모드에서는 선택 가능)
  const gpt = page.getByLabel('ChatGPT')
  if (await gpt.isEnabled()) {
    await gpt.check()
    check('MSG-07 외부 전송 안내', await page.getByText('외부 AI 서비스로 전송').isVisible())
    await page.getByLabel(/로컬 모델/).check()
  }

  // 요약 실패 1회 → 오류 → 다시 시도(요약만 재호출)
  let summaryCalls = 0, uploadCalls = 0
  await page.route('**/api/documents', (r) => { if (r.request().method() === 'POST') uploadCalls++; r.continue() })
  await page.route('**/api/documents/*/summary', async (route) => {
    summaryCalls++
    if (summaryCalls === 1) {
      await new Promise((res) => setTimeout(res, 1200))
      return route.fulfill({ status: 502, contentType: 'application/json',
        body: JSON.stringify({ error: { code: 'AI_FAILED', msg_id: 'MSG-04', message: 'x', detail: '테스트용 실패' } }) })
    }
    return route.continue()
  })
  await page.getByRole('button', { name: '요약하기' }).last().click()
  await page.getByText(/요약 중|업로드 중|텍스트 추출 중/).first().waitFor()
  await shot(page, '03-processing')
  check('SCR-02 처리 중 입력 잠금', await page.getByRole('button', { name: '파일 선택' }).isDisabled())
  await page.getByText('요약에 실패했습니다').waitFor()
  await shot(page, '04-error')
  check('MSG-04 + 다시 시도 버튼', await page.getByRole('button', { name: '다시 시도' }).isVisible())
  // 실패 후 '요약하기'를 눌러도 업로드는 다시 하지 않는다 (모델을 바꿔 재시도하는 경우)
  await page.getByRole('button', { name: '요약하기' }).last().click()
  await page.getByText('개요', { exact: true }).waitFor()
  check('다시 시도는 요약(IF-02)만 재호출', uploadCalls === 1 && summaryCalls === 2, `upload=${uploadCalls} summary=${summaryCalls}`)
  check('MSG-08 완료 안내', await page.getByText('요약이 완료되었습니다').isVisible())
  await page.waitForTimeout(300)
  await shot(page, '05-summary')
  check('SCR-03 문서 정보 한 줄', await page.locator('.doc-info').innerText().then((t) => t.includes('2쪽') && t.includes('텍스트 추출')))

  // 다운로드 (IF-05)
  const [dl] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: '.txt 다운로드' }).click()])
  check('.txt 파일명 원본명_summary.txt', dl.suggestedFilename() === 'ko_report_summary.txt', dl.suggestedFilename())
  const [dl2] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: '.pdf 다운로드' }).click()])
  check('.pdf 다운로드', dl2.suggestedFilename() === 'ko_report_summary.pdf')

  // SCR-04 키워드
  await page.locator('.result-tabs').getByRole('button', { name: '키워드' }).click()
  await page.locator('.chip').first().waitFor()
  await shot(page, '06-keywords')
  check('SCR-04 칩·범례·하이라이트', (await page.locator('.chip').count()) > 0 && (await page.locator('.legend span').count()) > 0
    && (await page.locator('.pane-body mark.kw').count()) > 0)
  await page.locator('.chip').first().click()
  check('칩 필터: 다른 키워드 흐리게', (await page.locator('mark.kw.dim').count()) > 0)
  await page.locator('.chip').first().click()
  check('요약문 키워드 번호 표식', (await page.locator('.kw-no').count()) > 0)
  check('원문에 키워드 첫 위치 id', (await page.locator('[id^=orig-kw-]').count()) > 0)
  await page.locator('.kw-no').last().click()
  await page.waitForTimeout(200)
  check('번호 클릭 → 원문 위치 강조', (await page.locator('mark.flash').count()) === 1)
  await shot(page, '07-jump')

  // SCR-05 문서 목록
  await page.locator('.tabs').getByRole('button', { name: '문서 목록' }).click()
  await page.locator('.doc-table tbody tr').first().waitFor()
  await shot(page, '08-list')
  check('SCR-05 목록 최신순', (await page.locator('.doc-table tbody tr').first().innerText()).includes('ko_report.pdf'))
  await page.getByPlaceholder(/문서명 또는 키워드/).fill('없는검색어zz')
  await page.getByRole('button', { name: '검색' }).click()
  await page.getByText('검색 결과가 없습니다').waitFor()
  check('MSG-06 빈 결과', true)
  await page.getByLabel('유사 문서 검색').check()
  await page.getByPlaceholder(/문장으로 입력/).fill('문서 디지털화 추진 계획')
  await page.getByRole('button', { name: '검색' }).click()
  await page.waitForTimeout(800)
  await shot(page, '09-similar')
  const scoreCell = await page.locator('.doc-table tbody tr td.num').first().innerText().catch(() => '')
  check('유사 문서 검색 유사도 표시', /\d\.\d\d/.test(scoreCell), scoreCell)

  // 저장된 결과 열기 (다시 요약하지 않음)
  const before = summaryCalls
  await page.locator('.doc-table tbody tr').first().click()
  await page.getByText('개요', { exact: true }).waitFor()
  check('목록 → 저장된 요약 열기(재요약 없음)', summaryCalls === before)
  await page.waitForTimeout(800)
  await shot(page, '10-reopened')

  // 새 문서 요약 → 초기화
  await page.getByRole('button', { name: '새 문서 요약' }).click()
  check('새 문서 요약 → 초기 상태', await page.getByText('선택된 파일 없음').isVisible())
} catch (e) {
  check('예외 없이 완료', false, String(e).split('\n')[0])
  await shot(page, 'zz-failure')
} finally {
  check('브라우저 콘솔 오류 없음', consoleErrors.length === 0, consoleErrors.slice(0, 3).join(' | '))
  await browser.close()
}
const failed = results.filter((r) => !r.ok).length
console.log(`\n${results.length - failed}/${results.length} 통과 · 스크린샷: ${OUT}`)
process.exit(failed ? 1 : 0)
