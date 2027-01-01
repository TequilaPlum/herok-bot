import { test, expect, button, send, active, bot, tab } from './harness'
import type { Page } from '@playwright/test'
import { gzipSync } from 'node:zlib'
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
test('1 · 蓝图创建和干净克隆', async ({ page }) => {
  await button(page, '新建助理').click()
  await page.getByLabel('工作内容').fill('陪我学习数学')
  await button(page, '学习导师').click()
  await button(page, '生成蓝图').click()
  await expect(page.getByRole('textbox', { name: '岗位', exact: true })).toHaveValue('陪我学习数学')
  await page.getByLabel('显示名称').fill('数学导师')
  await button(page, '创建助理').click()
  await expect(active(page)).toHaveAttribute('data-profile', 'study-tutor')
  await expect(active(page)).toHaveAttribute('data-connected', 'true')
  await expect(page.locator('.assistant').first()).toContainText('数学导师')
  await send(page, '源助理的私有对话')
  await expect(page.locator('.assistant').last()).toContainText('done')
  await expect(page.locator('.roster .bot-row').first()).toHaveAttribute('data-bot', 'study-tutor')
  await tab(page, '记忆')
  await page.getByPlaceholder('记忆主题').fill('math')
  await page.getByPlaceholder('记忆内容').fill('只复习微积分')
  await button(page, '添加记忆').click()
  await expect(page.getByTestId('private')).toContainText('只复习微积分')
  await tab(page, '动态')
  await expect(page.getByRole('button', { name: /Bot 的电脑/ })).toBeVisible()
  const routine = page.getByRole('switch', { name: /复习未掌握/ })
  await expect(routine).not.toBeChecked()
  await routine.click()
  await expect(routine).toBeChecked()
  await expect(page.getByLabel('执行计划')).toHaveCount(0)
  await page.locator('.routine .plain').first().click()
  await expect(page.getByText(/下次执行/)).toBeVisible()
  await page.getByLabel('执行计划').fill('30 8 * * *')
  await button(page, '更新计划').click()
  await expect(page.locator('.routine')).toContainText('30 8 * * *')
  await routine.click()
  await expect(routine).not.toBeChecked()
  await page.locator('.routine .plain').first().click()
  await expect(page.getByText('已暂停', { exact: true })).toBeVisible()
  await expect(page.getByText(/下次执行/)).toHaveCount(0)
  await button(page, '新建助理').click()
  await expect(page.getByText('只复制蓝图与技能，不复制历史/记忆/运行态')).toBeVisible()
  await page.getByLabel('新标识').fill('coach')
  await page.getByLabel('新名称').fill('新导师')
  await button(page, '干净克隆').click()
  await expect(page.locator('[data-bot="coach"]')).toContainText('新导师')
  await expect(active(page)).toHaveAttribute('data-profile', 'coach')
  await expect(active(page)).toHaveAttribute('data-connected', 'true')
  await expect(page.locator('.message')).toHaveCount(0)
  await tab(page, '记忆')
  await expect(page.locator('.distill')).toContainText('尚未运行')
  await button(page, '立即提炼').click()
  await expect(page.locator('.distill')).toContainText('无新增')
  await expect(page.getByTestId('private')).toContainText('暂无私有记忆')
  await expect(page.getByTestId('private')).not.toContainText('只复习微积分')
})

test('2 · 目标会话执行简报并带回结果', async ({ page, rig }) => {
  await button(page, '添加').click()
  await button(page, '委派给其他助理').click()
  await page.getByLabel('目标助理').selectOption('atlas')
  await page.getByPlaceholder('任务目标').fill('整理考点')
  await page.getByPlaceholder('已知事实').fill('明天考试')
  await page.getByPlaceholder('每行一个文件路径').fill('MEDIA:/tmp/math.pdf')
  await button(page, '交给助理').click()
  const receipt = page.getByTestId('receipt')
  await expect(receipt).toContainText('事实：明天考试')
  await expect(receipt).toContainText('文件：/tmp/math.pdf')
  await expect(receipt).toHaveAttribute('data-status', 'completed', { timeout: 30000 })
  expect(readFileSync(join(rig, 'calls.jsonl'), 'utf8')).toContain('fake-model')
  const record = (
    await (
      await page.request.get(new URL('/api/plugins/hermes-personal/handoffs?profile=default', page.url()).href)
    ).json()
  )[0]
  const transcript = await page.request.get(
    new URL(`/api/sessions/${record.target_session_id}/messages?profile=atlas`, page.url()).href
  )
  expect(transcript.ok()).toBeTruthy()
  expect((await transcript.json()).messages.find((m: { role: string }) => m.role === 'user').content).toBe(
    record.context_brief
  )
  await button(page, '带回结果').click()
  await expect(page.getByTestId('result')).toContainText('done')
  await button(page, '@atlas').click()
  await expect(active(page)).toHaveAttribute('data-profile', 'atlas')
  await button(page, '添加').click()
  await button(page, '委派给其他助理').click()
  await page.getByLabel('目标助理').selectOption('nova')
  await page.getByLabel('处理方式').selectOption('todo')
  await page.getByPlaceholder('任务目标').fill('整理笔记')
  await button(page, '交给助理').click()
  await expect(page.getByTestId('receipt').filter({ hasText: '整理笔记' })).toContainText('排队中')
  await bot(page, 'nova')
  await expect(button(page, '处理待办')).toBeVisible()
})

test('3 · 团队同步脱敏、召回和撤回', async ({ page }) => {
  const secret = 'sk-test-secret-12345678901234567890'
  await tab(page, '记忆')
  await page.getByPlaceholder('动态主题').fill('更新行程')
  await page.getByPlaceholder('同步摘要').fill('改到周三 ' + secret)
  await page.getByLabel('同步给').selectOption('atlas')
  await button(page, '发布动态').click()
  const event = page.getByTestId('team-event').filter({ hasText: '更新行程' })
  await expect(event).toContainText('[REDACTED]')
  await expect(event).not.toContainText(secret)
  await expect(page.locator('[data-bot=atlas] .unread')).toBeVisible()
  await bot(page, 'atlas')
  const banner = page.getByTestId('team-banner')
  await expect(banner).toContainText('改到周三 [REDACTED]')
  await expect(banner).not.toContainText(secret)
  await expect(button(page, '查看团队更新')).toBeVisible()
  await button(page, '撤回').click()
  await expect(banner).toHaveCount(0)
  await expect(page.locator('[data-bot=atlas] .unread')).toHaveCount(0)
  await expect(button(page, '安排下一步')).toBeVisible()
  await tab(page, '记忆')
  await expect(event).toContainText('已撤回')
  await bot(page, 'default')
  await send(
    page,
    'rig-tool-call: ' +
      JSON.stringify({
        name: 'share_to_team',
        arguments: { topic: '团队考试', summary: '周五下午', target_bots_or_tags: ['atlas'] }
      })
  )
  await expect(page.locator('.assistant').last()).toContainText('done')
  await bot(page, 'atlas')
  await expect(banner).toContainText('周五下午')
  await expect(button(page, '查看团队更新')).toBeVisible()
  await send(page, '查看我的安排')
  await expect(page.locator('.assistant').last()).toContainText('done')
  await expect(button(page, '安排下一步')).toBeVisible()
})

