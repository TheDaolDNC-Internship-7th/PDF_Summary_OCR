// 실행: node e2e/missing-file.mjs (프론트 dev 서버 필요, API는 모두 모킹)
import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true })
try {
  const page = await browser.newPage()
  let fileStatus = 404
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    if (!url.pathname.startsWith('/api/')) return route.continue()
    let body
    if (url.pathname === '/api/config') body = { ai: { mode: 'fake', ocr: [], llm: {}, embedding: null } }
    else if (url.pathname === '/api/documents') body = { items: [1, 2].map((id) => ({ document_id: id, file_name: id === 1 ? 'missing.pdf' : 'next.pdf', created_at: '2026-12-01', keywords: [] })), total: 2, page: 1, page_size: 10 }
    else if (url.pathname.endsWith('/file')) {
      await route.fulfill({ status: fileStatus, contentType: 'application/json', body: JSON.stringify({ error: { code: 'NOT_FOUND', message: '문서를 찾을 수 없습니다.' } }) })
      return
    } else body = { document_id: 1, file_name: 'missing.pdf', file_size: 10, file_type: 'pdf', page_count: 1, created_at: '2026-12-01', text: '', pages: [], summary: { mode: 'sections', overview: '저장된 요약 내용', key_points: [], conclusion: '' }, keywords: [] }
    await route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) })
  })
  await page.goto(process.env.APP_URL ?? 'http://localhost:3000')
  const open = async () => {
    await page.getByRole('button', { name: '문서 목록' }).click()
    await page.getByText('missing.pdf', { exact: true }).click()
  }
  await open()
  await page.getByRole('alert').filter({ hasText: '원본 파일을 찾을 수 없습니다' }).waitFor()
  assert.equal(await page.getByText('저장된 요약 내용', { exact: true }).count(), 1)
  fileStatus = 500
  await open()
  await page.getByRole('alert').filter({ hasText: '원본 파일을 불러오지 못했습니다' }).waitFor()
  await page.getByRole('button', { name: '새 문서 요약' }).click()
  assert.equal(await page.getByRole('alert').count(), 0)
  console.log('PASS: 파일 누락 404, 일반 실패 500, 저장된 요약 유지, 새 문서 오류 초기화')
} finally {
  await browser.close()
}
