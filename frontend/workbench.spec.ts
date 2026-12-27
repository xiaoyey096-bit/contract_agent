import { expect, test } from '@playwright/test'

const steps = ['查询2025年的合同', '只看30天账期', '金额超过10万元', '只要销售部']

test.beforeEach(async ({ page }) => {
  let count = 0
  const store = new Map<string, { title: string; messages: { v: number; question: string; reply: string; created_at: string }[]; filters: Record<string, unknown>; total: number }>()

  await page.route('**/api/**', async route => {
    const req = route.request()
    const url = new URL(req.url())
    if (url.pathname === '/api/sessions' && req.method() === 'GET') {
      return route.fulfill({
        json: {
          sessions: Array.from(store.entries()).map(([sid, s]) => ({
            sid,
            title: s.title,
            updated_at: '2026-12-28T01:30:00+08:00',
            turn_count: s.messages.length,
            filters: s.filters,
            total: s.total,
          })),
        },
      })
    }
    if (url.pathname === '/api/sessions' && req.method() === 'POST') {
      const sid = 's' + ++count
      store.set(sid, { title: '新会话', messages: [], filters: {}, total: 0 })
      return route.fulfill({ json: { sid } })
    }
    if (url.pathname.startsWith('/api/sessions/') && req.method() === 'GET') {
      const sid = url.pathname.split('/').pop()!
      const s = store.get(sid)!
      return route.fulfill({
        json: {
          sid,
          title: s.title,
          state: { filters: s.filters, total: s.total, amount_cents: 0, result_id: s.total ? sid : null },
          messages: s.messages,
        },
      })
    }
    if (url.pathname === '/api/chat') {
      const { sid, text } = req.postDataJSON()
      const s = store.get(sid)!
      const pending = text === '改为2024年'
      const format = text.match(/Excel|CSV/)?.[0]
      const i = format ? 3 : steps.indexOf(text)
      const filters = {
        years: [text === '确认替换' ? 2024 : 2025],
        terms: i >= 1 ? 'NET30' : undefined,
        min_cents: i >= 2 ? 10000001 : undefined,
        department: i >= 3 ? '销售部' : undefined,
      }
      const reply = pending ? '年份冲突' : text + '完成'
      const timestamp = '2026-12-28T01:31:00+08:00'
      if (!pending) {
        s.title = s.messages.length ? s.title : text
        s.filters = filters
        s.total = 21
        s.messages.push({ v: s.messages.length + 1, question: text, reply, created_at: timestamp })
      }
      return route.fulfill({
        json: {
          reply,
          timestamp,
          status: pending ? 'pending' : 'ok',
          filters,
          result_id: pending ? null : sid,
          total: 21,
          amount_cents: 210000021,
          download: format ? `/api/download?sid=${sid}&format=${format}` : null,
          trace: {
            model_calls: format ? 0 : 1,
            mode: 'mock',
            tokens: 1800,
            budget: 26624,
            usage: { prompt_tokens: 120, completion_tokens: 40, total_tokens: 160 },
            window: 4,
            cursor: 2,
            elapsed_ms: 120,
            fields: ['year', 'terms'],
            nodes: ['query'],
            rules: ['默认签订年份'],
            summary: '追踪摘要内容',
            rewritten: text,
            action: 'filter_query',
            hyde: false,
          },
        },
      })
    }
    if (url.pathname === '/api/download') {
      return route.fulfill({
        body: 'data',
        headers: {
          'Content-Disposition':
            'attachment; filename=contracts.' + (url.searchParams.get('format') === 'Excel' ? 'xlsx' : 'csv'),
        },
      })
    }
    return route.abort()
  })
  await page.goto('/')
})

test('极简对话：四轮筛选、时间记录、上下文追踪、导出与会话持久化切换', async ({ page }) => {
  for (const text of steps) await page.getByRole('button', { name: text }).click()
  await expect(page.locator('.memory-filters')).toContainText('100,000.01')
  await expect(page.locator('.memory-filters')).toContainText('销售部')
  await expect(page.locator('.hit-badge')).toContainText('21')
  await expect(page.locator('article time').first()).toBeVisible()

  await page.locator('.turn-meta summary').last().click()
  await expect(page.getByText('追踪摘要内容').last()).toBeVisible()
  await expect(page.getByText(/真实 Token/).last()).toBeVisible()

  const dlEvent = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 Excel' }).click()
  expect((await dlEvent).suggestedFilename()).toBe('contracts.xlsx')

  await page.getByText('新建会话').click()
  await expect(page.locator('article')).toHaveCount(0)
  await page.getByLabel('切换会话').selectOption('s1')
  await expect(page.locator('article')).toHaveCount(10)
  await expect(page.locator('.memory-filters')).toContainText('销售部')
})

test('窄屏冲突取消与替换无横向滚动', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: steps[0] }).click()
  for (const choice of ['取消修改', '确认替换']) {
    await page.locator('textarea').fill('改为2024年')
    await page.locator('textarea').press('Enter')
    await page.getByRole('button', { name: choice }).click()
    await expect(page.getByText(choice + '完成')).toBeVisible()
  }
  await expect(page.locator('.memory-filters')).toContainText('2024')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
})