test('4 · 日程触发三路分流、健康灯和测试推送', async ({ page }) => {
  await tab(page, '记忆')
  await page.getByPlaceholder('日程名称').fill('毕业答辩')
  const date = new Date(Date.now() + 6 * 3600000)
  await page.getByLabel('日程时间').fill(new Date(+date - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16))
  await button(page, '添加日程').click()
  await expect(page.getByText('毕业答辩', { exact: true })).toBeVisible()
  await button(page, '收件箱').click()
  await expect(page.locator('[data-lamp]')).toHaveCount(8)
  await expect(page.locator('[data-lamp="distiller"]')).toContainText('自动提炼')
  await expect(page.locator('[data-lamp="push"]')).toHaveAttribute('data-status', 'warn')
  await expect(page.locator('[data-lamp="inbox"]')).toHaveAttribute('data-status', 'ok')
  await page.getByText('测试消息分流').click()
  for (const [body, result] of [
    ['无变化', '已静默'],
    ['**申请已受理**', '进入收件箱'],
    ['毕业答辩改期', '紧急，关联近期日程']
  ]) {
    await page.getByPlaceholder('信号标题').fill('通知')
    await page.getByPlaceholder('信号内容').fill(body)
    await button(page, '执行分流').click()
    await expect(page.locator('details output')).toHaveText(result)
  }
  await expect(page.locator('[data-route]')).toHaveCount(2)
  await expect(page.locator('[data-route="urgent"]')).toContainText('毕业答辩改期')
  await expect(page.locator('[data-route="inbox"] .inbox-body strong')).toHaveText('申请已受理')
  await expect(page.locator('[data-route="inbox"] .inbox-body')).not.toContainText('**')
  await page.locator('[data-route="urgent"] button').first().click()
  await expect(page.locator('[data-route="urgent"]')).toContainText('已读')
  await page.locator('[data-route="inbox"] button').last().click()
  await expect(page.locator('[data-route]')).toHaveCount(1)
  await button(page, '关闭收件箱').click()
  await button(page, '设置').click()
  await button(page, '健康状态').click()
  await expect(page.locator('[data-lamp]')).toHaveCount(8)
  await expect(page.locator('[data-lamp="distiller"]')).toContainText('自动提炼')
  await button(page, '免打扰与推送').click()
  await button(page, '测试推送').click()
  await expect(page.getByText('没有可用订阅，请先订阅推送')).toBeVisible()
})

test('5 · 零模型建议支持 Tab 和触屏点击', async ({ page, rig }) => {
  const editor = page.getByLabel('消息', { exact: true })
  const chip = button(page, '安排下一步')
  await expect(chip).toBeVisible()
  await editor.press('Tab')
  await expect(editor).toHaveValue('帮我确定今天最重要的一件事。')
  await editor.clear()
  await page.setViewportSize({ width: 390, height: 844 })
  await bot(page, 'default')
  await chip.click()
  await page.screenshot({ path: test.info().outputPath('mobile.png') })
  await expect(editor).toHaveValue('帮我确定今天最重要的一件事。')
  expect(existsSync(join(rig, 'calls.jsonl'))).toBeFalsy()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
  await send(page, '收到 MEDIA:/tmp/study.pdf')
  const reply = page.locator('.assistant').last()
  await expect(reply).toContainText('done')
  await expect(page.locator('.file')).toContainText('study.pdf')
  await expect(page.locator('.user')).not.toContainText('MEDIA:')
  await reply.selectText()
  await reply.dispatchEvent('keyup')
  await page.getByTestId('selection-toolbar').getByText('引用').click()
  await expect(page.getByTestId('reply-quote')).toContainText('回复 助理 · “done')
  await expect(editor).toHaveValue('')
  await expect(button(page, '发送')).toBeDisabled()
  // Close a real browser socket after sending the foreground probe. The next
  // connection must obtain a new ticket and restore the same stored chat.
  const ticket = page.waitForResponse((r) => r.url().includes('/socket-ticket?socket=gateway&profile=default'))
  const connected = page.waitForEvent('websocket')
  await page.evaluate(() => {
    const send = WebSocket.prototype.send
    WebSocket.prototype.send = function (data) {
      send.call(this, data)
      if (typeof data === 'string' && JSON.parse(data).method === 'gateway.ping') {
        WebSocket.prototype.send = send
        this.close()
      }
    }
    window.dispatchEvent(new Event('online'))
  })
  expect((await ticket).ok()).toBeTruthy()
  expect(new URL((await connected).url()).search).toBe('')
  await expect(active(page)).toHaveAttribute('data-connected', 'true')
  await expect(page.getByTestId('reply-quote')).toContainText('回复 助理 · “done')
  await expect(editor).toHaveValue('')
  await expect(reply).toContainText('done')
  await page.context().clearCookies()
  await page.evaluate(() => window.dispatchEvent(new Event('online')))
  await expect(button(page, '登录')).toBeVisible()
  await expect(active(page)).toHaveCount(0)
})

