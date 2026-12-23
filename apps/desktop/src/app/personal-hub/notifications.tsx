import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { ErrorBanner } from '@/components/ui/error-state'
import { Input } from '@/components/ui/input'
import { Loader } from '@/components/ui/loader'
import { Switch } from '@/components/ui/switch'

import { type Hub, type QuietHours, useHubChange } from './api'
import { disablePush, enablePush, getPushStatus, testPush } from './push'

const pushCopy = {
  unsupported: '此环境不支持推送。请通过 HTTPS 使用支持推送的浏览器。',
  denied: '通知权限已关闭。请在系统或浏览器的网站设置中允许通知，再返回此页。',
  off: '尚未开启。开启时请在系统提示中允许通知。',
  on: '已开启。可发送测试通知，确认这台设备能否收到。'
}

function PushSettings({ publicKey }: { publicKey: string }) {
  const status = useQuery({
    queryKey: ['personal-push', publicKey],
    queryFn: () => getPushStatus(publicKey),
    staleTime: 0,
    retry: false,
    refetchOnWindowFocus: true
  })
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const [tested, setTested] = useState(false)

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setTested(false)
    setFailed(false)
    try {
      // Browser permission prompts must run under the activating click.
      await action()
      setTested(action === testPush)
    } catch {
      setFailed(true)
    } finally {
      await status.refetch()
      setBusy(false)
    }
  }

  return (
    <section className="personal-hub-stack">
      <h3>本机推送</h3>
      {status.isPending && <Loader className="size-6" label="正在检查推送权限" />}
      {!publicKey ? <p>服务端尚未配置推送密钥。</p> : status.data && <p>{pushCopy[status.data]}</p>}
      <p className="personal-hub-meta">
        iPhone 或 iPad：在 Safari 中轻点「分享」→「添加到主屏幕」，从主屏幕打开后再开启推送。
      </p>
      <div className="personal-hub-line">
        {status.data === 'off' && (
          <Button disabled={!publicKey || busy} onClick={() => void run(() => enablePush(publicKey))}>
            开启推送
          </Button>
        )}
        {status.data === 'on' && (
          <>
            <Button disabled={busy} onClick={() => void run(testPush)}>
              发送测试通知
            </Button>
            <Button disabled={busy} onClick={() => void run(disablePush)} variant="secondary">
              关闭本机推送
            </Button>
          </>
        )}
        {(status.isError || status.data === 'denied') && (
          <Button disabled={busy} onClick={() => void status.refetch()} variant="secondary">
            重新检查
          </Button>
        )}
      </div>
      {tested && <span role="status">已提交测试，请检查系统通知。</span>}
      {(failed || status.isError) && <ErrorBanner>推送操作失败，请检查权限和网络后重试。</ErrorBanner>}
    </section>
  )
}

function QuietSettings({ quiet }: { quiet: QuietHours }) {
  const [draft, setDraft] = useState<QuietHours | null>(null)
  const change = useHubChange()
  const current = draft ?? quiet
  const { enabled, start, end } = current
  const invalid = enabled && start === end

  return (
    <form
      className="personal-hub-stack"
      onSubmit={event => {
        event.preventDefault()
        change.mutate({ action: 'quiet', body: { enabled, start, end } }, { onSuccess: () => setDraft(null) })
      }}
    >
      <div className="personal-hub-line">
        <h3>免打扰时段</h3>
        <span className="personal-hub-meta">{quiet.timezone}</span>
        <Switch
          aria-label="启用免打扰"
          checked={enabled}
          className="ms-auto"
          disabled={change.isPending}
          onCheckedChange={next => setDraft({ ...current, enabled: next })}
          size="xs"
        />
      </div>
      <div className="personal-hub-times">
        <label>
          开始时间
          <Input
            disabled={change.isPending}
            onChange={e => setDraft({ ...current, start: e.target.value })}
            required
            type="time"
            value={start}
          />
        </label>
        <label>
          结束时间
          <Input
            disabled={change.isPending}
            onChange={e => setDraft({ ...current, end: e.target.value })}
            required
            type="time"
            value={end}
          />
        </label>
      </div>
      <div className="personal-hub-line">
        {invalid && <ErrorBanner>请选择不同的开始和结束时间。</ErrorBanner>}
        <Button
          disabled={!draft || invalid || change.isPending}
          loading={change.isPending}
          type="submit"
          variant="secondary"
        >
          保存免打扰设置
        </Button>
        {!draft && change.isSuccess && <span role="status">已保存</span>}
        {change.isError && <ErrorBanner>设置未保存，请重试。</ErrorBanner>}
      </div>
    </form>
  )
}

export function Notifications({ data }: { data: Hub }) {
  return (
    <>
      <PushSettings key={data.public_key} publicKey={data.public_key} />
      <QuietSettings quiet={data.quiet} />
    </>
  )
}
