import { useEffect, useRef, useState } from 'react'
import { AtSign, FileText, LoaderCircle, Paperclip, Plus, X } from 'lucide-react'
import type { Upload } from '../../state/composer'

interface AddProps {
  attach: (files: FileList) => void
  delegate?: () => void
}
export function AddMenu({ attach, delegate }: AddProps) {
  const [open, toggle] = useState(false)
  const anchor = useRef<HTMLDivElement>(null)
  const picker = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (!open) return
    function outside(e: PointerEvent) {
      if (!anchor.current?.contains(e.target as Node)) toggle(false)
    }
    function escape(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        toggle(false)
        anchor.current?.querySelector('button')?.focus()
      }
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open])
  return (
    <div ref={anchor} className="add-anchor">
      <button aria-label="添加" aria-expanded={open} onClick={() => toggle(!open)}>
        <Plus size={20} />
      </button>
      <input
        type="file"
        multiple
        hidden
        ref={picker}
        onChange={(e) => {
          if (e.target.files) attach(e.target.files)
          e.target.value = ''
        }}
      />
      {open && (
        <div className="add-menu">
          <button
            onClick={() => {
              toggle(false)
              picker.current?.click()
            }}
          >
            <Paperclip size={17} />
            添加附件
          </button>
          {delegate && (
            <>
              <hr />
              <button
                onClick={() => {
                  toggle(false)
                  delegate()
                }}
              >
                <AtSign size={17} />
                委派给其他助理
              </button>
            </>
          )}
        </div>
      )}
    </div>
  )
}

function Thumbnail({ file }: { file: File }) {
  const [url, set] = useState('')
  useEffect(() => {
    const preview = URL.createObjectURL(file)
    set(preview)
    return () => URL.revokeObjectURL(preview)
  }, [file])
  return url ? <img src={url} alt={file.name} /> : null
}
function size(bytes: number) {
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1048576) return (bytes / 1024).toFixed(1) + ' KB'
  return (bytes / 1048576).toFixed(1) + ' MB'
}
export function Attachments({ items, remove }: { items: Upload[]; remove: (upload: Upload) => void }) {
  return (
    <div className="uploads">
      {items.map((item) => (
        <div key={item.id} data-testid="attachment-chip" className="upload" title={item.error || item.file.name}>
          {item.image ? <Thumbnail file={item.file} /> : <FileText size={20} />}
          <div>
            <span>{item.file.name}</span>
            {item.error ? <small role="alert">{item.error}</small> : <small>{size(item.file.size)}</small>}
          </div>
          {!item.result && !item.error && <LoaderCircle className="uploading" aria-label="上传中" size={15} />}
          <button className="plain dismiss" aria-label={'移除 ' + item.file.name} onClick={() => remove(item)}>
            <X size={15} />
          </button>
        </div>
      ))}
    </div>
  )
}
