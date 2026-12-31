<h1 align="center">Herok Bot</h1>

<p align="center">
  <strong>Hermes Agent 内核 × Grok Bot 体验</strong><br>
  一款开源、可自托管的个人多 AI 助理工作台：具备跨 Bot 自主记忆提炼、135 KiB 轻量级 Grok 风格 PC/移动端 PWA，以及严格解耦的零入侵插件架构。
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <strong>简体中文</strong> ·
  <a href="docs/herok/ARCHITECTURE_PHILOSOPHY.md">架构理念白皮书</a> ·
  <a href="personal_plugin/README.md">插件接口文档</a> ·
  <a href="apps/personal-web/README.md">前端说明</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Kernel-Hermes%20Agent-111827?style=flat-square" alt="Hermes Agent Kernel">
  <img src="https://img.shields.io/badge/上游代码补丁-仅%203%20个文件-10b981?style=flat-square" alt="仅 3 个上游代码补丁">
  <img src="https://img.shields.io/badge/前端包体-135%20KiB%20gzip-3b82f6?style=flat-square" alt="135 KiB gzip">
  <img src="https://img.shields.io/badge/切%20Bot%20中位数-16.5%20ms-8b5cf6?style=flat-square" alt="16.5 ms 切换">
  <img src="https://img.shields.io/badge/自动化验收-98%20后端%20%2B%2018%20E2E-f59e0b?style=flat-square" alt="98 后端 + 18 E2E">
  <img src="https://img.shields.io/badge/License-MIT-64748b?style=flat-square" alt="MIT License">
</p>

<p align="center">
  <img src="docs/herok/screenshots/desktop-memory-inspector.png" alt="Herok Bot 桌面端三栏界面：12 款专属助理形象、Markdown 排版与右侧跨 Bot 记忆面板" width="100%">
</p>

---

## 为什么做 Herok Bot？

**Herok Bot** 取名自 **Hermes** 与 **Grok** 的融合：

