import { useI18n } from '@/i18n'
import { redesignCopy } from '@/i18n/redesign-copy'

const copy = redesignCopy('diagramStatus', {
  ar: { drawing: 'جارٍ رسم المخطط…', failed: 'تعذر رسم المخطط. عرض المصدر' },
  de: { drawing: 'Diagramm wird erstellt…', failed: 'Diagramm nicht verfügbar. Quelltext anzeigen' },
  en: { drawing: 'Drawing diagram…', failed: 'Could not draw diagram. View source' },
  es: { drawing: 'Dibujando diagrama…', failed: 'No se pudo dibujar el diagrama. Ver código' },
  fr: { drawing: 'Création du diagramme…', failed: 'Diagramme indisponible. Voir le code' },
  ja: { drawing: '図を描画中…', failed: '描画できませんでした。ソースを表示' },
  ru: { drawing: 'Построение диаграммы…', failed: 'Не удалось построить диаграмму. Показать код' },
  zh: { drawing: '正在绘图…', failed: '这张图没画出来，查看源码' },
  'zh-hant': { drawing: '正在繪圖…', failed: '無法繪製這張圖，查看原始碼' }
})

export function DiagramStatus({ failedCode }: { failedCode?: string }) {
  const labels = copy(useI18n().locale)

  if (failedCode !== undefined) {
    return (
      <details className="p-3 text-sm">
        <summary className="cursor-pointer text-muted-foreground">{labels.failed}</summary>
        <pre className="overflow-auto font-mono text-xs whitespace-pre-wrap text-foreground/90">{failedCode}</pre>
      </details>
    )
  }

  return (
    <div className="grid min-h-24 place-items-center text-sm text-muted-foreground" role="status">
      {labels.drawing}
    </div>
  )
}