test('6 · 三助理切换与长会话流式预算', async ({ page }) => {
  const editor = page.getByLabel('消息', { exact: true })
  const messages = page.getByTestId('messages')
  await expect(page.locator('.message')).toHaveCount(120)
  await editor.fill('保留草稿')
  await page.screenshot({ path: test.info().outputPath('desktop.png') })
  await messages.evaluate((n) => {
    n.scrollTop = 180
  })
  await expect.poll(() => messages.evaluate((n) => n.scrollTop)).toBe(180)
  const samples = await page.evaluate(async () => {
    const view = '[data-testid="active-chat-view"]'
    let violation = false
    const observer = new MutationObserver(() => {
      if (document.querySelectorAll(view).length !== 1) violation = true
    })
    observer.observe(document.body, { subtree: true, childList: true })
    const samples: number[] = []
    for (const slug of Array(4).fill(['atlas', 'nova', 'default']).flat()) {
      // Switch in the same frame as the last scroll, before the browser delivers its scroll event.
      if (!samples.length) {
        await new Promise(requestAnimationFrame)
        document.querySelector<HTMLElement>('[data-testid="messages"]')!.scrollTop = 181
      }
      const t = performance.now()
      document.querySelector<HTMLButtonElement>(`[data-bot="${slug}"]`)!.click()
      do {
        await new Promise(requestAnimationFrame)
        if (performance.now() - t > 1500) throw Error('切换超时')
      } while (document.querySelector<HTMLElement>(view)?.dataset.profile !== slug)
      samples.push(performance.now() - t)
    }
    observer.disconnect()
    if (violation) throw Error('并存多个对话视图')
    return samples.sort((a, b) => a - b)
  })
  const median = (samples[5] + samples[6]) / 2
  expect(median).toBeLessThan(150)
  await expect(editor).toHaveValue('保留草稿')
  await expect(active(page)).toHaveAttribute('data-connected', 'true')
  await expect.poll(() => messages.evaluate((n) => n.scrollTop)).toBe(181)
  await expect(page.locator('.message')).toHaveCount(120)
  await page.evaluate(() => {
    const rows = [...document.querySelectorAll('.message')]
    const metrics = { changes: 0, frames: [] as number[], peak: 0 }
    const observer = new MutationObserver((m) => {
      metrics.changes += m.length
    })
    for (const row of rows)
      observer.observe(row, { characterData: true, childList: true, attributes: true, subtree: true })
    let start = performance.now(),
      running = true
    function sample(now: number) {
      if (!running) return
      metrics.peak = Math.max(metrics.peak, document.querySelectorAll('*').length)
      metrics.frames.push(now - start)
      start = now
      requestAnimationFrame(sample)
    }
    requestAnimationFrame(sample)
    Object.assign(window, {
      finishBudget: () => {
        observer.disconnect()
        running = false
        return { ...metrics, stable: rows.every((r) => r.isConnected) }
      }
    })
  })
  await send(page, '[[stream: 12]]')
  const reply = page.locator('.assistant').last()
  await expect(reply).toContainText('Line 1 of the long reply.')
  await expect(reply).not.toContainText('Line 12')
  await messages.evaluate((n) => {
    n.scrollTop = 200
  })
  await editor.pressSequentially('阅读时输入')
  await expect(reply).toContainText('Line 12 of the long reply.')
  await expect(button(page, '发送')).toBeEnabled()
  await expect(editor).toHaveValue('阅读时输入')
  expect(await messages.evaluate((n) => n.scrollTop)).toBe(200)
  const metrics = await page.evaluate(() =>
    (
      window as unknown as { finishBudget: () => { changes: number; stable: boolean; peak: number; frames: number[] } }
    ).finishBudget()
  )
  const p95 = metrics.frames.sort((a, b) => a - b)[Math.floor(metrics.frames.length * 0.95)]
  expect(metrics.peak).toBeLessThan(600)
  expect(metrics.stable).toBeTruthy()
  expect(metrics.changes).toBe(0)
  expect(metrics.frames.length).toBeGreaterThan(10)
  expect(p95).toBeLessThan(80)
  const html = readFileSync('dist/index.html', 'utf8')
  const assets = new Set([...html.matchAll(/(?:src|href)="(\/assets\/[^"]+\.js)"/g)].map((m) => m[1]))
  const bytes = [...assets].reduce((total, path) => total + gzipSync(readFileSync('dist' + path)).length, 0)
  expect(bytes).toBeGreaterThan(0)
  expect(bytes).toBeLessThan(350 * 1024)
  console.log(
    `switch median ${median.toFixed(1)}ms, frame p95 ${p95.toFixed(1)}ms, peak DOM ${metrics.peak}, history mutations ${metrics.changes}, gzip ${bytes} bytes`
  )
})

test('7 · 信息源缓存预览、订阅去重和登录提示', async ({ page }) => {
  await button(page, '收件箱').click()
  const region = page.getByRole('region', { name: '信息源', exact: true })
  const url = 'https://x.com/research/status/42'
  await expect(page.locator('[data-lamp="connectors"]')).toHaveAttribute('data-status', 'ok')
  await button(page, '关闭收件箱').click()
  await button(page, '连接应用').click()
  await expect(page.locator('[data-platform]')).toHaveCount(4)
  await expect(page.getByRole('region', { name: '官方连接器' })).toContainText(/当前环境暂无可用的官方连接器|已?连接$/)
  await button(page, '管理 X').click()
  await region.getByLabel('内容链接').fill(url)
  await button(page, '读取内容').click()
  await expect(region.getByText('来自缓存')).toBeVisible()
  await expect(region.getByText('有配套数据')).toBeVisible()
  await expect(region.getByRole('link', { name: /本周论文/ })).toHaveAttribute('href', url)
  await region.getByText('添加订阅').click()
  await region.getByLabel('平台').selectOption('x')
  await region.getByLabel('订阅目标').fill(url)
  await region.getByLabel('名称').fill('研究动态')
  await region.getByLabel('标签').fill('论文，进展')
  await button(page, '保存订阅').click()
  await expect(region.getByText(/论文 · 进展/)).toBeVisible()
  await button(page, '检查更新').click()
  await expect(region.getByText(/新增 1 条/)).toBeVisible()
  await button(page, '检查更新').click()
  await expect(region.getByText(/新增 0 条/)).toBeVisible()
  await button(page, '关闭连接应用').click()
  await button(page, '收件箱').click()
  await expect(page.locator('[data-route="inbox"]')).toHaveCount(1)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.reload()
  await button(page, '连接应用').click()
  await button(page, '管理 X').click()
  await button(page, '删除订阅 研究动态').click()
  await expect(button(page, '检查更新')).toHaveCount(0)
  await region.getByText(/近期缓存/).click()
  await region.getByRole('button', { name: '预览' }).click()
  await expect(region.getByText('有配套数据')).toBeVisible()
  await region.getByLabel('内容链接').fill('https://example.org/unsupported')
  await button(page, '读取内容').click()
  await expect(region.getByRole('alert')).toContainText('公开链接')
  await page.route('**/connectors/fetch?*', (route) =>
    route.fulfill({
      status: 502,
      json: {
        detail: '需要登录',
        platform: 'x',
        code: 'auth_expired',
        user_action: 'X 登录态已过期，请在共享浏览器中重新登录后重试',
        retryable: false
      }
    })
  )
  await region.getByLabel('内容链接').fill(url)
  await region.getByLabel('跳过缓存').check()
  await button(page, '读取内容').click()
  await expect(region.getByRole('alert')).toContainText('请在共享浏览器中重新登录')
  expect(await region.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
})

test('8 · 手机双屏导航、详情面板与资料库', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Hermes' })).toBeVisible()
  await expect(active(page)).toBeHidden()
  await page.screenshot({ path: test.info().outputPath('roster.png') })
  await bot(page, 'atlas')
  await expect(active(page)).toHaveCount(1)
  await expect(active(page)).toHaveAttribute('data-profile', 'atlas')
  await expect(page.locator('.roster')).toBeHidden()
  await send(page, '资料 MEDIA:/tmp/study.pdf 和 MEDIA:"/tmp/my file.jpg"')
  await expect(page.locator('.assistant').last()).toContainText('done')
  await button(page, '返回').click()
  await expect(page.locator('[data-bot="atlas"]')).toContainText('done')
  await bot(page, 'atlas')
  await page.locator('.bot-pill').click()
  const sheet = page.getByRole('dialog', { name: '助理详情' })
  await expect(sheet).toBeVisible()
  await expect(sheet.getByText('例行任务')).toBeVisible()
  await expect(sheet.locator('.computer')).toContainText('Bot 的电脑')
  await page.screenshot({ animations: 'disabled', path: test.info().outputPath('inspector.png') })
  await sheet.locator('.computer').click()
  const computer = page.getByRole('dialog', { name: 'Bot 的电脑' })
  await expect(computer.getByRole('button', { name: /启动桌面|停止桌面/ })).toBeVisible()
  await button(page, '关闭Bot 的电脑').click()
  await tab(page, '记忆')
  await expect(sheet.getByTestId('private')).toBeVisible()
  await tab(page, '资料库')
  await expect(sheet.locator('.file')).toHaveCount(2)
  await sheet.getByRole('searchbox').fill('study')
  await expect(sheet.locator('.file')).toHaveCount(1)
  await expect(sheet.locator('.file')).toContainText('study.pdf')
  await button(page, '关闭助理详情').click()
  await button(page, '返回').click()
  await expect(page.locator('.roster')).toBeVisible()
  await expect(active(page)).toHaveCount(1)
})

test('9 · 桌面详情、连接应用与外观和快捷键持久化', async ({ page }) => {
  await button(page, '搜索').click()
  await page.getByRole('searchbox').fill('nov')
  await expect(page.locator('.bot-row')).toHaveCount(1)
  await button(page, '关闭搜索').click()
  await tab(page, '动态')
  await expect(page.locator('.computer')).toContainText(/未安装|休眠中|运行中/)
  await page.screenshot({ path: test.info().outputPath('details.png') })
  await button(page, '助理设置').click()
  await page.screenshot({ path: test.info().outputPath('settings.png') })
  await page.getByRole('combobox', { name: '主题', exact: true }).selectOption('light')
  await page.getByRole('switch').click()
  await button(page, '关闭设置').click()
  await page.reload()
  await expect(active(page)).toHaveAttribute('data-connected', 'true')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await expect(page.locator('body')).toHaveCSS('color', 'rgb(20, 20, 22)')
  const editor = page.getByLabel('消息', { exact: true })
  await editor.fill('第一行')
  await editor.press('Enter')
  await expect(editor).toHaveValue('第一行\n')
  await editor.press('Control+Enter')
  await expect(page.locator('.assistant').last()).toContainText('done')
  await button(page, '设置').click()
  await page.getByRole('combobox', { name: '主题', exact: true }).selectOption('dark')
  await button(page, '关闭设置').click()
  await button(page, '连接应用').click()
  await expect(page.locator('[data-platform]')).toHaveCount(4)
  await expect(page.getByRole('region', { name: '官方连接器' })).toBeVisible()
  await page.screenshot({ path: test.info().outputPath('apps.png') })
  await button(page, '自媒体信息源').click()
  await page.getByRole('searchbox').fill('Reddit')
  await expect(page.locator('[data-platform]')).toHaveCount(1)
  await button(page, 'Bot 模板').click()
  await expect(page.getByLabel('工作内容')).toBeVisible()
})

test('10 · 模拟网关桌面启停、隐私暂停与账户授权回执', async ({ page }) => {
  await page.evaluate(() => {
    const original = WebSocket.prototype.send
    let running = false,
      shots = 0
    const canvas = document.createElement('canvas')
    const jpeg = canvas.toDataURL('image/jpeg')
    const issued: string[] = []
    window.open = (url) => {
      issued.push(String(url))
      return null
    }
    Object.assign(window, { issued })
    WebSocket.prototype.send = function (data) {
      if (typeof data !== 'string') return original.call(this, data)
      const { method, id, params } = JSON.parse(data)
      if (!method?.startsWith('display.') && !method?.startsWith('connectors.')) return original.call(this, data)
      if (params.profile !== 'default' || params.force) throw Error('非预期的档案或强制操作')
      let result
      if (method === 'display.thumbnail') {
        shots++
        result = shots === 2 ? { data_url: null, suppressed: 'human_has_control' } : { data_url: jpeg }
      } else if (method.startsWith('display.')) {
        if (method === 'display.start') running = true
        if (method === 'display.stop') running = false
        result = {
          profile: 'default',
          profile_key: 'default',
          running,
          installed: true,
          supported: true,
          missing: [],
          geometry: '1280x800',
          placement: 'gateway',
          lease: { holder: 'agent', epoch: 0 },
          stopped: !running
        }
      } else if (method === 'connectors.catalog') {
        result = {
          connectors: ['mail', 'calendar'].map((slug) => ({
            slug,
            name: slug,
            description: '日常办公',
            category: 'office'
          }))
        }
      } else if (method === 'connectors.accounts') {
        result = { accounts: [{ connector: 'mail', connection_id: 'account-1', status: 'active', active: true }] }
      } else if (method === 'connectors.connect') {
        if (params.owner?.type !== 'account' || params.connectors.join(',') !== 'calendar') throw Error('授权范围错误')
        result = {
          op_id: 'fixture',
          seq: 1,
          deadline_at: Date.now() / 1000 + 60,
          settled: false,
          targets: [
            {
              name: 'calendar',
              kind: 'connector',
              state: 'initiated',
              action: 'connect',
              connect_url: 'https://example.org/authorize'
            }
          ]
        }
      } else throw Error('非预期的方法')
      queueMicrotask(() =>
        this.dispatchEvent(new MessageEvent('message', { data: JSON.stringify({ jsonrpc: '2.0', id, result }) }))
      )
    }
  })
  await tab(page, '动态')
  await page.locator('.computer').click()
  await button(page, '启动桌面').click()
  const shot = page.locator('.desktop .screen img')
  await expect(shot).toBeVisible()
  await expect(page.getByText(/有人正在操作电脑/)).toBeVisible()
  await expect(shot).toHaveCount(0)
  await expect(button(page, '停止桌面')).toBeDisabled()
  await expect(shot).toBeVisible()
  await button(page, '停止桌面').click()
  await expect(button(page, '启动桌面')).toBeEnabled()
  await expect(shot).toHaveCount(0)
  await button(page, '关闭Bot 的电脑').click()
  await button(page, '连接应用').click()
  await expect(page.getByText('已连接 1 个')).toBeVisible()
  await expect(button(page, '已连接')).toBeDisabled()
  await button(page, '连接').click()
  await expect(page.getByRole('link', { name: /继续在新窗口授权/ })).toHaveAttribute(
    'href',
    'https://example.org/authorize'
  )
  expect(await page.evaluate(() => (window as unknown as { issued: string[] }).issued)).toEqual([
    'https://example.org/authorize'
  ])
})

test('11 · 会话和资料库都能预览及下载真实图片', async ({ page, rig }) => {
  const image = join(rig, 'home', 'preview.png')
  const bytes = await page.locator('.bot-pill').screenshot({ path: image })
  await send(page, 'MEDIA:' + image)
  await expect(page.locator('.assistant').last()).toContainText('done')
  const card = active(page).locator('.inline-image')
  await expect(card.locator('img')).toHaveJSProperty('naturalWidth', bytes.readUInt32BE(16))
  await card.getByRole('button', { name: '放大 preview.png' }).click()
  const lightbox = page.getByRole('dialog', { name: 'preview.png' })
  await expect(lightbox).toBeVisible()
  const saving = page.waitForEvent('download')
  await lightbox.getByRole('button', { name: '下载' }).click()
  expect(readFileSync(await (await saving).path()).equals(bytes)).toBeTruthy()
  await page.mouse.click(5, 5)
  await expect(lightbox).toHaveCount(0)
  await send(page, 'MEDIA:' + join(rig, 'home', 'missing.jpg'))
  await expect(active(page).locator('.file')).toContainText('missing.jpg')
  await expect(active(page).locator('.file').getByRole('button', { name: '下载' })).toBeVisible()
  await tab(page, '资料库')
  const library = page.locator('.library .file').filter({ hasText: 'preview.png' })
  await library.getByRole('button', { name: '预览' }).click()
  await expect(library.getByRole('img', { name: '文件预览' })).toBeVisible()
  const download = page.waitForEvent('download')
  await library.getByRole('button', { name: '下载' }).click()
  const file = await download
  expect(file.suggestedFilename()).toBe('preview.png')
  expect(readFileSync(await file.path()).equals(bytes)).toBeTruthy()
})

async function observeChat(page: Page) {
  const frames: { method: string; params: Record<string, unknown> }[] = []
  page.on('websocket', (socket) =>
    socket.on('framesent', ({ payload }) => {
      const frame = JSON.parse(String(payload))
      if (['prompt.submit', 'file.attach', 'image.attach_bytes'].includes(frame.method)) frames.push(frame)
    })
  )
  await page.reload()
  await expect(active(page)).toHaveAttribute('data-connected', 'true')
  return (method: string) => frames.filter((f) => f.method === method).map((f) => f.params)
}

test('12 · 加号菜单选择真实文件，移除与单独发送', async ({ page }) => {
  const calls = await observeChat(page)
  await button(page, '添加').click({ timeout: 3000 })
  const add = button(page, '添加附件')
  await expect(add).toBeVisible()
  await expect(active(page).locator('form')).toHaveCount(0)
  await page.screenshot({ path: test.info().outputPath('menu.png') })
  await page.keyboard.press('Escape')
  await expect(add).toBeHidden()
  await button(page, '添加').click()
  await page.getByLabel('消息', { exact: true }).click()
  await expect(add).toBeHidden()
  await button(page, '添加').click()
  const picker = page.waitForEvent('filechooser')
  const response = page.waitForResponse((r) => new URL(r.url()).pathname === '/api/chat/file-upload')
  await add.click()
  await (
    await picker
  ).setFiles(
    ['drop.txt', 'keep.txt'].map((name) => ({
      name,
      mimeType: 'text/plain',
      buffer: Buffer.from('sample ' + name)
    }))
  )
  const upload = await response
  expect(upload.request().method()).toBe('POST')
  expect(new URL(upload.url()).searchParams.get('profile')).toBe('default')
  expect(upload.ok()).toBe(true)
  const chips = page.getByTestId('attachment-chip')
  await expect(chips).toHaveCount(2)
  await expect(button(page, '发送')).toBeEnabled()
  expect(calls('file.attach')).toHaveLength(2)
  expect(calls('file.attach')).toContainEqual(
    expect.objectContaining({
      name: 'keep.txt',
      profile: 'default',
      path: expect.any(String),
      session_id: expect.any(String)
    })
  )
  await button(page, '移除 drop.txt').click()
  await expect(chips).toHaveCount(1)
  await expect(chips).toContainText('keep.txt')
  await button(page, '发送').click()
  await expect(chips).toHaveCount(0)
  await expect(page.locator('.assistant').last()).toContainText('done')
  await expect(page.locator('.user')).toContainText(/@file:.*keep\.txt/)
  await expect(page.locator('.user')).not.toContainText('drop.txt')
  await page.route('**/api/chat/file-upload?*', (route) => route.fulfill({ json: { ok: true } }))
  await page.getByLabel('消息', { exact: true }).fill('保留正文')
  await active(page)
    .locator('input[type=file]')
    .setInputFiles({ name: 'bad.txt', mimeType: 'text/plain', buffer: Buffer.from('error') })
  await expect(chips.getByRole('alert')).toContainText('响应格式异常')
  await expect(button(page, '发送')).toBeDisabled()
  await button(page, '移除 bad.txt').click()
  await expect(page.getByLabel('消息', { exact: true })).toHaveValue('保留正文')
  await expect(button(page, '发送')).toBeEnabled()
  expect(calls('file.attach')).toHaveLength(2)
})

test('13 · 选区引用、历史还原和跨段批注', async ({ page }) => {
  const calls = await observeChat(page)
  const editor = page.getByLabel('消息', { exact: true })
  await send(page, '先检查摘要，再校对表格')
  await expect(page.locator('.assistant').last()).toContainText('done')
  const source = page.locator('.user').first()
  const toolbar = page.getByTestId('selection-toolbar')
  async function highlight(text: string) {
    await source.evaluate((node, text) => {
      const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT)
      for (let part = walker.nextNode(); part; part = walker.nextNode()) {
        const start = part.textContent!.indexOf(text)
        if (start < 0) continue
        const range = document.createRange()
        range.setStart(part, start)
        range.setEnd(part, start + text.length)
        window.getSelection()!.removeAllRanges()
        window.getSelection()!.addRange(range)
        return
      }
      throw Error('缺少文字 ' + text)
    }, text)
    await expect(toolbar).toBeVisible({ timeout: 3000 })
    const box = (await toolbar.boundingBox())!
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.y).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width)
    expect(box.y + box.height).toBeLessThanOrEqual(page.viewportSize()!.height)
  }
  await highlight('检查摘要')
  await page.screenshot({ path: test.info().outputPath('selection.png') })
  await toolbar.getByText('引用').click()
  await expect(editor).toHaveValue('')
  await expect(editor).toBeFocused()
  const quote = page.getByTestId('reply-quote')
  await expect(quote).toContainText('检查摘要')
  await send(page, '请继续')
  await expect(quote).toHaveCount(0)
  const header = page.locator('.user').last().getByTestId('reply-header')
  await expect(header).toContainText('检查摘要')
  expect(calls('prompt.submit')[1]).toMatchObject({
    text: '请继续',
    reply_to: { author: 'user', excerpt: '检查摘要', message_id: expect.any(String) }
  })
  await expect(page.locator('.assistant')).toHaveCount(2)
  await expect(page.locator('.assistant').last()).toContainText('done')
  await page.reload()
  await expect(header).toContainText('检查摘要')
  const tray = page.getByTestId('annotations-tray')
  const comment = page.getByPlaceholder('输入批注或修改意见…')
  for (const [snippet, note] of [
    ['检查摘要', '精简'],
    ['校对表格', '补充单位']
  ]) {
    await highlight(snippet)
    await toolbar.getByText('批注').click()
    await comment.fill(note)
    await comment.press('Enter')
  }
  await expect(tray).toContainText('2 条批注')
  await tray.getByText('精简').click()
  await tray.getByRole('textbox').fill('精简至三句')
  await tray.getByRole('textbox').press('Enter')
  await page.screenshot({ path: test.info().outputPath('annotations.png') })
  const assistant = page.locator('.assistant').last()
  await assistant.hover()
  await assistant.getByRole('button', { name: '引用整条消息' }).click()
  await editor.fill('保留上一条引用')
  await highlight('摘要')
  await bot(page, 'atlas')
  await expect(toolbar).toHaveCount(0)
  await expect(tray).toHaveCount(0)
  await expect(quote).toHaveCount(0)
  await expect(editor).toHaveValue('')
  await bot(page, 'default')
  await expect(editor).toHaveValue('保留上一条引用')
  await editor.clear()
  await expect(quote).toContainText('回复 助理 · “done')
  await button(page, '移除引用').click()
  await expect(tray).toContainText('2 条批注')
  await button(page, '发送').click()
  await expect(tray).toHaveCount(0)
  await expect(page.locator('.user')).toHaveCount(3)
  await expect(page.locator('.user').last()).toHaveText(
    '针对以下内容的批注：\n1. 「检查摘要」\n   批注：精简至三句\n2. 「校对表格」\n   批注：补充单位'
  )
  await expect(page.locator('.assistant').last()).toContainText('done')
})

