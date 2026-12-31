import { useState } from 'react'
import { BotAvatar } from '../../components/BotAvatar'
import { api } from '../../hermes-client/rest'
import type { Blueprint } from '../../hermes-client/schemas'
import { Form, name, split, useData, type ViewProps } from '../../components/common'

export function Studio({ bot, client, jump }: ViewProps) {
  const presets = useData(client.presets)
  const [preset, choose] = useState<string>()
  const [bp, preview] = useState<Blueprint>()
  return (
    <div className="page">
      <Form onSave={async (read) => preview(await client.preview(read('prompt'), preset))}>
        <textarea name="prompt" placeholder="用一句话描述工作内容" aria-label="工作内容" maxLength={4000} />
        <div className="row">
          {presets?.map((p) => (
            <button
              type="button"
              key={p.id}
              title={p.role}
              aria-pressed={preset === p.id}
              onClick={() => choose(preset === p.id ? undefined : p.id)}
            >
              {p.name}
            </button>
          ))}
        </div>
        <button className={bp ? '' : 'primary'}>生成蓝图</button>
      </Form>
      {bp && (
        <Form
          key={JSON.stringify(bp)}
          onSave={async (read) => {
            const blueprint = {
              ...bp,
              display_name: read('name'),
              slug: read('slug'),
              role_summary: read('role'),
              soul_markdown: read('soul'),
              recommended_skills: split(read('skills')),
              allowed_connectors: split(read('connectors')),
              shared_memory_tags: split(read('tags')),
              proactive_triggers: bp.proactive_triggers.map((t, i) => ({ ...t, enabled: !!read('trigger' + i) }))
            }
            const result = await client.forge(blueprint)
            if (blueprint.proactive_triggers.some((t) => t.enabled)) {
              const owner = api(result.slug)
              const triggers = await owner.routines()
              for (const t of triggers.filter((t) => t.bot === result.slug && t.enabled))
                await owner.setRoutine(t.id, true, t.schedule)
            }
            jump(result.slug)
          }}
        >
          <h3>蓝图预览</h3>
          <div className="fields">
            <label>
              显示名称
              <input required name="name" defaultValue={bp.display_name} />
            </label>
            <label>
              标识
              <input required name="slug" pattern="[a-z0-9][a-z0-9\-]{1,31}" defaultValue={bp.slug} />
            </label>
          </div>
          <label>
            岗位
            <input name="role" required defaultValue={bp.role_summary} />
          </label>
          <label>
            SOUL
            <textarea name="soul" rows={6} defaultValue={bp.soul_markdown} />
          </label>
          <div className="fields">
            <label>
              推荐技能
              <input name="skills" defaultValue={bp.recommended_skills.join(', ')} />
            </label>
            <label>
              连接器
              <input name="connectors" defaultValue={bp.allowed_connectors.join(', ')} />
            </label>
            <label>
              团队标签
              <input name="tags" defaultValue={bp.shared_memory_tags.join(', ')} />
            </label>
          </div>
          {bp.proactive_triggers.map((t, i) => (
            <label key={i}>
              <input type="checkbox" name={'trigger' + i} defaultChecked={t.enabled} /> {t.title}{' '}
              <small>{t.schedule}</small>
            </label>
          ))}
          <button className="primary">创建助理</button>
        </Form>
      )}
      <Clone bot={bot} client={client} jump={jump} />
    </div>
  )
}

export function Clone({ bot, client, jump }: Pick<ViewProps, 'bot' | 'client' | 'jump'>) {
  return (
    <section>
      <h2 className="row">
        <BotAvatar slug={bot.slug} size={24} />
        克隆{name(bot)}
      </h2>
      <p>只复制蓝图与技能，不复制历史/记忆/运行态</p>
      <Form onSave={async (read) => jump((await client.clone(read('slug'), read('name') || undefined)).slug)}>
        <div className="fields">
          <label>
            新标识
            <input name="slug" required pattern="[a-z0-9][a-z0-9\-]{1,31}" />
          </label>
          <label>
            新名称
            <input name="name" placeholder={name(bot)} />
          </label>
        </div>
        <button>干净克隆</button>
      </Form>
    </section>
  )
}
