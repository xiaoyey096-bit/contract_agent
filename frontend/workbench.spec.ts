import { expect, test } from '@playwright/test'

const steps = ['查询2025年的合同','只看30天账期','金额超过10万元','只要销售部']
test.beforeEach(async ({page}) => {
  let count = 0
  await page.route('**/api/**', async route => {
    const req = route.request(), url = new URL(req.url())
    if (url.pathname === '/api/sessions' && req.method()==='POST' && !req.postData()) return route.fulfill({json:{sid:'s'+ ++count}})
    if (url.pathname === '/api/chat') {
      const {sid,text} = req.postDataJSON()
      const pending = text==='改为2024年'
      const format = text.match(/Excel|CSV/)?.[0]
      const i = format ? 3 : steps.indexOf(text)
      return route.fulfill({json:{reply:pending?'年份冲突':text+'完成',status:pending?'pending':'ok',filters:{years:[text==='确认替换'?2024:2025],terms:i>=1?'NET30':undefined,min_cents:i>=2?10000001:undefined,department:i>=3?'销售部':undefined},result_id:pending?null:sid,total:21,amount_cents:210000021,download:format?`/api/download?sid=${sid}&format=${format}`:null,trace:{model_calls:1,mode:'mock',tokens:100,window:3,cursor:1,fields:['year'],nodes:['query'],rules:[],summary:'追踪摘要'}}})
    }
    if (url.pathname==='/api/results/'+url.searchParams.get('sid')) {
      const second = url.searchParams.get('page')==='2'
      return route.fulfill({json:{total:21,rows:Array.from({length:second?1:20},(_,index)=>({id:index,code:`HT-${second?21:index+1}`,name:'服务合同',year:2025,terms:'NET30',department:'销售部',amount_cents:10000001}))}})
    }
    if (url.pathname==='/api/download') return route.fulfill({body:'data',headers:{'Content-Disposition':'attachment; filename=contracts.'+(url.searchParams.get('format')==='Excel'?'xlsx':'csv')}})
    return route.abort()
  })
  await page.goto('/')
})

test('四轮查询、翻页、两种导出及会话隔离',async ({page})=>{
  for(const text of steps) await page.getByRole('button',{name:text}).click()
  await expect(page.locator('tbody tr')).toHaveCount(20)
  await expect(page.locator('.filters')).toContainText('100,000.01')
  await expect(page.locator('.filters')).toContainText('销售部')
  await expect(page.getByText(/2,100,000.21/)).toBeVisible()
  await page.getByLabel('下一页').click()
  await expect(page.getByText('HT-21')).toBeVisible()
  for(const format of ['Excel','CSV']) {
    const event=page.waitForEvent('download')
    await page.getByRole('button',{name:format,exact:true}).click()
    expect((await event).suggestedFilename()).toBe('contracts.'+(format==='Excel'?'xlsx':'csv'))
  }
  await page.getByText('调试信息').click()
  await expect(page.getByText('追踪摘要')).toBeVisible()
  await page.getByText('新建会话').click()
  await expect(page.locator('tbody tr')).toHaveCount(0)
  await page.getByLabel('切换会话').selectOption('s1')
  await expect(page.locator('tbody tr')).toHaveCount(20)
})

test('窄屏冲突取消与替换',async ({page})=>{
  await page.setViewportSize({width:390,height:844})
  await page.getByRole('button',{name:steps[0]}).click()
  for(const choice of ['取消修改','确认替换']) {
    await page.locator('textarea').fill('改为2024年')
    await page.locator('textarea').press('Enter')
    await page.getByRole('button',{name:choice}).click()
    await expect(page.getByText(choice+'完成')).toBeVisible()
  }
  await expect(page.locator('.filters')).toContainText('2024')
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(390)
})