test.describe('移动端', () => {
  test.use({ hasTouch: true })
  test('14 · 粘贴、拖入图片，移除后不夹带，支持只发送图片', async ({ page }) => {
    const calls = await observeChat(page)
    await page.setViewportSize({ width: 390, height: 844 })
    await bot(page, 'default')
    const chip = page.getByTestId('attachment-chip')
    const editor = page.getByLabel('消息', { exact: true })
    async function addImage(paste: boolean) {
      await editor.evaluate(async (node, paste) => {
        const canvas = document.createElement('canvas')
        canvas.width = canvas.height = 64
        const ctx = canvas.getContext('2d')!
        ctx.fillStyle = paste ? 'green' : 'blue'
        ctx.fillRect(0, 0, 64, 64)
        const png = await new Promise<Blob>((resolve) => canvas.toBlob((blob) => resolve(blob!)))
        const data = new DataTransfer()
        data.items.add(new File([png], paste ? 'paste.png' : 'drop.png', { type: 'image/png' }))
        const init = { bubbles: true, cancelable: true }
        if (paste) node.dispatchEvent(new ClipboardEvent('paste', { ...init, clipboardData: data }))
        else node.dispatchEvent(new DragEvent('drop', { ...init, dataTransfer: data }))
      }, paste)
      await expect.poll(() => chip.locator('img').evaluate((img) => (img as HTMLImageElement).naturalWidth)).toBe(64)
      await expect(button(page, '发送')).toBeEnabled()
    }
    await addImage(true)
    await button(page, '移除 paste.png').click()
    await expect(chip).toHaveCount(0)
    await expect(button(page, '发送')).toBeDisabled()
    await send(page, '不带图片')
    await expect(page.locator('.assistant').last()).toContainText('done')
    expect(calls('prompt.submit')[0]).not.toHaveProperty('attachments')
    const assistant = page.locator('.assistant').last()
    await assistant.tap()
    const quick = assistant.getByRole('button', { name: '引用整条消息' })
    await expect(quick).toHaveCSS('opacity', '1')
    await quick.tap()
    await expect(page.getByTestId('reply-quote')).toContainText('回复 助理 · “done')
    await button(page, '移除引用').tap()
    await addImage(false)
    await page.screenshot({ path: test.info().outputPath('image.png') })
    await button(page, '发送').click()
    await expect(page.locator('.assistant')).toHaveCount(2)
    await expect(page.locator('.assistant').last()).toContainText('done')
    await expect(chip).toHaveCount(0)
    expect(calls('image.attach_bytes').map((call) => call.filename)).toEqual(['paste.png', 'drop.png'])
    await expect(page.locator('.user').last().getByRole('img', { name: 'drop.png' })).toHaveJSProperty(
      'naturalWidth',
      64
    )
    expect(calls('prompt.submit')[1]).toMatchObject({
      text: '',
      attachments: [{ mime: 'image/png', path: expect.any(String) }]
    })
    await addImage(true)
    const picker = page.waitForEvent('filechooser')
    await button(page, '添加').tap()
    await button(page, '添加附件').tap()
    await (
      await picker
    ).setFiles({ name: 'second.png', mimeType: 'image/png', buffer: await page.locator('.bot-pill').screenshot() })
    await send(page, '对比这两张图片')
    const user = page.locator('.user').last()
    await expect(user).toContainText('对比这两张图片')
    await expect(user.locator('img')).toHaveCount(2)
    await expect(user.locator('img').first()).toHaveJSProperty('naturalWidth', 64)
    await expect(user.locator('img').last()).toHaveAttribute('src', /^blob:/)
    await expect(page.locator('.assistant').last()).toContainText('done')
    expect(calls('prompt.submit')[2].attachments).toHaveLength(2)
    await page.screenshot({ path: test.info().outputPath('sent-images.png') })
    const urls = await page.locator('.user img').evaluateAll((nodes) => nodes.map((n) => (n as HTMLImageElement).src))
    await page.evaluate(() => {
      const revoke = URL.revokeObjectURL
      const released: string[] = []
      URL.revokeObjectURL = (url) => {
        released.push(url)
        revoke(url)
        document.body.dataset.released = JSON.stringify(released)
      }
    })
    await page.route('**/chat/history?*', (route) => route.fulfill({ status: 401 }))
    await button(page, '返回').tap()
    await bot(page, 'atlas')
    await expect(page.getByLabel('账号')).toBeVisible()
    expect(JSON.parse((await page.locator('body').getAttribute('data-released'))!)).toEqual(
      expect.arrayContaining(urls)
    )
  })
})

