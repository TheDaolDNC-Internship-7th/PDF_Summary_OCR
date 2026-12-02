// 간소 진입 화면 확인: 드롭다운 전체 확장 + 작은 최근파일 + 첨부 후 아래 추가
import { chromium } from 'playwright-core'
import path from 'node:path'
import { mkdirSync } from 'node:fs'

const BASE = 'http://localhost:3000'
const PDF = '/Users/ojihun/수업/PDF_Summary_OCR/bench/samples/ko_report.pdf'
const OUT = '/tmp/entry-shots'
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
mkdirSync(OUT, { recursive: true })

const browser = await chromium.launch({ executablePath: CHROME, headless: true })
const page = await browser.newPage({ viewport: { width: 1400, height: 900 } })
await page.goto(BASE, { waitUntil: 'domcontentloaded' })
await page.getByText('Dr.Doc 똑똑').first().waitFor({ timeout: 30000 })
const dz = await page.locator('.dropzone').boundingBox()
const card = await page.locator('.upload-card').boundingBox()
console.log('진입: dropzone', Math.round(dz.width), 'x', Math.round(dz.height),
  '| 카드', Math.round(card.width), 'x', Math.round(card.height),
  '| 큰타이틀수:', await page.locator('.dropzone-title').count(),
  '| 카드버튼수:', await page.locator('.type-card').count(),
  '| 최근:', await page.locator('.recent').count())
await page.screenshot({ path: path.join(OUT, 'entry-simple.png') })

const [chooser] = await Promise.all([
  page.waitForEvent('filechooser'),
  page.locator('.dropzone').click(),
])
await chooser.setFiles(PDF)
await page.locator('.upload-ready').waitFor({ timeout: 10000 })
console.log('첨부후: 작업영역', await page.locator('.workspace').count(),
  '| 진입유지:', await page.getByText('클릭 & 드래그 드랍 하여 시작하기').isVisible(),
  '| 파일행:', JSON.stringify(await page.locator('.file-row .file-name').innerText()))
await page.screenshot({ path: path.join(OUT, 'entry-attached2.png'), fullPage: true })
await browser.close()
console.log('DONE')
