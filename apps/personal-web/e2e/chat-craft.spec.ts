import { active, bot, button, expect, test } from './harness'

test('18 · 主动报告仅显示左侧回复，十二位助理跨视图保持各自头像', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 920 })
  const chat = active(page)
  const last = '今日行情简报已整理，详情见上方报告。'
  await expect(chat.locator('.assistant').last()).toHaveText(last)
  const response = await page.request.get(
    new URL('/api/plugins/hermes-personal/chat/history?profile=default', page.url()).href
  )
  const data = await response.json()
  expect(data.preview).toBe(last)
  expect(data.messages.map((m: { role: string }) => m.role)).toEqual(['assistant', 'assistant', 'assistant'])
  await expect(chat.locator('.message')).toHaveCount(3)
  await expect(chat.locator('.user')).toHaveCount(0)
  await expect(page.locator('[data-bot=default] small')).toHaveText(last)
  expect(
    await chat
      .locator('.assistant-shell')
      .evaluateAll((nodes) =>
        nodes.every((n) => n.getBoundingClientRect().left < n.parentElement!.getBoundingClientRect().left + 40)
      )
  ).toBe(true)
  const report = chat.locator('.assistant img')
  await expect(report).toHaveJSProperty('naturalWidth', 800)
  expect((await report.boundingBox())!.width).toBeLessThanOrEqual(420)
  expect((await chat.locator('.assistant').nth(1).boundingBox())!.width).toBeLessThanOrEqual(456)
  const avatars = page.locator('.bot-row .avatar > path:first-child')
  await expect(avatars).toHaveCount(12)
  for (const attribute of ['fill', 'd']) {
    expect(
      new Set(await avatars.evaluateAll((paths, key) => paths.map((p) => p.getAttribute(key)), attribute)).size
    ).toBe(12)
  }
  const crown = page.locator('[data-bot=default] .avatar')
  await expect(crown.locator('path').first()).toHaveAttribute('fill', '#ff3b5c')
  await page.mouse.move(2, 2)
  await page.screenshot({ path: test.info().outputPath('desktop.png') })
  await page.locator('.roster').screenshot({ path: test.info().outputPath('sidebar.png') })
  await button(page, '设置').click()
  await page.getByRole('combobox', { name: '主题', exact: true }).selectOption('light')
  await button(page, '关闭设置').click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.screenshot({ path: test.info().outputPath('desktop-light.png') })
  await page.locator('.roster').screenshot({ path: test.info().outputPath('sidebar-light.png') })
  await page.setViewportSize({ width: 390, height: 844 })
  await bot(page, 'default')
  await expect(report).toBeVisible()
  expect(await chat.locator('.thread').evaluate((node) => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1)
  await report.click()
  const dialog = page.getByRole('dialog', { name: 'report.png' })
  await expect(dialog.getByRole('img')).toHaveJSProperty('naturalWidth', 800)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  // Force the gateway transcript to be the only source for the restored conversation.
  await page.route('**/chat/history?*', (route) => route.abort())
  await page.setViewportSize({ width: 1280, height: 920 })
  await page.reload()
  await expect(chat.locator('.assistant').last()).toHaveText(last)
  await expect(chat.locator('.message')).toHaveCount(3)
  await expect(chat.locator('.user')).toHaveCount(0)
  const target = page.locator('[data-bot=nova] .avatar')
  const mascot = await target.innerHTML()
  await button(page, '搜索').click()
  await page.getByLabel('搜索助理').fill('nova')
  expect(await target.innerHTML()).toBe(mascot)
  await bot(page, 'nova')
  await expect(chat.locator('.empty .avatar')).toBeVisible()
  await button(page, '详情').click()
  for (const selector of ['.empty', '.bot-pill', '.hero'])
    expect(await page.locator(selector + ' .avatar').innerHTML()).toBe(mascot)
})
