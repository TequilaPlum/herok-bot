import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import { Search, X } from 'lucide-react'
import { chatFor } from '../state/chatSnapshots'
import { changes } from '../hermes-client/ws'

export function useGateway(slug: string) {
  const chat = chatFor(slug)
  return useSyncExternalStore(chat.subscribe, chat.connection)
}
export function SearchBox({
  value,
  change,
  placeholder = '搜索'
}: {
  value: string
  change: (v: string) => void
  placeholder?: string
}) {
  return (
    <label className="search">
      <Search size={16} />
      <input
        type="search"
        aria-label={placeholder}
        placeholder={placeholder}
        value={value}
        onChange={(e) => change(e.target.value)}
      />
    </label>
  )
}
interface SwitchProps {
  label: string
  checked: boolean
  disabled?: boolean
  change: (checked: boolean) => void
}
export function Switch({ label, checked, disabled, change }: SwitchProps) {
  return (
    <button
      className="switch"
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => change(!checked)}
    >
      <span />
    </button>
  )
}
interface ModalProps {
  title: string
  variant: string
  close: () => void
  children: ReactNode
  extra?: ReactNode
}
export function Modal({ title, variant, close, children, extra }: ModalProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const node = dialog.current!
    node.showModal()
    return () => node.close()
  }, [])
  return (
    <dialog
      ref={dialog}
      className={'modal ' + variant}
      aria-label={title}
      onCancel={close}
      onClick={(e) => {
        if (e.target === e.currentTarget) close()
      }}
    >
      <div className="modal-body">
        <header className="modal-title">
          <h2>{title}</h2>
          {extra}
          <button className="circle" onClick={close} aria-label={'关闭' + title}>
            <X />
          </button>
        </header>
        {children}
        <Problem />
      </div>
    </dialog>
  )
}
export function Problem() {
  const [error, warn] = useState('')
  const marker = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const problem = (e: Event) => {
      const top = Array.from(document.querySelectorAll('dialog[open]')).at(-1)
      if (!top || top === marker.current?.closest('dialog')) warn((e as CustomEvent<string>).detail)
    }
    changes.addEventListener('problem', problem)
    return () => changes.removeEventListener('problem', problem)
  }, [])
  return (
    <div className="problems" ref={marker}>
      {error && (
        <div className="error" role="alert">
          {error}
          <button aria-label="关闭提示" onClick={() => warn('')}>
            <X size={16} />
          </button>
        </div>
      )}
    </div>
  )
}
