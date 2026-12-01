// 백엔드 호출을 모두 대체해 기존 DB·모델에 영향을 주지 않는 블록 이동 회귀 검증.
import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true })
try {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } })
  const errors = []
  page.on('pageerror', (error) => errors.push(String(error)))
  const blocks = Array.from({ length: 50 }, (_, i) => ({ type: 'text', text: `본문 ${i + 1}: 테스트 문단입니다.\n두 번째 줄입니다.`, bbox: i === 49 ? [100, 700, 800, 800] : null }))
  const doc = { document_id: 7, file_name: 'ko_report.pdf', file_size: 100, file_type: 'pdf', page_count: 2, created_at: '2026-12-01', ocr_used: false, ocr_model: null, text: '', pages: [{ page_no: 1, source: 'text_layer', text: '', blocks }], summary: { overview: '요약', key_points: [], conclusion: '' }, keywords: [], llm: 'local', llm_model: 'test' }
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname.endsWith('/file')) return route.fulfill({ contentType: 'application/pdf', body: fs.readFileSync(path.resolve(import.meta.dirname, '../../bench/samples/ko_report.pdf')) })
    let json
    if (url.pathname === '/api/config') json = { max_upload_mb: 20, allowed_exts: ['.pdf'], ai_timeout_s: 300, page_size: 10, ai: { mode: 'fake', ocr: [], llm: { local: { name: 'test', available: true, reason: null } }, embedding: null } }
    else if (url.pathname === '/api/documents/7') json = doc
    else if (url.pathname === '/api/documents') json = { items: [{ document_id: 7, file_name: doc.file_name, created_at: doc.created_at, keywords: [] }], total: 1, page: 1, page_size: 10 }
    else return route.fulfill({ status: 404, json: {} })
    return route.fulfill({ json })
  })
  await page.goto(process.env.APP_URL ?? 'http://127.0.0.1:3000')
  await page.getByRole('button', { name: '문서 목록', exact: true }).click()
  await page.getByText(doc.file_name, { exact: true }).click()
  const block = page.getByRole('button', { name: '1쪽 50번 블록 원문 보기' })
  await block.waitFor()
  await block.click()
  await page.waitForFunction(() => document.querySelector('.result-tabs button.active')?.textContent === '키워드')
  const target = page.locator('[data-block-id="7:1:49"]')
  await page.waitForFunction(() => {
    const target = document.querySelector('[data-block-id="7:1:49"]')
    const box = target?.closest('.pane-body')
    if (!target || !box) return false
    const r = target.getBoundingClientRect(), b = box.getBoundingClientRect()
    return box.scrollTop > 0 && r.top >= b.top && r.bottom <= b.bottom
  })
  assert.equal(await target.evaluate((el) => getComputedStyle(el).boxShadow), 'none')
  // 같은 영역을 다시 눌러도 이동하며, 키보드 Enter로도 동작한다.
  await target.evaluate((el) => { el.closest('.pane-body').scrollTop = 0 })
  await block.focus()
  await page.keyboard.press('Enter')
  await page.waitForFunction(() => document.querySelector('.keywords .pane-body')?.scrollTop > 100)
  assert.deepEqual(errors, [])
  console.log('PASS: 블록 클릭 → 키워드 탭 → 원문 스크롤, 파란 세로선 제거, 같은 블록 재선택·Enter 이동')
} finally { await browser.close() }
