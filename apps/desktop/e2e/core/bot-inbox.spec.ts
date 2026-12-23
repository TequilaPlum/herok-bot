import { fileURLToPath } from 'node:url'

import { type Browser, chromium, expect, test } from '@playwright/test'
import { createServer, type ViteDevServer } from 'vite'

const desktopRoot = fileURLToPath(new URL('../..', import.meta.url))

let server: ViteDevServer
let browser: Browser
let url: string

test.beforeAll(async () => {
  server = await createServer({
    cacheDir: `${desktopRoot}/node_modules/.cache/bot-inbox`,
    configFile: `${desktopRoot}/vite.config.ts`,
    root: desktopRoot,
    server: { host: '127.0.0.1', port: 0, strictPort: false },
    plugins: [
      {
        name: 'bot-inbox-fixture',
        configureServer(vite) {
          vite.middlewares.use('/bot-inbox-test', async (_request, response, next) => {
            try {
              response.setHeader('Content-Type', 'text/html')
              response.end(
                await vite.transformIndexHtml(
                  '/bot-inbox-test',
                  `<!doctype html>
<html lang="en" data-hermes-desktop-host="browser" style="height:100%">
<head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="margin:0;height:100%;overflow:hidden"><div id="root" style="height:100%"></div>
<script type="module" src="/src/test/bot-inbox.fixture.tsx"></script></body></html>`
                )
              )
            } catch (error) {
              next(error)
            }
          })
        }
      }
    ]
  })
  await server.listen()
  url = `${server.resolvedUrls!.local[0]}bot-inbox-test`
  browser = await chromium.launch({ executablePath: process.env.HERMES_E2E_CHROMIUM || undefined })
})

test.afterAll(async () => {
  await browser?.close()
  await server?.close()
})

test('mobile: list, chat, details, system Back, same draft', async () => {
  const page = await browser.newPage({ hasTouch: true, isMobile: true, viewport: { width: 375, height: 810 } })
  page.on('pageerror', e => console.error(e.message))
  try {
    await page.goto(url)
    const list = page.locator('[data-narrow-overlay="sessions"]')
    await expect(list).toBeVisible({ timeout: 60000 })
    expect((await list.boundingBox())?.width).toBeCloseTo(375, 1)
    expect((await list.locator('.bot-inbox').boundingBox())?.width).toBeGreaterThan(360)
    await expect(list.locator('.bot-contact')).toHaveCount(3, { timeout: 5000 })
    await list.getByRole('button', { name: 'Return to chat' }).tap({ timeout: 5000 })
    await expect(list).toBeHidden({ timeout: 3000 })
    const draft = page.getByRole('textbox', { name: 'Draft' })
    await draft.fill('unfinished')
    await page.getByRole('button', { name: 'Chat details' }).tap({ timeout: 5000 })
    const details = page.locator('[data-narrow-overlay-side="right"]')
    await expect(details.getByText('Study files')).toBeVisible({ timeout: 4000 })
    await expect(details.getByRole('button', { name: 'Back to chat', exact: true })).toBeVisible({ timeout: 3000 })
    expect((await details.boundingBox())?.width).toBeCloseTo(375, 1)
    await page.goBack()
    await expect(details).toBeHidden({ timeout: 3000 })
    await expect(draft).toHaveValue('unfinished')
    await page.getByRole('button', { name: 'Back to chats' }).tap({ timeout: 5000 })
    await expect(list).toBeVisible({ timeout: 3000 })
    await list.getByRole('button', { name: 'Return to chat' }).tap()
    await expect(draft).toHaveValue('unfinished')
  } finally {
    await page.close()
  }
})

test('500 contacts: bounded DOM, scroll restored and a distant result searchable', async () => {
  const page = await browser.newPage({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } })
  try {
    await page.goto(url + '?large')
    const list = page.locator('.bot-inbox-list')
    await expect(list.locator('.bot-contact').first()).toBeVisible({ timeout: 15000 })
    expect(await list.locator('.bot-contact').count()).toBeLessThan(65)
    await list.evaluate(el => {
      el.scrollTop = 6000
    })
    await expect.poll(() => list.evaluate(el => el.scrollTop)).toBeGreaterThan(5000)
    await page.getByRole('button', { name: 'Return to chat' }).tap()
    await page.getByRole('button', { name: 'Back to chats' }).tap()
    await expect.poll(() => list.evaluate(el => el.scrollTop), { timeout: 4000 }).toBeGreaterThan(5000)
    await page.getByRole('textbox', { name: 'Search bots or groups' }).fill('Contact 499')
    await expect(list.locator('.bot-contact')).toHaveCount(1, { timeout: 4000 })
    await expect(list.getByText('Contact 499')).toBeVisible()
  } finally {
    await page.close()
  }
})

test('wide: a single list, no duplicate chat tabs, desktop details docked', async () => {
  const page = await browser.newPage({ viewport: { width: 1360, height: 850 } })
  try {
    await page.goto(url)
    await expect(page.locator('.bot-contact')).toHaveCount(3, { timeout: 20000 })
    await expect(page.getByRole('heading', { name: 'Study' })).toBeVisible({ timeout: 3000 })
    await expect(page.getByRole('tab', { name: 'Fitness' })).toHaveCount(0)
    await expect(page.getByText('Study files')).toBeVisible({ timeout: 3000 })
    await page.getByRole('button', { name: 'More actions', exact: true }).click({ timeout: 5000 })
    await page.getByText('Other chats and history').click({ timeout: 5000 })
    await page.getByRole('button', { name: '‹ Back to chats' }).click({ timeout: 5000 })
    await expect(page.locator('.bot-contact')).toHaveCount(3, { timeout: 3000 })
  } finally {
    await page.close()
  }
})
