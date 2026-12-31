import { useEffect, useState } from 'react'
import { Monitor, MonitorOff } from 'lucide-react'
import { Modal, useGateway } from '../../components/controls'
import type { DisplayStatus } from '../../hermes-client/schemas'

export function Desktop({ slug }: { slug: string }) {
  const gateway = useGateway(slug)
  const [open, show] = useState(false)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<DisplayStatus>()
  const [frame, setFrame] = useState('')
  const [error, warn] = useState('')
  const [suppressed, hide] = useState(false)
  useEffect(() => {
    if (!gateway) {
      setFrame('')
      setStatus(undefined)
      return
    }
    if (busy) return
    let stopped = false
    let timer = 0
    async function poll() {
      if (!gateway || stopped) return
      try {
        if (document.hidden) return
        const next = await gateway.displayStatus()
        if (stopped) return
        setStatus(next)
        const human = next.lease.holder === 'human'
        const shot = next.running && !human ? await gateway.thumbnail() : null
        if (stopped) return
        hide(human || !!shot?.suppressed)
        setFrame(human || shot?.suppressed ? '' : shot?.data_url || '')
      } catch {
        if (!stopped) {
          setFrame('')
          setStatus(undefined)
        }
      } finally {
        if (!stopped) timer = window.setTimeout(poll, open ? 2500 : 12000)
      }
    }
    void poll()
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [gateway, open, busy])
  async function change() {
    if (!gateway || busy || !status) return
    setBusy(true)
    warn('')
    try {
      const next = status.running ? await gateway.stopDesktop() : await gateway.startDesktop()
      setStatus(next)
      setFrame('')
      if (next.running === status.running) warn('桌面状态尚未改变，请稍后再试。')
    } catch {
      warn(status.running ? '无法停止桌面，请检查是否有人正在使用。' : '无法启动桌面，请检查网关的桌面环境和可用内存。')
    } finally {
      setBusy(false)
    }
  }
  const label = !status
    ? '暂不可用'
    : status.running
      ? '运行中'
      : !status.installed || !status.supported
        ? '未安装'
        : '休眠中'
  const reason = !gateway
    ? '正在连接网关…'
    : !status
      ? '当前网关未提供桌面状态。'
      : !status.supported
        ? '此网关环境不支持 Bot 桌面。'
        : !status.installed
          ? '网关尚未安装桌面环境。'
          : suppressed
            ? '有人正在操作电脑，预览已暂停。'
            : status.running && !frame
              ? '暂时无法获取预览。'
              : status.blocker || ''
  const preview = frame ? <img src={frame} alt="Bot 桌面实时预览" /> : status?.running ? <MonitorOff /> : <Monitor />
  return (
    <>
      <h3>电脑</h3>
      <button className="computer grouped" onClick={() => show(true)}>
        <span>
          Bot 的电脑<small className={status?.running ? 'running' : ''}>{label}</small>
        </span>
        <span className="screen">{preview}</span>
      </button>
      {open && (
        <Modal title="Bot 的电脑" variant="desktop" close={() => show(false)}>
          <div className="page">
            <div className="screen">{preview}</div>
            <div className="setting">
              <span>{label}</span>
              <button
                className="primary"
                disabled={
                  !gateway ||
                  busy ||
                  suppressed ||
                  !status?.supported ||
                  !status.installed ||
                  (!status.running && !!status.blocker)
                }
                onClick={() => void change()}
              >
                {busy ? '处理中…' : status?.running ? '停止桌面' : '启动桌面'}
              </button>
            </div>
            {reason && <p>{reason}</p>}
            {error && <p role="alert">{error}</p>}
          </div>
        </Modal>
      )}
    </>
  )
}
