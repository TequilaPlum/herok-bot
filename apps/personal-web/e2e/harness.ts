import { test as base, expect, type Page } from '@playwright/test'
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { once } from 'node:events'
import { setTimeout as delay } from 'node:timers/promises'

export { expect }
export function button(page: Page, name: string) {
  return page.getByRole('button', { name, exact: true })
}
export async function tab(page: Page, name: '动态' | '记忆' | '资料库') {
  if (!(await button(page, '关闭助理详情').isVisible())) await button(page, '详情').click()
  await button(page, name).click()
}
export function bot(page: Page, slug: string) {
  return page.locator(`[data-bot="${slug}"]`).click()
}
export const active = (page: Page) => page.getByTestId('active-chat-view')
export async function send(page: Page, text: string) {
  await page.getByLabel('消息', { exact: true }).fill(text)
  await button(page, '发送').click()
}
export const test = base.extend<{ rig: string }>({
  rig: [
    async ({ page }, use, info) => {
      const scratch = mkdtempSync(join(tmpdir(), 'personal-e2e-'))
      if (info.title.startsWith('18 ')) {
        const chart = await page.evaluate(() => {
          const canvas = document.createElement('canvas')
          canvas.width = 800
          canvas.height = 340
          const ctx = canvas.getContext('2d')!
          ctx.fillStyle = '#f6f8fb'
          ctx.fillRect(0, 0, 800, 340)
          ctx.fillStyle = '#17243a'
          ctx.font = 'bold 28px sans-serif'
          ctx.fillText('近七日采集量', 40, 52)
          ctx.font = '22px sans-serif'
          ctx.textAlign = 'center'
          ;[112, 163, 132, 156, 184, 150, 192].forEach((h, i) => {
            ctx.fillStyle = i === 6 ? '#087b71' : '#81c8bc'
            ctx.fillRect(52 + i * 105, 276 - h, 65, h)
            ctx.fillStyle = '#53657b'
            ctx.fillText('周' + '一二三四五六日'[i], 84 + i * 105, 310)
          })
          return canvas.toDataURL().split(',')[1]
        })
        writeFileSync(join(scratch, 'report.png'), Buffer.from(chart, 'base64'))
      }
      const password = randomBytes(24).toString('hex')
      const child = spawn('scripts/run-in-hermes-env', ['python', 'apps/personal-web/e2e/server.py', scratch], {
        cwd: resolve('../..'),
        env: {
          ...process.env,
          UV_DEFAULT_INDEX: 'https://pypi.org/simple',
          PERSONAL_TEST_PASSWORD: password,
          PERSONAL_SOURCE_FIXTURE: info.title.startsWith('7 ') ? '1' : '',
          PERSONAL_MASCOTS: info.title.startsWith('18 ') ? '1' : '',
          PERSONAL_STORED_CHAT: info.title.startsWith('16 ') ? '1' : '',
          PERSONAL_LONG_CHAT: info.title.startsWith('6 ') ? '1' : ''
        },
        detached: true,
        stdio: ['ignore', 'pipe', 'pipe']
      })
      let errors = ''
      child.stderr.on('data', (chunk) => {
        errors = (errors + chunk).slice(-4000)
      })
      const exited = once(child, 'exit')
      const pageErrors: string[] = []
      page.on('pageerror', (err) => pageErrors.push(err.message))
      page.on('response', (response) => {
        const url = new URL(response.url())
        if (url.pathname.startsWith('/api/plugins/hermes-personal/') && !url.searchParams.has('profile')) {
          pageErrors.push('未指定档案 ' + url.pathname)
        }
      })
      try {
        const origin = await new Promise<string>((resolve, reject) => {
          const lines = createInterface({ input: child.stdout })
          const timer = setTimeout(() => reject(Error('Gateway startup timeout ' + errors)), 40000)
          lines.on('line', (line) => {
            if (line.startsWith('PERSONAL_ORIGIN=')) {
              clearTimeout(timer)
              resolve(line.slice('PERSONAL_ORIGIN='.length))
            }
          })
          child.once('error', reject)
          void exited.then(() => {
            clearTimeout(timer)
            reject(Error('Gateway exited ' + errors))
          })
        })
        await expect
          .poll(async () =>
            page.request.get(origin, { timeout: 1500 }).then(
              (r) => r.status(),
              () => 0
            )
          )
          .toBe(200)
        await page.goto(origin)
        await page.getByLabel('账号').fill('owner')
        await page.getByLabel('密码').fill(password)
        await button(page, '登录').click()
        await expect(active(page)).toHaveAttribute('data-connected', 'true')
        await use(scratch)
        expect(pageErrors).toEqual([])
      } finally {
        if (info.status !== info.expectedStatus || !info.status) {
          console.error(
            errors,
            await page
              .locator('body')
              .innerText({ timeout: 1500 })
              .catch(() => '')
          )
        }
        if (child.pid) {
          child.kill('SIGTERM')
          await Promise.race([exited, delay(5000)])
          try {
            process.kill(-child.pid, 'SIGKILL')
          } catch (e) {
            if ((e as NodeJS.ErrnoException).code !== 'ESRCH') console.error(e)
          }
        }
        rmSync(scratch, { recursive: true, force: true })
      }
    },
    { auto: true }
  ]
})
