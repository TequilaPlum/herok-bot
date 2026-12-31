import type { TeamEvent } from '../../state/team'
import { useState } from 'react'
import { act, Form, name, useData, type ViewProps } from '../../components/common'
import { dispatch } from '../../hermes-client/handoff'
import { refresh } from '../../hermes-client/ws'
import type { HandoffRecord } from '../../hermes-client/schemas'

const stages = { queued: '排队中', running: '执行中', completed: '已完成', failed: '失败', needs_approval: '等待审批' }
interface ReceiptProps extends ViewProps {
  task: HandoffRecord
}
function Receipt({ task, client, jump, bot }: ReceiptProps) {
  const [card, set] = useState('')
  const source = task.source_bot === bot.slug
  const peer = source ? task.target_bot : task.source_bot
  return (
    <div className="receipt" data-testid="receipt" data-status={task.status}>
      <div className="row">
        <button onClick={() => jump(peer)}>@{peer}</button>
        <strong>
          {task.action === 'queue_todo' ? '待办' : '协作'}　{stages[task.status]}
        </strong>
        {source && !task.brought_back_at && ['completed', 'failed'].includes(task.status) && (
          <button onClick={() => act(client.bring(task.id).then((r) => set(r.card)))}>带回结果</button>
        )}
      </div>
      <p>{task.context_brief.replaceAll('MEDIA:', '')}</p>
      {task.error && !task.brought_back_at && <p role="alert">{task.error}</p>}
      {source && (card || task.brought_back_at) && (
        <div data-testid="result">
          <strong>协作结果</strong>
          <p>{card || task.result_summary || task.error}</p>
        </div>
      )}
    </div>
  )
}
export function Receipts(props: ViewProps) {
  const tasks = useData(props.client.tasks, 15000)
  const [more, set] = useState(false)
  const visible = tasks?.filter((t) => [t.source_bot, t.target_bot].includes(props.bot.slug)) || []
  return (
    <>
      {visible.length > 3 && <button onClick={() => set(!more)}>{more ? '收起' : '查看更早的协作'}</button>}
      {visible
        .slice(0, more ? undefined : 3)
        .reverse()
        .map((t) => (
          <Receipt key={t.id} task={t} {...props} />
        ))}
    </>
  )
}
export function Banner({ client, item }: { client: ViewProps['client']; item?: TeamEvent }) {
  return (
    item && (
      <div className="banner" data-testid="team-banner">
        <span>
          <strong>{item.topic}</strong>　{item.summary}
        </span>
        <button onClick={() => act(client.revoke(item.id))}>撤回</button>
      </div>
    )
  )
}
export function Drawer({ client, bot, bots, close }: ViewProps & { close: () => void }) {
  return (
    <Form
      className="drawer"
      onSave={async (r) => {
        const todo = r('action') === 'todo'
        const task = await client.assign(todo, {
          target_bot: r('target'),
          goal: r('goal'),
          known_facts: r('facts'),
          artifacts: r('files')
        })
        close()
        refresh()
        if (!todo) act(dispatch(client, task))
      }}
    >
      <div className="fields">
        <select aria-label="目标助理" name="target" required>
          {bots
            .filter((b) => b.slug !== bot.slug)
            .map((b) => (
              <option key={b.slug} value={b.slug}>
                {name(b)}
              </option>
            ))}
        </select>
        <select aria-label="处理方式" name="action">
          <option value="dispatch">立即执行</option>
          <option value="todo">下轮待办</option>
        </select>
      </div>
      <input required name="goal" placeholder="任务目标" />
      <input name="facts" placeholder="已知事实" />
      <textarea rows={2} name="files" placeholder="每行一个文件路径" />
      <div className="row">
        <button className="primary">交给助理</button>
        <button type="button" onClick={close}>
          取消
        </button>
      </div>
    </Form>
  )
}
