import { defineConfig, chromium } from '@playwright/test'
import { existsSync, globSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'

const candidates = [process.env.CHROMIUM_PATH, chromium.executablePath()]
for (const root of ['.hermes/tools', 'Library/Caches/ms-playwright', '.cache/ms-playwright']) {
  candidates.push(
    ...globSync('chromium-*/**/{Google Chrome for Testing,Chromium,chrome,chrome.exe}', { cwd: join(homedir(), root) })
      .sort()
      .reverse()
      .map(path => join(homedir(), root, path))
  )
}
const executablePath = candidates.find(p => p && existsSync(p))
if (!executablePath) throw Error('未找到本地 Chromium，请设置 CHROMIUM_PATH')
export default defineConfig({
  testDir: 'e2e',
  workers: 1,
  retries: 0,
  timeout: 75000,
  expect: { timeout: 15000 },
  reporter: [['list'], ['json', { outputFile: 'test-results/results.json' }]],
  use: {
    launchOptions: { executablePath, args: ['--no-proxy-server'] },
    locale: 'zh-CN',
    viewport: { width: 1280, height: 800 }
  }
})
