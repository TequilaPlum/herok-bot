import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { posix } from 'node:path'
import { gzipSync } from 'node:zlib'
import ts from 'typescript'

function check(path) {
  const file = ts.createSourceFile(path, readFileSync(path, 'utf8'), ts.ScriptTarget.Latest, true)
  const restricted = /^src\/(features|components|state)\//.test(path)
  function fail(node, reason) {
    const { line } = file.getLineAndCharacterOfPosition(node.getStart())
    console.error(`${path}:${line + 1}: ${reason}`)
    process.exitCode = 1
  }
  function visit(node) {
    if (ts.isStringLiteralLike(node) || ts.isTemplateHead(node)) {
      const spec = node.text.replaceAll('\\', '/')
      if (
        /(^|\/)(?:apps|\.\.)\/desktop(?:\/|$)/.test(spec) ||
        /^\.\.\/desktop(?:\/|$)/.test(posix.join(posix.dirname(path), spec))
      ) {
        fail(node, 'Desktop dependency')
      }
    }
    if (restricted && (ts.isCallExpression(node) || ts.isNewExpression(node))) {
      let callee = node.expression
      while (ts.isParenthesizedExpression(callee)) callee = callee.expression
      const name = ts.isPropertyAccessExpression(callee)
        ? callee.name.text
        : ts.isElementAccessExpression(callee)
          ? callee.argumentExpression.text
          : callee.text
      if (['fetch', 'WebSocket', 'EventSource'].includes(name)) fail(node, 'Use hermes-client')
    }
    ts.forEachChild(node, visit)
  }
  visit(file)
}
function walk(dir) {
  for (const item of readdirSync(dir, { withFileTypes: true })) {
    if (['dist', 'node_modules', '.git', 'test-results', 'playwright-report'].includes(item.name)) continue
    const path = posix.join(dir, item.name)
    if (item.isDirectory()) walk(path)
    else if (/\.[cm]?[jt]sx?$/.test(path)) check(path)
    else if (/\.(?:s?css|less|html)$/.test(path)) {
      const source = readFileSync(path, 'utf8')
      if (/(?:@import|from\s|import\s|src\s*=|href\s*=)[^;\n]*?(?:apps|\.\.)\/desktop(?:\/|["'])/.test(source)) {
        console.error(path + ': Desktop dependency')
        process.exitCode = 1
      }
    }
  }
}
walk('.')
if (existsSync('dist')) {
  const html = readFileSync('dist/index.html', 'utf8')
  const entries = new Set()
  for (const [tag] of html.matchAll(/<(?:script|link)\b[^>]*>/gi)) {
    if (!/^<script/i.test(tag) && !/rel=["']modulepreload["']/i.test(tag)) continue
    const path = tag.match(/(?:src|href)=["']([^"']+)["']/i)?.[1]
    if (!path) continue
    const url = new URL(path, 'https://local/')
    if (url.origin !== 'https://local') throw Error('Unbudgeted external script')
    entries.add('dist' + url.pathname)
  }
  if (!entries.size) throw Error('Missing JS entry')
  const size = [...entries].reduce((n, path) => n + gzipSync(readFileSync(path)).length, 0)
  console.log(`Entry JS gzip: ${size} bytes (${(size / 1024).toFixed(2)} KiB), limit < 350 KiB`)
  if (size >= 350 * 1024) throw Error('Entry bundle exceeds budget')
}
