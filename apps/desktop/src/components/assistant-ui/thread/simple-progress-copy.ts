import { useI18n } from '@/i18n'
import { redesignCopy } from '@/i18n/redesign-copy'
import type { BundledLocale } from '@/i18n/types'

export type SimpleToolStage =
  | 'checkingFiles'
  | 'coordinating'
  | 'preparingFiles'
  | 'searchingInfo'
  | 'viewingImage'
  | 'working'

export interface SimpleProgressCopy {
  adjustNow: string
  checkingFiles: string
  continuing: string
  coordinating: string
  organizing: string
  preparing: string
  preparingFiles: string
  searchingInfo: string
  stillWorking: string
  viewingImage: string
  working: string
}

const en: SimpleProgressCopy = {
  adjustNow: 'Adjust response',
  checkingFiles: 'Looking through files',
  continuing: 'Continuing…',
  coordinating: 'Working on subtasks',
  organizing: 'Organizing the answer',
  preparing: 'Preparing reply',
  preparingFiles: 'Preparing files',
  searchingInfo: 'Looking up information',
  stillWorking: 'Still working, one moment',
  viewingImage: 'Looking at image',
  working: 'Working on it'
}

const fr: SimpleProgressCopy = {
  adjustNow: 'Ajuster la réponse',
  checkingFiles: 'Consultation des documents',
  continuing: 'Suite en cours…',
  coordinating: 'Traitement des étapes',
  organizing: 'Mise en forme de la réponse',
  preparing: 'Préparation de la réponse',
  preparingFiles: 'Préparation des fichiers',
  searchingInfo: 'Recherche d’informations',
  stillWorking: 'Toujours en cours, un instant',
  viewingImage: 'Analyse de l’image',
  working: 'En cours'
}

const de: SimpleProgressCopy = {
  adjustNow: 'Antwort anpassen',
  checkingFiles: 'Unterlagen werden durchgesehen',
  continuing: 'Wird fortgesetzt…',
  coordinating: 'Teilaufgaben werden bearbeitet',
  organizing: 'Antwort wird zusammengestellt',
  preparing: 'Antwort wird vorbereitet',
  preparingFiles: 'Dateien werden vorbereitet',
  searchingInfo: 'Informationen werden gesucht',
  stillWorking: 'Dauert einen Moment länger',
  viewingImage: 'Bild wird angesehen',
  working: 'In Arbeit'
}

const es: SimpleProgressCopy = {
  adjustNow: 'Ajustar respuesta',
  checkingFiles: 'Revisando archivos',
  continuing: 'Continuando…',
  coordinating: 'Trabajando en subtareas',
  organizing: 'Organizando la respuesta',
  preparing: 'Preparando respuesta',
  preparingFiles: 'Preparando archivos',
  searchingInfo: 'Buscando información',
  stillWorking: 'Sigo en ello, un momento',
  viewingImage: 'Revisando imagen',
  working: 'En ello'
}

const ja: SimpleProgressCopy = {
  adjustNow: '途中で指示を調整',
  checkingFiles: '資料を確認しています',
  continuing: '続けています…',
  coordinating: '関連作業を進めています',
  organizing: '回答をまとめています',
  preparing: '回答を準備しています',
  preparingFiles: 'ファイルを作成しています',
  searchingInfo: '情報を調べています',
  stillWorking: '処理中です。もう少しお待ちください',
  viewingImage: '画像を確認しています',
  working: '処理しています'
}

const zh: SimpleProgressCopy = {
  adjustNow: '插话调整',
  checkingFiles: '正在查阅资料',
  continuing: '正在继续…',
  coordinating: '正在协作处理',
  organizing: '正在整理结果',
  preparing: '正在整理回复',
  preparingFiles: '正在整理文件',
  searchingInfo: '正在查找信息',
  stillWorking: '还在处理，请稍候',
  viewingImage: '正在查看图片',
  working: '正在处理中'
}

const zhHant: SimpleProgressCopy = {
  adjustNow: '插話調整',
  checkingFiles: '正在查閱資料',
  continuing: '正在繼續…',
  coordinating: '正在協作處理',
  organizing: '正在整理結果',
  preparing: '正在整理回覆',
  preparingFiles: '正在整理檔案',
  searchingInfo: '正在查找資訊',
  stillWorking: '仍在處理，請稍候',
  viewingImage: '正在查看圖片',
  working: '正在處理中'
}

const ru: SimpleProgressCopy = {
  adjustNow: 'Уточнить по ходу',
  checkingFiles: 'Просматриваю материалы',
  continuing: 'Продолжаю…',
  coordinating: 'Выполняю подзадачи',
  organizing: 'Подготавливаю ответ',
  preparing: 'Готовлю ответ',
  preparingFiles: 'Готовлю файлы',
  searchingInfo: 'Ищу информацию',
  stillWorking: 'Ещё работаю, минутку',
  viewingImage: 'Изучаю изображение',
  working: 'Работаю над этим'
}

const ar: SimpleProgressCopy = {
  adjustNow: 'تعديل الرد الآن',
  checkingFiles: 'مراجعة الملفات',
  continuing: 'جاري المتابعة…',
  coordinating: 'العمل على المهام الفرعية',
  organizing: 'تنظيم الإجابة',
  preparing: 'تجهيز الرد',
  preparingFiles: 'تجهيز الملفات',
  searchingInfo: 'البحث عن المعلومات',
  stillWorking: 'لا يزال قيد المعالجة، لحظة من فضلك',
  viewingImage: 'معاينة الصورة',
  working: 'قيد المعالجة'
}

const COPY: Record<BundledLocale, SimpleProgressCopy> = { en, fr, de, es, ja, zh, 'zh-hant': zhHant, ru, ar }

export const simpleProgressCopy = redesignCopy('simpleProgress', COPY)

export function useSimpleProgressCopy(): SimpleProgressCopy {
  return simpleProgressCopy(useI18n().locale)
}
