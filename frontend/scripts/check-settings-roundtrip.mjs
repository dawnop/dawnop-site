// 后台设置回环验收（Playwright）：对每个可见键在界面里改一个合法值、保存、再从 API 读回对账；
// 隐藏键先用 API 写成非默认值，保存别的键后必须原样不变；schema 键集合必须等于三个 GET 的键集合。
//
// 先起好后端（带 contract_fixture 库）与 Vite 开发服务器，再：
//   BASE_URL=http://127.0.0.1:15183 API_URL=http://127.0.0.1:18441 node scripts/check-settings-roundtrip.mjs
// 环境变量：ADMIN_USER / ADMIN_PASS（默认 fixture 账号）、PLAYWRIGHT（playwright 包路径）、
// VIEWPORT（如 390x800，默认 1280x900）。任一不符则退出码 1。
import { createRequire } from 'node:module'
import assert from 'node:assert/strict'
import { bySource } from '../src/settings/schema/index.js'
import { fieldsOf } from '../src/settings/schema/helpers.js'

const BASE = process.env.BASE_URL || 'http://127.0.0.1:15173'
const API = process.env.API_URL || 'http://127.0.0.1:18431'
const USER = process.env.ADMIN_USER || 'contract-admin'
const PASS = process.env.ADMIN_PASS || 'contract-fixture-pw'
const PW = process.env.PLAYWRIGHT || `${process.env.HOME}/workspace/pocket/node_modules/playwright`
const [vw, vh] = (process.env.VIEWPORT || '1280x900').split('x').map(Number)
const { chromium } = createRequire(import.meta.url)(PW)

// 各卡片所在页面（schema.id -> 路径）。
const LOCATION = {
  admin: '/admin/settings',
  files: '/admin/settings',
  drop: '/admin/drops?tab=settings',
  net: '/admin/net?tab=settings',
  paste: '/admin/pastes?tab=settings',
  chat: '/admin/chat?tab=settings',
}
const GET_PATH = {
  admin: '/settings',
  paste: '/pastes/admin/settings',
  chat: '/chat/admin/settings',
}

const errors = []
const fail = (m) => errors.push(m)

const login = await fetch(`${API}/api/auth/login`, {
  method: 'POST',
  headers: { 'content-type': 'application/x-www-form-urlencoded' },
  body: new URLSearchParams({ username: USER, password: PASS }),
})
const token = (await login.json()).access_token
assert(token, 'login failed')
const auth = { authorization: `Bearer ${token}`, 'content-type': 'application/json' }
const get = async (src) => (await fetch(`${API}/api${GET_PATH[src]}`, { headers: auth })).json()
const put = async (src, body) => {
  const r = await fetch(`${API}/api${GET_PATH[src]}`, {
    method: 'PUT',
    headers: auth,
    body: JSON.stringify(body),
  })
  if (!r.ok) throw new Error(`PUT ${src}: ${r.status} ${await r.text()}`)
}

// 1. 键覆盖对账
for (const [src, schemas] of Object.entries(bySource)) {
  const api = Object.keys(await get(src)).sort()
  const mine = schemas.flatMap((s) => [...fieldsOf(s).map((f) => f.key), ...s.hidden]).sort()
  const dup = mine.filter((k, i) => mine.indexOf(k) !== i)
  if (dup.length) fail(`${src}: schema 键重复 ${dup}`)
  const missing = api.filter((k) => !mine.includes(k))
  const extra = mine.filter((k) => !api.includes(k))
  if (missing.length) fail(`${src}: API 有而 schema 没有 ${missing}`)
  if (extra.length) fail(`${src}: schema 有而 API 没有 ${extra}`)
}

// 2. 隐藏键写成非默认值
const hiddenSet = {}
{
  const chat = await get('chat')
  const hidden = bySource.chat[0].hidden
  for (const k of hidden) chat[k] = k === 'guest_create' ? 1 : chat[k] + 1
  await put('chat', chat)
  for (const k of hidden) hiddenSet[k] = chat[k]
}

// 3. 界面回环
const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: vw, height: vh } })
await ctx.addInitScript((t) => localStorage.setItem('dawnop_token', t), token)
const page = await ctx.newPage()

const target = (f, cur) => {
  if (f.kind === 'switch') return 1 - cur
  if (f.kind === 'radio') return f.options.find((o) => o.value !== cur).value
  if (f.kind === 'text') return `# roundtrip ${Date.now()}`
  const unit = f.factor
  const disp = cur / unit
  const t = disp + 1 <= f.max / unit ? disp + 1 : disp - 1
  return Math.round(t * unit)
}
async function apply(card, f, want) {
  const row = card.locator(`[data-key="${f.key}"]`)
  if (f.kind === 'switch') await row.locator('.el-switch').click()
  else if (f.kind === 'radio') {
    await row.locator('label', { hasText: f.options.find((o) => o.value === want).label }).click()
  } else if (f.kind === 'text') await row.locator('textarea').fill(want)
  else {
    const input = row.locator('input')
    await input.fill(String(want / f.factor))
    await input.press('Tab')
  }
}

const done = new Set()
for (const [src, schemas] of Object.entries(bySource)) {
  for (const schema of schemas) {
    const loc = LOCATION[schema.id]
    await page.goto(BASE + loc)
    const card = page.locator(`[data-settings="${schema.id}"]`)
    await card.locator('.save-state').waitFor()
    // 展开全部高级组
    for (const b of await card.locator('.settings-advanced').all()) await b.click()
    const before = await get(src)
    const fields = fieldsOf(schema)
    const want = {}
    for (const f of fields) {
      want[f.key] = target(f, before[f.key])
      await apply(card, f, want[f.key])
    }
    const state = await card.locator('.save-state').innerText()
    if (state !== '未保存') fail(`${schema.id}: 改动后状态应为「未保存」，实为「${state}」`)
    await card.locator('button[type=submit], button:has-text("保存")').last().click()
    try {
      await card.locator('.save-state:has-text("已保存")').waitFor({ timeout: 8000 })
    } catch {
      fail(`${schema.id}: 保存后没有变成「已保存」`)
    }
    const after = await get(src)
    for (const f of fields) {
      if (after[f.key] !== want[f.key]) {
        fail(
          `${schema.id}.${f.key}: 期望 ${JSON.stringify(want[f.key])}，读回 ${JSON.stringify(after[f.key])}`,
        )
      } else done.add(`${src}:${f.key}`)
    }
    // 本卡片之外的键（含隐藏键）必须不变
    const mine = new Set(fields.map((f) => f.key))
    for (const k of Object.keys(before)) {
      if (!mine.has(k) && after[k] !== before[k]) {
        fail(
          `${schema.id}: 未改动的键 ${k} 被改了：${JSON.stringify(before[k])} -> ${JSON.stringify(after[k])}`,
        )
      }
    }
    for (const k of schema.hidden) {
      if (after[k] !== hiddenSet[k])
        fail(`${schema.id}: 隐藏键 ${k} 变了：${hiddenSet[k]} -> ${after[k]}`)
    }
  }
}
await browser.close()

const visible = Object.entries(bySource).flatMap(([src, ss]) =>
  ss.flatMap((s) => fieldsOf(s).map((f) => `${src}:${f.key}`)),
)
console.log(
  `可见键 ${visible.length}，回环通过 ${done.size}，隐藏键 ${Object.keys(hiddenSet).length}`,
)
if (errors.length) {
  console.error(errors.join('\n'))
  console.error(`FAIL: ${errors.length} 项`)
  process.exit(1)
}
console.log('OK')
