import { Marked, type Token, type TokenizerExtension } from 'marked'

const mathBlockExt: TokenizerExtension = {
  name: 'mathBlock',
  level: 'block',
  start(src: string) {
    const idx = src.search(/\$\$|\\\[/)
    return idx >= 0 ? idx : undefined
  },
  tokenizer(src: string) {
    const dollar = src.match(/^\$\$(?:[ \t]*\n)?([\s\S]+?)\n?\$\$(?=[ \t]*(?:\n|$))/)
    if (dollar) {
      return { type: 'mathBlock', raw: dollar[0], text: dollar[1].trim() }
    }
    const bracket = src.match(/^\\\[(?:[ \t]*\n)?([\s\S]+?)\n?\\\](?=[ \t]*(?:\n|$))/)
    if (bracket) {
      return { type: 'mathBlock', raw: bracket[0], text: bracket[1].trim() }
    }
    return undefined
  }
}

const mathInlineExt: TokenizerExtension = {
  name: 'mathInline',
  level: 'inline',
  start(src: string) {
    const idx = src.search(/\$|\\\(/)
    return idx >= 0 ? idx : undefined
  },
  tokenizer(src: string) {
    const paren = src.match(/^\\\((.+?)\\\)/)
    if (paren && paren[1].trim()) {
      return { type: 'mathInline', raw: paren[0], text: paren[1].trim() }
    }
    // Avoid currency like "$5" or "$5 to $10", while matching $\omega_i$, $m$, $m - n$, etc.
    const dollar = src.match(/^\$(?!\$|\s)((?:\\.|[^$\\\n])+?)(?<!\s|\$)\$(?!\d)/)
    if (dollar) {
      const inner = dollar[1].trim()
      if (inner) return { type: 'mathInline', raw: dollar[0], text: inner }
    }
    return undefined
  }
}

const parser = new Marked({ gfm: true, breaks: true })
parser.use({ extensions: [mathBlockExt, mathInlineExt] })

export function lexMarkdown(text: string): Token[] {
  return parser.lexer(text)
}