test('15 · Markdown 排版、安全链接、复制与窄屏换行', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const json = JSON.stringify({ q_pending: 'x'.repeat(220) })
  await send(
    page,
    [
      '**bold** `inline_code` *斜体* ***组合*** ~~删除~~',
      '# 标题',
      '1. list item',
      '   - nested',
      '',
      '> 引用',
      '',
      '---',
      '',
      '```json',
      json,
      '```',
      '',
      '| A | B |',
      '| --- | --- |',
      '| one | two |',
      '',
      '[safe](https://example.org) https://example.com [x](javascript:alert(1))',
      '<img src=x onerror=alert(1)>',
      '',
      json,
      '',
      'MEDIA:/tmp/notes.pdf'
    ].join('\n')
  )
  const bubble = page.locator('.message.user').last()
  await expect(bubble).toContainText(json)
  await page.screenshot({ path: test.info().outputPath('markdown.png') })
  await expect(bubble.locator('strong').first()).toHaveText('bold', { timeout: 1500 })
  await expect(bubble.locator('p code')).toHaveText('inline_code')
  await expect(bubble.locator('em strong, strong em')).toHaveText('组合')
  await expect(bubble.locator('del')).toHaveText('删除')
  await expect(bubble.locator('ol > li')).toContainText('list item')
  await expect(bubble.locator('ol ul li')).toHaveText('nested')
  await expect(bubble.locator('blockquote')).toContainText('引用')
  await expect(bubble.locator('hr')).toHaveCount(1)
  await expect(bubble.locator('h1')).toHaveText('标题')
  await expect(bubble.locator('pre code')).toHaveText(json)
  await bubble.getByRole('button', { name: '复制', exact: true }).click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(json)
  await expect(bubble.locator('table td')).toHaveText(['one', 'two'])
  await expect(bubble.locator('a')).toHaveCount(2)
  await expect(bubble.locator('a').first()).toHaveAttribute('rel', 'noopener noreferrer')
  await expect(bubble.locator('a').first()).toHaveAttribute('target', '_blank')
  await expect(bubble.locator('img, a[href^="javascript:" i]')).toHaveCount(0)
  await expect(bubble.locator('.file')).toContainText('notes.pdf')
  await expect(page.locator('[data-bot=default] small')).not.toContainText('**')
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 820 })
    if (width === 390) await bot(page, 'default')
    for (const node of [bubble, page.getByTestId('messages')]) {
      expect(await node.evaluate((n) => n.scrollWidth - n.clientWidth)).toBeLessThanOrEqual(2)
    }
    expect(await bubble.locator('pre').evaluate((n) => n.scrollWidth > n.clientWidth)).toBeTruthy()
  }
})

