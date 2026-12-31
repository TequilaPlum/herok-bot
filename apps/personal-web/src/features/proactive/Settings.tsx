import { useState } from 'react'
import { Activity, BellOff, Bot, Settings as Gear } from 'lucide-react'
import { name, type ViewProps } from '../../components/common'
import { Modal, Switch } from '../../components/controls'
import { BotAvatar } from '../../components/BotAvatar'
import type { Preferences } from '../../state/preferences'
import { Clone } from '../studio/Studio'
import { QuietHours, Push, Health } from './Inbox'

const sections = { 通用: Gear, 'Bot 管理': Bot, 免打扰与推送: BellOff, 健康状态: Activity }
interface SettingsProps extends ViewProps {
  prefs: Preferences
  manage: boolean
  close: () => void
  studio: () => void
}
export function Settings(props: SettingsProps) {
  const { prefs, manage, client, bot, close, studio } = props
  const [tab, select] = useState(manage ? 'Bot 管理' : '通用')
  return (
    <Modal title="设置" variant="settings" close={close}>
      <nav aria-label="设置分类">
        {Object.entries(sections).map(([label, Icon]) => (
          <button key={label} aria-current={tab === label} onClick={() => select(label)}>
            <Icon size={17} />
            {label}
          </button>
        ))}
      </nav>
      <div className="page" key={tab}>
        <h2>{tab}</h2>
        {tab === '通用' && (
          <>
            <h3>外观</h3>
            <div className="grouped">
              <label className="setting">
                主题
                <select value={prefs.theme} onChange={(e) => prefs.setTheme(e.target.value)}>
                  <option value="dark">深色</option>
                  <option value="light">浅色</option>
                  <option value="system">跟随系统</option>
                </select>
              </label>
            </div>
            <h3>输入</h3>
            <div className="grouped">
              <div className="setting">
                <div>
                  发送消息快捷键<small>{prefs.modifier ? '⌘ / Ctrl + Enter' : 'Enter'} 发送，Shift + Enter 换行</small>
                </div>
                <Switch label="使用 ⌘ 或 Ctrl + Enter 发送" checked={prefs.modifier} change={prefs.setModifier} />
              </div>
            </div>
          </>
        )}
        {tab === 'Bot 管理' && (
          <>
            <div className="setting grouped">
              <BotAvatar slug={bot.slug} />
              <span className="stack">
                <strong>{name(bot)}</strong>
                <small>{bot.blueprint?.role_summary || bot.slug}</small>
              </span>
              <button onClick={studio}>新建助理</button>
            </div>
            <Clone {...props} />
          </>
        )}
        {tab === '免打扰与推送' && (
          <>
            <QuietHours client={client} />
            <Push client={client} />
          </>
        )}
        {tab === '健康状态' && <Health client={client} detailed />}
      </div>
    </Modal>
  )
}
