// 실제 모델 연결 확인: 파일 하나를 화면에서 올려 요약·키워드까지 기다리고, 단계별 시간과 결과를 출력한다.
// 준비: 실제 모델 모드 백엔드(ai.mode: local) + 프론트. 운영 DB 에 문서가 하나 저장된다는 점에 주의 (테스트 DB 권장).
// 실행: APP_URL=http://localhost:3000 node e2e/real_flow.mjs <파일> [스크린샷 폴더]
import { chromium } from 'playwright-core'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const BASE = process.env.APP_URL ?? 'http://localhost:3000'
const FILE = process.argv[2]
const OUT = process.argv[3] ?? path.join(os.tmpdir(), 'pdfbrief-real')
const TIMEOUT_MS = Number(process.env.REAL_TIMEOUT_S ?? 1200) * 1000
const CHROME = process.env.CHROME_PATH ?? {
  darwin: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  win32: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
}[process.platform] ?? '/usr/bin/google-chrome'

if (!FILE || !fs.existsSync(FILE)) {
  console.error('사용법: node e2e/real_flow.mjs <PDF·이미지·HWP 파일> [스크린샷 폴더]')
  process.exit(1)
}
const cfg = await fetch(`${BASE}/api/config`).then((r) => r.json()).catch(() => null)
if (!cfg) { console.error(`✗ ${BASE} 에 연결할 수 없습니다`); process.exit(1) }
console.log(`백엔드 모드: ${cfg.ai.mode} · OCR ${cfg.ai.ocr.find((m) => m.available)?.name ?? '없음'} · LLM ${cfg.ai.llm.local?.name}`
  + ` · HWP 변환기 ${cfg.hwp?.available ? 'O' : 'X'}`)
if (cfg.ai.mode !== 'local') console.warn('⚠ 가짜 AI 모드입니다 — 실제 모델 결과가 아닙니다.')
fs.mkdirSync(OUT, { recursive: true })

const browser = await chromium.launch({ executablePath: CHROME, headless: true })
const page = await browser.newPage({ viewport: { width: 1400, height: 900 } })
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
const t0 = Date.now()
const sec = () => ((Date.now() - t0) / 1000).toFixed(1)
let code = 0
try {
  await page.goto(BASE)
  await page.locator('input[type=file]').setInputFiles(FILE)
  await page.getByRole('button', { name: '시작하기', exact: true }).last().click()
  // 단계 문구가 바뀔 때마다 경과 시간 기록
  let last = ''
  const stages = []
  const poll = setInterval(async () => {
    const t = await page.locator('.state-title').first().innerText().catch(() => '')
    const label = t.replace(/\s*\d+%$/, '')
    if (label && label !== last) { last = label; stages.push(`${sec()}s ${label}`) }
  }, 300)
  const done = page.getByText('개요', { exact: true }).waitFor({ timeout: TIMEOUT_MS })
  const failed = page.locator('.state-box.error').waitFor({ timeout: TIMEOUT_MS })
  const which = await Promise.race([done.then(() => 'ok'), failed.then(() => 'error')])
  clearInterval(poll)
  console.log('단계:', stages.join(' → '), `→ ${sec()}s ${which === 'ok' ? '완료' : '오류'}`)
  if (which === 'error') {
    console.log('✗ 오류:', await page.locator('.state-box.error').innerText())
    await page.screenshot({ path: path.join(OUT, 'error.png') })
    code = 1
  } else {
    console.log('문서 정보:', await page.locator('.doc-info').innerText())
    console.log('\n--- 요약 ---\n' + (await page.locator('.summary').innerText()).split('.txt 다운로드')[0].trim())
    await page.waitForTimeout(800)
    await page.screenshot({ path: path.join(OUT, 'summary.png') })
    await page.locator('.result-tabs').getByRole('button', { name: '키워드' }).click()
    await page.locator('.chip').first().waitFor({ timeout: 5000 }).catch(() => undefined)
    const chips = await page.locator('.chip').allInnerTexts()
    console.log('\n--- 키워드 ---\n' + chips.map((c) => c.replace(/^\d+/, '').trim()).join(' · '))
    console.log('원문 하이라이트 수:', await page.locator('.pane-body mark.kw').count())
    await page.screenshot({ path: path.join(OUT, 'keywords.png') })
  }
} catch (e) {
  console.log('✗ 예외:', String(e).split('\n')[0])
  await page.screenshot({ path: path.join(OUT, 'exception.png') }).catch(() => undefined)
  code = 1
} finally {
  if (errors.length) console.log('브라우저 오류:', errors.slice(0, 3).join(' | '))
  await browser.close()
}
console.log(`\n스크린샷: ${OUT}`)
process.exit(code)
