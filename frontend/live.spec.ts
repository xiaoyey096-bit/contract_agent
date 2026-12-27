import { test, expect } from '@playwright/test'

test('真实服务：四轮筛选、时间记录、冲突确认、导出下载与会话隔离', async ({ page }) => {
  test.setTimeout(180000)
  await page.goto('/')
  const input = page.getByRole('textbox')
  async function say(text: string) {
    const pending = page.waitForResponse(r => r.url().endsWith('/api/chat'), { timeout: 90000 })
    await input.fill(text)
    await input.press('Enter')
    const res = await pending
    expect(res.ok()).toBeTruthy()
    const data = await res.json()
    expect(data.status, data.reply).not.toBe('error')
    return data
  }
  await page.waitForResponse(r => r.url().endsWith('/api/sessions') && r.request().method() === 'GET')
  const created = page.waitForResponse(r => r.url().endsWith('/api/sessions') && r.request().method() === 'POST')
  await page.getByRole('button', { name: '新建会话' }).click()
  await created
  await expect(input).toBeEnabled()
  for (const t of ['查询2025年的合同', '只看30天账期', '金额超过10万元']) await say(t)
  const result = await say('只要销售部')
  expect(result.total).toBeGreaterThan(20)
  await expect(page.locator('.memory-filters')).toContainText('销售部')
  await expect(page.locator('article time').first()).toBeVisible()
  await page.locator('.turn-meta summary').last().click()
  await expect(page.getByText(/输入预算上界/).last()).toBeVisible()
  expect((await say('金额还要低于5万')).status).toBe('pending')
  await page.getByRole('button', { name: '取消修改' }).click()
  expect((await say('把这些合同导出来')).trace.model_calls).toBe(0)
  const download = page.waitForEvent('download')
  await page.getByText('下载文件').click()
  expect((await download).suggestedFilename()).toMatch(/xlsx$/)
  await page.getByText('新建会话').click()
  await expect(page.getByText('下载文件')).toHaveCount(0)
})
