import { useI18n } from '@/i18n'
import { redesignCopy } from '@/i18n/redesign-copy'
import type { BundledLocale } from '@/i18n/types'

export interface PreviewAttachmentCopy {
  downloadFailed: string
  previewFailed: string
  retry: string
  tapToPreviewOrDownload: string
  viewInRightPanel: (paneName: string) => string
}

const en: PreviewAttachmentCopy = {
  downloadFailed: 'Download failed. Try again.',
  previewFailed: 'Unable to open preview. Try again or download it.',
  retry: 'Retry',
  tapToPreviewOrDownload: 'Tap to preview or download',
  viewInRightPanel: pane => `View in ${pane}`
}

const fr: PreviewAttachmentCopy = {
  downloadFailed: 'Échec du téléchargement. Réessayez.',
  previewFailed: 'Impossible d’ouvrir l’aperçu. Réessayez ou téléchargez le fichier.',
  retry: 'Réessayer',
  tapToPreviewOrDownload: 'Touchez pour prévisualiser ou télécharger',
  viewInRightPanel: pane => `Voir dans ${pane}`
}

const de: PreviewAttachmentCopy = {
  downloadFailed: 'Download fehlgeschlagen. Bitte erneut versuchen.',
  previewFailed: 'Vorschau konnte nicht geöffnet werden. Erneut versuchen oder herunterladen.',
  retry: 'Erneut versuchen',
  tapToPreviewOrDownload: 'Tippen für Vorschau oder Download',
  viewInRightPanel: pane => `In „${pane}“ ansehen`
}

const es: PreviewAttachmentCopy = {
  downloadFailed: 'No se pudo descargar. Inténtalo de nuevo.',
  previewFailed: 'No se pudo abrir la vista previa. Inténtalo de nuevo o descárgalo.',
  retry: 'Reintentar',
  tapToPreviewOrDownload: 'Toca para ver o descargar',
  viewInRightPanel: pane => `Ver en ${pane}`
}

const ja: PreviewAttachmentCopy = {
  downloadFailed: 'ダウンロードに失敗しました。再試行してください。',
  previewFailed: 'プレビューを開けませんでした。再試行するかダウンロードしてください。',
  retry: '再試行',
  tapToPreviewOrDownload: 'タップしてプレビューまたはダウンロード',
  viewInRightPanel: pane => `右側の「${pane}」で表示`
}

const zh: PreviewAttachmentCopy = {
  downloadFailed: '下载失败，请稍后重试。',
  previewFailed: '暂时无法打开预览，可重试或直接下载查看。',
  retry: '重试',
  tapToPreviewOrDownload: '点按预览或下载',
  viewInRightPanel: pane => `在右侧栏「${pane}」查看`
}

const zhHant: PreviewAttachmentCopy = {
  downloadFailed: '下載失敗，請稍後重試。',
  previewFailed: '暫時無法開啟預覽，可重試或直接下載檢視。',
  retry: '重試',
  tapToPreviewOrDownload: '點按預覽或下載',
  viewInRightPanel: pane => `在右側欄「${pane}」檢視`
}

const ru: PreviewAttachmentCopy = {
  downloadFailed: 'Не удалось скачать файл. Попробуйте снова.',
  previewFailed: 'Не удалось открыть предпросмотр. Попробуйте снова или скачайте файл.',
  retry: 'Повторить',
  tapToPreviewOrDownload: 'Нажмите для просмотра или скачивания',
  viewInRightPanel: pane => `Открыть в «${pane}»`
}

const ar: PreviewAttachmentCopy = {
  downloadFailed: 'فشل التنزيل. حاول مرة أخرى.',
  previewFailed: 'تعذر فتح المعاينة. حاول مرة أخرى أو نزّل الملف.',
  retry: 'إعادة المحاولة',
  tapToPreviewOrDownload: 'اضغط للمعاينة أو التنزيل',
  viewInRightPanel: pane => `عرض في ${pane}`
}

const COPY: Record<BundledLocale, PreviewAttachmentCopy> = { en, fr, de, es, ja, zh, 'zh-hant': zhHant, ru, ar }

export const previewAttachmentCopy = redesignCopy('previewAttachment', COPY)

export function usePreviewAttachmentCopy(): PreviewAttachmentCopy {
  return previewAttachmentCopy(useI18n().locale)
}