test('16 · 助理唤醒前读取历史，切回时复用连接', async ({ page }) => {
  await page.evaluate(() => {
    const send = WebSocket.prototype.send
    WebSocket.prototype.send = function (data) {
      if (typeof data === 'string' && JSON.parse(data).method === 'session.resume') {
        document.body.dataset.resumes = String(Number(document.body.dataset.resumes || 0) + 1)
        setTimeout(() => {
          if (this.readyState === WebSocket.OPEN) send.call(this, data)
        }, 2500)
      } else send.call(this, data)
    }
  })
  const compressed = await page.request.get(
    new URL('/api/plugins/hermes-personal/chat/history?profile=nova', page.url()).href
  )
  expect(await compressed.json()).toMatchObject({
    root_session_id: 'root',
    session_id: 'tip',
    messages: [{ text: '原始请求' }, { text: '压缩前回复' }, { text: '压缩后跟进' }]
  })
  const preview = page.locator('[data-bot=atlas] small')
  await expect(preview).toHaveText('是否需要介入：当前无异常告警')
  const elapsed = await page.evaluate(async () => {
    const start = performance.now()
    document.querySelector<HTMLButtonElement>('[data-bot=atlas]')!.click()
    while (!document.querySelector('.message.assistant')?.textContent?.includes('当前无异常告警')) {
      await new Promise(requestAnimationFrame)
      if (performance.now() - start >= 600) break
    }
    return performance.now() - start
  })
  console.log('cold REST history', elapsed.toFixed(1), 'ms')
  expect(elapsed).toBeLessThan(200)
  expect(
    await page.evaluate(() =>
      performance.getEntriesByType('resource').some(({ name }) => {
        const url = new URL(name)
        return (
          (url.pathname.endsWith('/chat/bootstrap') && url.searchParams.get('profile') === 'default') ||
          (url.pathname.endsWith('/chat/history') && url.searchParams.get('profile') === 'atlas')
        )
      })
    )
  ).toBeTruthy()
  await expect(page.locator('[data-bot=nova] small')).toHaveText('压缩后跟进')
  await expect(active(page)).toHaveAttribute('data-connected', 'false')
  await expect(page.locator('.message')).toHaveCount(2)
  const assistant = page.locator('.message.assistant')
  await expect(assistant.locator('strong')).toHaveText('是否需要介入')
  expect(await assistant.evaluate((n) => n.scrollWidth - n.clientWidth)).toBeLessThanOrEqual(2)
  await assistant.hover()
  await assistant.getByRole('button', { name: '引用整条消息' }).click()
  await expect(page.getByTestId('reply-quote')).toContainText('当前无异常告警')
  await expect(page.locator('.file')).toContainText('report.pdf')
  await expect(page.locator('body')).toHaveAttribute('data-resumes', '1')
  await page.getByLabel('消息', { exact: true }).fill('保留草稿')
  await expect(button(page, '发送')).toBeDisabled()
  await bot(page, 'default')
  await bot(page, 'atlas')
  const original = await page.locator('.message.assistant').elementHandle()
  await expect(button(page, '发送')).toBeEnabled()
  await expect(page.locator('body')).toHaveAttribute('data-resumes', '1')
  expect(await original!.evaluate((node) => node.isConnected)).toBeTruthy()
  await expect(page.locator('.message')).toHaveCount(2)
  await expect(page.locator('.assistant:empty')).toHaveCount(0)
  await expect(preview).toHaveText('是否需要介入：当前无异常告警')
})

