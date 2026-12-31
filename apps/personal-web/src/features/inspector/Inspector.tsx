import { useState } from 'react'
import { Clock3, Settings, X } from 'lucide-react'
import { Form, name, report, useData, type ViewProps } from '../../components/common'
import { Modal, Switch } from '../../components/controls'
import { BotAvatar } from '../../components/BotAvatar'
import { refresh } from '../../hermes-client/ws'
import { Memory } from '../memory/Memory'
import { Desktop } from './Desktop'
import { Library } from './Library'

type RoutineItem = Awaited<ReturnType<ViewProps['client']['routines']>>[number]
function Routine({ task, client }: { task: RoutineItem; client: ViewProps['client'] }) {
  const [edit, expand] = useState(false)
  const [pending, set] = useState<boolean>()
  async function change(enabled: boolean) {
    set(enabled)
    try {
      await client.setRoutine(task.id, enabled, task.schedule)
      refresh()
    } catch (error) {
      report(error)
    } finally {
      set(undefined)
    }
  }
  return (
    <div className="routine">
      <div className="setting">
        <button className="plain" aria-expanded={edit} onClick={() => expand(!edit)}>
          <Clock3 size={16} />
          <span className="stack">
            <strong>{task.title}</strong>
            <small>{task.schedule}</small>
          </span>
        </button>
        <Switch
          label={task.title}
          checked={pending ?? task.enabled}
          disabled={pending !== undefined}
          change={(v) => void change(v)}
        />
      </div>
      {edit && task.state === 'paused' && <small>已暂停</small>}
      {edit && task.enabled && task.state === 'scheduled' && task.next_run_at && (
        <small>下次执行 {new Date(task.next_run_at).toLocaleString()}</small>
      )}
      {edit && (
        <Form
          key={task.schedule}
          onSave={async (r) => {
            await client.setRoutine(task.id, task.enabled, r('schedule'))
            expand(false)
          }}
        >
          <input name="schedule" aria-label="执行计划" required defaultValue={task.schedule} />
          {task.last_result && <small>上次结果 {task.last_result}</small>}
          <button disabled={pending !== undefined}>更新计划</button>
        </Form>
      )}
    </div>
  )
}
interface InspectorProps extends ViewProps {
  close: () => void
  settings: () => void
  clone: () => void
  initialMemory: boolean
  mobile: boolean
}
function Activity({ bot, client, clone }: InspectorProps) {
  const tasks = useData(client.routines)?.filter((t) => t.bot === bot.slug)
  const [more, expand] = useState(false)
  const summary = bot.blueprint?.role_summary || bot.blueprint?.soul_markdown || '尚未填写助理简介。'
  const soul = bot.blueprint?.soul_markdown
  return (
    <div className="activity">
      <h3>关于</h3>
      <div className="grouped about">
        <p className={more ? '' : 'clamp'}>
          {summary}
          {more && soul && summary !== soul ? '\n\n' + soul : ''}
        </p>
        <div className="row">
          {(summary.length > 78 || (soul && summary !== soul)) && (
            <button className="plain" onClick={() => expand(!more)}>
              {more ? '收起' : '展开'}
            </button>
          )}
          <button className="plain" onClick={clone}>
            克隆此助理
          </button>
        </div>
      </div>
      <h3>例行任务</h3>
      <div className="grouped routines">
        {tasks?.length === 0 && <p>暂无例行任务</p>}
        {tasks?.map((t) => (
          <Routine key={t.id} task={t} client={client} />
        ))}
      </div>
      <Desktop slug={bot.slug} />
    </div>
  )
}
export function Inspector(props: InspectorProps) {
  const { bot, close, settings, mobile } = props
  const [tab, select] = useState(props.initialMemory ? '记忆' : '动态')
  const gear = (
    <button className="circle" aria-label="助理设置" onClick={settings}>
      <Settings />
    </button>
  )
  const content = (
    <div className="inspector-content">
      <div className="hero">
        <BotAvatar slug={bot.slug} size={60} />
        <h2>{name(bot)}</h2>
      </div>
      <nav aria-label="助理详情">
        {['动态', '记忆', '资料库'].map((t) => (
          <button key={t} aria-pressed={t === tab} onClick={() => select(t)}>
            {t}
          </button>
        ))}
      </nav>
      {tab === '动态' ? <Activity {...props} /> : tab === '记忆' ? <Memory {...props} /> : <Library {...props} />}
    </div>
  )
  return mobile ? (
    <Modal variant="inspector" title="助理详情" close={close} extra={gear}>
      {content}
    </Modal>
  ) : (
    <aside className="inspector" aria-label="助理详情">
      <header>
        {gear}
        <button className="circle" aria-label="关闭助理详情" onClick={close}>
          <X />
        </button>
      </header>
      {content}
    </aside>
  )
}
