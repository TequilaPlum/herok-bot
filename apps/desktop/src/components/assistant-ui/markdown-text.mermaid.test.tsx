import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'

import { MarkdownTextContent } from './markdown-text'

afterEach(cleanup)

const graph = 'graph LR\n  1((1)) --- 2((2))\n  2 --- 3((3))\n  3 --- 4((4))\n  4 --- 1\n  1 --- 3'
const partial = '欧拉示性数\n\n```mermaid\n' + graph
const closed = partial + '\n```\n\n4 个点，5 条边。'

it('paints a closed diagram before the rest of the answer finishes, without showing source', async () => {
  const view = render(<MarkdownTextContent isRunning text={partial} />)

  await screen.findByRole('status')
  expect(screen.queryByText(/graph LR/)).toBeNull()
  expect(screen.queryByRole('img')).toBeNull()
  view.rerender(<MarkdownTextContent isRunning text={closed} />)
  const image = await screen.findByAltText('Mermaid diagram', {}, { timeout: 4000 })
  expect(image.getAttribute('src')).toMatch(/^data:image\/svg\+xml/)
  expect(screen.queryByText(/graph LR/)).toBeNull()

  view.rerender(<MarkdownTextContent isRunning text={closed + '\n\n' + partial + ' ---'} />)
  await screen.findByRole('status')
  expect(screen.getAllByAltText('Mermaid diagram')).toHaveLength(1)
})

it('draws the original diagram from history and leaves ordinary code alone', async () => {
  render(<MarkdownTextContent isRunning={false} text={closed + '\n\n```text\nnot a diagram\n```'} />)
  await screen.findByAltText('Mermaid diagram', {}, { timeout: 4000 })
  expect(screen.queryByText(/graph LR/)).toBeNull()
  expect(screen.getByText(/not a diagram/)).toBeTruthy()
})
