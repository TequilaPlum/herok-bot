import type { Attachment, Reply } from '../hermes-client/schemas'

export interface Annotation {
  id: string
  excerpt: string
  comment: string
}
export interface Upload {
  id: string
  file: File
  image: boolean
  result?: Attachment
  error?: string
}
export interface Composer {
  draft: string
  quote?: Reply
  annotations: Annotation[]
  uploads: Upload[]
}
export function canSend({ draft, annotations, uploads }: Composer) {
  return Boolean(draft.trim() || annotations.length || uploads.length) && uploads.every((u) => u.result)
}
export const annotationHeading = '针对以下内容的批注：'
export function prompt({ draft, annotations, uploads }: Composer) {
  const refs: string[] = []
  const images: { path: string; mime: string }[] = []
  for (const { result } of uploads) {
    if (!result) throw Error('附件未上传完成')
    if ('ref_text' in result) refs.push(result.ref_text)
    else images.push({ path: result.path, mime: result.mime })
  }
  const block = annotations.length
    ? [annotationHeading, ...annotations.map((a, i) => `${i + 1}. 「${a.excerpt}」\n   批注：${a.comment}`)].join(
        '\n'
      )
    : ''
  const text = [refs.join('\n'), block, draft].filter((x) => x.trim()).join('\n\n')
  return { text, images }
}