- **Hermes**（[`NousResearch/hermes-agent`](https://github.com/NousResearch/hermes-agent)）：成熟的开源多档案 Agent 内核，具备工具生态、定时自动化、技能自进化与严格的 Prompt Prefix Cache 工程纪律。
- **Grok Bot**：克制、流畅、面向日常高频使用的 PC 三栏 + 手机双屏多助理交互体验，让多个专业助理像真实团队一样安静协作。

在魔改开源 Agent 的过程中，最常见的陷阱就是「头疼医头、脚疼医脚」：直接往核心仓库和巨石桌面端里堆补丁，很快就会导致上游无法升级、前端越来越重、多 Bot 记忆割裂。**Herok Bot v2 用强约束的三层解耦架构彻底终结了这个问题**：

1. **纯官方 SDK 插件层（`personal_plugin/`）**—— 跨 Bot 自主记忆提炼引擎、团队事件总线、Bot 工作室、协作简报、主动消息分流、Web Push 与四平台信息源连接器全部封装为标准插件，**0 处私有核心导入**。
2. **独立极速前端层（`apps/personal-web/`）**—— 独立 React 19 + TypeScript + Vite PWA，入口包体仅 **135.4 KiB gzip**（相比上游 Desktop ~2.82 MiB 缩小 95%），内置边界检查脚本，完全不入侵上游 Desktop/CLI。
3. **硬门禁补丁预算（`patches/manifest.yaml`）**—— 通过 CI 门禁将上游文件改动锁死在预算内（`max_upstream_files: 5`，当前核心代码补丁仅 3 个文件），每个补丁必须声明退出条件，随时 5 分钟无痛 `rebase upstream/main`。

完整工程理念请参阅 [**架构与工程理念白皮书**](docs/herok/ARCHITECTURE_PHILOSOPHY.md)。

---

## 界面与场景案例

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/herok/screenshots/desktop-dark-chat.png" alt="深色模式主动报告与内联图表" width="100%">
      <br><sub><b>纯净主动推送与 12 款专属形象（深色）</b>—— 自动隐藏底层定时任务/监控触发指令，只呈现干净的助理汇报与内联图表。</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/herok/screenshots/desktop-light-theme.png" alt="浅色主题三栏桌面端" width="100%">
      <br><sub><b>深浅双主题与高识别度视觉体系</b>—— 12 套色彩、轮廓与表情各异的助理形象，跨侧栏、顶部与详情面板一致。</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/herok/screenshots/quote-annotations.png" alt="选区引用与多条批注暂存栏" width="100%">
      <br><sub><b>T3 Code 风格选区引用与跨段批注</b>—— 划选任意消息即可结构化引用回复，或暂存多条定向批注后一次性发出。</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/herok/screenshots/connect-apps.png" alt="连接应用弹窗与四大平台信息源" width="100%">
      <br><sub><b>连接应用与自媒体信息源</b>—— 统一管理官方 OAuth 应用连接器，内置 X / Reddit / 哔哩哔哩 / 抖音共享缓存抓取。</sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/herok/screenshots/mobile-chat.png" alt="Herok Bot 移动端聊天界面" width="32%">&nbsp;&nbsp;
  <img src="docs/herok/screenshots/mobile-inspector.png" alt="Herok Bot 移动端助理详情抽屉" width="32%">
  <br><sub><b>移动端原生感双屏 PWA</b>—— 列表与聊天平滑切换，支持 Markdown 表格、图片灯箱下载与离线 Web Push 通知。</sub>
</p>

---

## 核心特性

### 1. AI-Native 跨 Bot 自主记忆提炼
- **三层记忆架构**：`SharedCore`（跨助理共享事实 + 到期自动清理的关键日程）、`TeamEventBus`（带 TTL 与已读状态的跨助理事件总线）、`PrivateMemory`（单助理可回滚私有知识账本）。
- **零人工维护自动提炼**：接入 `Plugin.idle_task` 与每 3 轮对话增量触发，自动从各助理历史对话和旧记忆中提炼高价值共享事实，新旧 Bot 均无需修改 `SOUL.md` 即可获得团队协作视角。
- **零闲置耗费 & 保护提示词缓存**：无新消息时零模型调用；绝不在会话中途篡改系统提示词，确保 Prompt Prefix Cache 命中率；删除/撤回的事实会写入墓碑，防止后续自动提炼反复复活。
- **完全透明可控**：在右侧「记忆」面板可随时查看提炼状态、点击「立即提炼」、编辑、版本回滚或一键撤回。

### 2. 秒级切 Bot（历史读取与代理启动彻底解耦）
- 切换助理时通过只读 REST 接口（`/chat/history`）直接加载历史消息与 Markdown，无需等待 WebSocket 握手或 Agent 冷启动。
- 后台维护最近 3 个活跃助理的 WebSocket LRU 热连接池（30 秒空闲宽限期），兼顾秒开与低资源占用。

### 3. 消费级聊天交互打磨
- **隐藏机器触发噪声**：定时任务、后台进程回执与监控触发提示词在聊天视图、侧栏预览与记忆提炼三处统一过滤，用户看到的永远是干净的主动消息。
- **专注的 `+` 号菜单**：聚焦真实文件/图片上传（支持粘贴、拖拽与移除）和「委派给其他助理」，不把定时任务做成繁琐表单——想设例行任务，直接跟助理说一句话即可。
- **Bot 电脑实时预览**：右侧面板原生接入 `display.status` / `thumbnail` / `start` / `stop`，随时查看并启停助理的云端桌面。
- **四平台只读信息源**：统一封装 **X (Twitter)**、**Reddit**、**哔哩哔哩**、**抖音** 内容提取、跨 Bot 共享缓存与订阅去重。

---

## 实测性能与门禁指标

以下数据均由统一验收脚本 [`scripts/verify_personal.py`](scripts/verify_personal.py)（`just verify-personal`）在真实多档案隔离网关 + Chromium 下实测产出：

| 验收维度 | Herok Bot v2 实测值 | 门禁预算 / 对比基线 |
|---|---:|---|
| 上游核心代码补丁 | **3 个文件**（`approval/smart.py`、`cron/scheduler_delivery.py`、`justfile`） | 总计 `≤ 5` 个上游文件 |
| 插件私有核心导入 | **0** | `0`（纯官方 SDK 边界） |
| 前端入口 JS（gzip） | **135.4 KiB** | `< 350 KiB`（对比 Desktop ~2.82 MiB） |
| 助理切换中位数 | **16.5 ms** | `< 150 ms` |
| 冷切换渲染耗时（模拟 2.5 s 代理启动延迟） | **363.7 ms** | 读写解耦秒级首屏 |
| 120 条长会话流式帧间隔 P95 | **16.7 ms** | `< 50 ms` |
| 流式输出时历史消息 DOM 变更次数 | **0** | `0` |
| 自动化测试覆盖 | **98 项后端 + 18 项 Playwright E2E** | 五大门禁全绿 |

---

## 两分钟本地一键体验

在完全隔离的临时目录中启动完整体验环境（不会触碰本机 `~/.hermes`，也无需配置付费 API Key）：

```bash
git clone https://github.com/TequilaPlum/herok-bot.git
cd herok-bot

# 启动隔离演示网关（内置 3 个助理 + 4 平台信息源 + personal-web 界面）
scripts/run-in-hermes-env python -m personal_plugin.quickstart --demo
```

运行无头冒烟测试或完整五项架构门禁：

```bash
# 快速端到端冒烟验证
scripts/run-in-hermes-env python -m personal_plugin.quickstart --smoke

# 完整五项门禁：补丁预算 / SDK 边界 / 98 项后端测试 / 前端构建 / 18 项浏览器 E2E
just verify-personal
```

> **国内镜像提示**：若本机 `~/.pip/pip.conf` 指向缺少 `upload-time` 元数据的镜像源，请在命令前加上 `UV_DEFAULT_INDEX=https://pypi.org/simple`。

---

## 自托管生产部署（Caddy 零侵入共存）

Herok Bot 可直接复用你现有的 `~/.hermes` 多档案目录与数据，无需迁移、不会覆盖原生 Hermes Desktop 或 CLI：

1. **在档案的 `config.yaml` 中启用插件**：
   ```yaml
   plugins:
     enabled:
       - hermes-personal
   ```
   将 `personal_plugin/` 软链至 `~/.hermes/plugins/hermes-personal`（或运行 `python -m personal_plugin.install_dev`）。

2. **构建前端静态产物（`apps/personal-web/dist/`）**：
   ```bash
   cd apps/personal-web
   pnpm install --ignore-workspace --frozen-lockfile
   pnpm run build
   ```

3. **配置 Caddy 同源反向代理**：
   ```caddyfile
   bot.example.com {
       encode zstd gzip

       @api path /api/* /auth/* /ws /ws/*
       handle @api {
           reverse_proxy 127.0.0.1:9119
       }

       handle {
           root * /opt/herok-bot/apps/personal-web/dist
           try_files {path} /index.html
           file_server
       }
   }
   ```

---

## 同步上游 Hermes Agent

得益于三层解耦与 [`patches/manifest.yaml`](patches/manifest.yaml) 补丁预算门禁，同步上游更新只需三条命令：

```bash
git remote add upstream https://github.com/NousResearch/hermes-agent.git
git fetch upstream
git rebase upstream/main
just verify-personal
```

---

## 目录结构

```text
herok-bot/
├── personal_plugin/           # Layer 1：纯 SDK 插件（记忆提炼、Bot 工作室、协作、主动推送、四平台连接器）
├── apps/personal-web/         # Layer 2：独立 Grok 风格 React 19 + Vite PWA 与 18 项 Playwright E2E
├── patches/                   # Layer 3：上游补丁预算清单与历史差异审计
├── scripts/verify_personal.py # 统一五项验收门禁（just verify-personal）
├── docs/herok/                # 架构理念白皮书与公开案例截图
└── ...                        # 干净的 NousResearch/hermes-agent 上游内核
```

---

## 致谢与协议

- 内核基于 [Nous Research](https://nousresearch.com) 开源的 [**Hermes Agent**](https://github.com/NousResearch/hermes-agent)。
- 交互与界面美学致敬 **Grok Bot** 与 **T3 Code**。
- 本项目沿用 [MIT License](LICENSE) 开源协议。