test('17 · 三轮对话自动提炼，手机可查看并再次检查', async ({ page }) => {
  await bot(page, 'atlas')
  await expect(active(page)).toHaveAttribute('data-connected', 'true')
  const plan = {
    shared_facts: [{ id: null, category: 'preference', title: '回复语言', content: '优先中文' }],
    key_events: [],
    private_memories: [],
    team_shares: []
  }
  const status = async () => {
    const url = new URL('/api/plugins/hermes-personal/memory/distill/status?profile=atlas', page.url())
    const result = await page.request.get(url.href)
    return (await result.json()).find((entry: { bot_slug: string }) => entry.bot_slug === 'atlas')
  }
  for (const [index, message] of [
    '你好',
    '记住我的语言偏好',
    '请用中文 [[steps: {extract} ' + JSON.stringify(plan) + ']]'
  ].entries()) {
    await send(page, message)
    await expect(page.locator('.assistant').nth(index)).toContainText(index === 2 ? '优先中文' : 'done')
    if (index < 2) expect((await status()).last_run_at).toBeNull()
  }
  await expect.poll(status, { timeout: 45000 }).toMatchObject({ last_status: 'ok', last_counts: { shared_facts: 1 } })
  await page.setViewportSize({ width: 390, height: 844 })
  await tab(page, '记忆')
  await expect(page.locator('.distill')).toContainText('已完成')
  await expect(page.locator('.memory article')).toContainText('回复语言')
  await button(page, '立即提炼').click()
  await expect(page.locator('.distill')).toContainText('无新增')
  expect(await page.locator('.distill').evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
})

test('19 · 多条置顶消息、工作区 Markdown 相对配图预览与超链接直跳', async ({ page, rig }) => {
  const { mkdirSync, writeFileSync } = await import('node:fs')
  const courseDir = join(rig, 'home/.hermes/workspace/course')
  mkdirSync(join(courseDir, 'images'), { recursive: true })
  const slide = await page.evaluate(() => {
    const canvas = document.createElement('canvas')
    canvas.width = 1440
    canvas.height = 640
    const ctx = canvas.getContext('2d')!
    ctx.fillStyle = '#f1f5fb'
    ctx.fillRect(0, 0, 1440, 640)
    ctx.fillStyle = '#24569c'
    ctx.font = 'bold 28px sans-serif'
    ctx.fillText('CME 295     /     LECTURE 02', 80, 95)
    ctx.fillStyle = '#142d50'
    ctx.font = 'bold 56px sans-serif'
    ctx.fillText('Transformer  的计算流程', 80, 195)
    ctx.fillRect(100, 390, 1200, 4)
    ctx.textAlign = 'center'
    for (const [i, label] of ['输入嵌入', '自注意力', '前馈网络', '输出概率'].entries()) {
      ctx.fillStyle = i === 1 ? '#24569c' : '#fff'
      ctx.beginPath()
      ctx.roundRect(80 + 330 * i, 300, 280, 184, 20)
      ctx.fill()
      ctx.fillStyle = i === 1 ? '#fff' : '#142d50'
      ctx.font = 'bold 36px sans-serif'
      ctx.fillText(label, 220 + 330 * i, 405)
    }
    return canvas.toDataURL().split(',')[1]
  })
  writeFileSync(join(courseDir, 'images/fig1.png'), Buffer.from(slide, 'base64'))
  const docPath = join(courseDir, 'lecture.md')
  const topics = ['词元与嵌入', '自注意力机制', '位置编码', '前馈网络', '残差连接', '归一化', '解码策略']
  const slides = Array.from({ length: 116 }, (_, i) => [
    `### 第 ${i + 2} 页 · ${topics[i % topics.length]}`,
    '![模型结构](images/fig1.png)',
    '给定一段输入序列，模型为每个词元生成一个向量。注意力层根据上下文更新这些向量，输出层再预测下一个词元的概率分布。'.repeat(3)
  ].join('\n\n'))
  writeFileSync(docPath, [
    '# 第一章 架构设计',
    '本节从 **Transformer** 的计算流程出发，了解频率项 $\\omega_i$ 与相对位置点积 $\\cos(\\omega_i (m - n))$（预算 $5 到 $10 保持纯文本）。',
    '$$\\text{Attention}(Q,K,V) = \\text{softmax}\\left(\\frac{QK^\\top}{\\sqrt{d_k}}\\right)V$$',
    '参考链接（https://example.com/herok-docs）',
    '第二节 *示意图*\n----------------',
    '![结构图](images/fig1.png)',
    '> 观察每一层的输入和输出，思考上下文如何影响词元的表示。',
    '> #### [课堂讨论](https://example.com)',
    '###### 深入理解 `Attention`',
    ...slides
  ].join('\n\n'))

  await send(page, `帮我留存这份讲义 MEDIA:${docPath}`)
  const userBubble = page.locator('.message.user').last()
  await expect(userBubble).toContainText('lecture.md')
  await userBubble.hover()
  await userBubble.getByRole('button', { name: '置顶消息' }).click()
  await expect(page.getByTestId('pinned-bar')).toContainText('置顶 1/5')
  await page.getByRole('button', { name: '展开置顶消息' }).click()
  await expect(page.getByTestId('pinned-drawer')).toContainText('lecture.md')

  // Open Markdown file preview right from the chat file card
  await userBubble.getByRole('button', { name: '预览' }).click()
  const preview = page.getByTestId('file-preview')
  await expect(preview).toBeVisible()
  await expect(preview.getByTestId('preview-markdown')).toContainText('第一章 架构设计')
  await expect(preview.locator('.math-inline .katex').first()).toBeVisible({ timeout: 10000 })
  await expect(preview.locator('.math-block .katex-display')).toBeVisible({ timeout: 10000 })
  await expect(preview.getByTestId('preview-markdown')).toContainText('预算 $5 到 $10 保持纯文本')
  const link = preview.locator('a[href="https://example.com/herok-docs"]')
  await expect(link).toHaveAttribute('target', '_blank')
  const img = preview.locator('.doc-figure img').first()
  await expect(img).toHaveJSProperty('naturalWidth', 1440)
  const toggle = preview.getByRole('button', { name: '文档目录' })
  const toc = preview.getByRole('navigation', { name: '文档目录' })
  const body = preview.locator('.preview-body')
  await expect(toc).toBeHidden()
  await preview.getByRole('button', { name: '全屏预览' }).click()
  await expect(page.locator('.file-preview.expanded')).toBeVisible()
  await page.mouse.move(5, 5)
  for (const theme of ['dark', 'light']) {
    await page.evaluate((theme) => { document.documentElement.dataset.theme = theme }, theme)
    await page.screenshot({ path: test.info().outputPath(`reader-${theme}.png`), animations: 'disabled' })
    const alpha = await preview.evaluate((node) => {
      const ctx = document.createElement('canvas').getContext('2d')!
      ctx.fillStyle = getComputedStyle(node).backgroundColor
      ctx.fillRect(0, 0, 1, 1)
      return ctx.getImageData(0, 0, 1, 1).data[3] / 255
    })
    expect.soft(alpha).toBe(1)
    const gap = await page.evaluate(() => document.querySelector('.pinned-bar')!.getBoundingClientRect().top -
      document.querySelector('.bot-pill')!.getBoundingClientRect().bottom)
    expect.soft(gap).toBeGreaterThanOrEqual(6)
  }
  await expect(toc).toBeVisible()
  await expect(toc.locator('button')).toHaveCount(120)
  await expect(toc.locator('button').nth(1)).toHaveText('第二节 示意图')
  await expect(toc.locator('button').nth(2)).toHaveText('课堂讨论')
  await expect(toc.locator('button').nth(3)).toHaveText('深入理解 Attention')
  await expect(preview.locator('.doc-figure .image-caption')).toHaveCount(0)
  await img.click()
  const box = page.getByRole('dialog', { name: '结构图' })
  const download = page.waitForEvent('download')
  await box.getByRole('link', { name: '下载' }).click()
  expect((await download).suggestedFilename()).toBe('fig1.png')
  await page.keyboard.press('Escape')
  await expect(box).toBeHidden()
  await expect(preview).toBeVisible()
  const lower = toc.getByRole('button', { name: /第 108 页/ })
  await lower.click()
  await expect.poll(() => body.evaluate((node) => node.scrollTop)).toBeGreaterThan(0)
  const offset = () => body.evaluate((node) => node.querySelector('#doc-heading-110')!.getBoundingClientRect().top -
    node.getBoundingClientRect().top)
  await expect(body).not.toHaveClass(/seeking/)
  await expect.poll(async () => Math.abs((await offset()) - 24)).toBeLessThan(2)
  await expect(lower).toHaveAttribute('aria-current', 'location')
  await page.screenshot({ path: test.info().outputPath('reader-jump.png') })
  await body.evaluate((node) => { node.scrollTop = 0 })
  await expect(toc.locator('button').first()).toHaveAttribute('aria-current', 'location')
  await toggle.click()
  await expect(toc).toBeHidden()
  await toggle.click()
  await expect(toc).toBeVisible()
  await preview.getByRole('button', { name: '恢复分屏' }).click()
  await expect(toc).toBeHidden()
  await toggle.click()
  await expect(toc).toContainText('第二节 示意图')
  await toc.getByRole('button', { name: /第 108 页/ }).click()
  await expect(toc).toBeHidden()
  await expect(body).not.toHaveClass(/seeking/)
  await expect.poll(async () => Math.abs((await offset()) - 24)).toBeLessThan(2)
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(toc).toBeHidden()
  await toggle.click()
  await page.screenshot({ path: test.info().outputPath('reader-mobile.png') })
  await toc.getByRole('button', { name: '第一章 架构设计' }).click()
  await expect(toc).toBeHidden()
  await expect.poll(() => body.evaluate((node) => node.scrollTop)).toBeLessThan(60)
  await page.setViewportSize({ width: 1280, height: 800 })
  await preview.getByRole('button', { name: '关闭文件预览' }).click()
  await expect(preview).toHaveCount(0)

  // Browse workspace files from Inspector -> Library and open preview
  await tab(page, '资料库')
  const ws = page.getByTestId('workspace-files')
  await ws.getByRole('button', { name: /workspace/ }).click()
  await ws.getByRole('button', { name: /course/ }).click()
  await ws.getByRole('button', { name: /lecture\.md/ }).click()
  await expect(page.getByTestId('file-preview')).toContainText('第一章 架构设计')
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('file-preview')).toHaveCount(0)

  // Unpin removes the pinned bar
  await page.getByTestId('pinned-drawer').getByRole('button', { name: '取消置顶' }).click()
  await expect(page.getByTestId('pinned-bar')).toHaveCount(0)
})
