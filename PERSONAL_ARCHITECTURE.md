# Hermes-Bot 个人助理扩展架构说明

本文档记录本仓库在 [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) 原生 **Bot Mode（Agents View）** 之上所做的个人化架构扩展、设计初衷、关键工程取舍，以及与上游原生 Bot Mode 的边界差异。

> **定位声明**：本项目并非另起炉灶的框架，而是建立在上游 Hermes 多 Profile Multiplexer、永久 Bot Chat、WebApp 与 Bot Desktop 底座之上的 **opt-in 个人助理层**（通过 `<root>/personal-data/assistant-v1` 显式开启；未开启时保持上游原有行为）。

---

## 1. 背景与初衷：为什么要在原生 Bot Mode 之上再做一层？

上游 Hermes 原生 Bot Mode 已经提供了很扎实的多 Agent 基础设施：每个 Agent 是一个隔离的 `~/.hermes/profiles/<name>/` 目录，拥有唯一的永久对话（Bot Chat）、头像与分组、定时任务（Routines）、群聊、独立虚拟桌面（Agent Screen）以及跨 Agent 私信与跨机 Relay。

但上游 Bot Mode 的默认定位是**面向开发者的通用多 Agent 容器**（官方文档对其界定是 *“a UI over profiles... no background daemons, no extra storage”*），鼓励自由组建团队、互发私信和按 Agent 强隔离运行。当我们把它拿来作为**单人日常高频使用的多专职私人助理**（学业复习、求职跟进、运动打卡、邮件筛选、每日资讯）时，真实使用中集中暴露了以下几类工程与体验痛点：

1. **长对话容易丢主线，临时插话会冲掉上下文**：学习或做任务到一半“顺便查个考场/快递”，或者触发上下文压缩后，模型经常忘记刚才讲到哪一步、哪些只是示范过、哪些才是用户真正做对的。
2. **长期记忆缺少分层与防复发治理**：所有信息混在单一 `MEMORY.md` 里，过期的 DDL 不会自动归档，被纠正的旧事实仍残留，删掉的记忆也可能被后续整理重新写回；且后台 review 允许修改共享 Skill，存在把私人习惯写进共享技能的风险。
3. **缓存命中率与 Token 成本失真**：
   - 上游将所有 OpenAI-spec 路由默认按 30 分钟续期估算前缀缓存，但实际主力路由（如 Google AI Ultra / Gemini 4）的隐式缓存窗口约为 5 分钟；
   - 进入压缩阈值下方 12% 带宽后盲目触发后台预压缩，旧窗口很小时净节省有限，反而白花摘要调用并重建前缀；
   - 定时巡检无论有无重要变化都往 Bot Chat 里塞消息，既打断聊天，又把主会话上下文撑大。
4. **思考模型在自动审批下易超时卡死**：上游 `approval/smart.py` 给审批裁决的 `max_tokens=16`，强制思考模型会把 16 tokens 耗尽在隐藏推理中并返回空答，导致常规读资料命令被迫升级人工审批并卡满超时。
5. **角色派生容易带出私有数据**：UI 新建默认从 `default` 克隆，复制角色会把源 Profile 的 `MEMORY.md` / `USER.md` 一并拷走；这适合“身份迁移”，不符合“复用岗位结构但隔离隐私”的预期。
6. **单机 VPS 多 Bot 资源与多端触达问题**：6 个 Bot 启动 6 套独立 Xvnc/Xfce + Chromium 内存开销大且每个网站都要重复登录；同时日常在手机上需要一个免装原生 App 的集中通知入口与锁屏提醒。

因此，这套架构的目标非常明确且克制：**尽量少侵入上游核心，用确定性规则、清晰的数据边界和低开销离线治理，把通用的多 Agent 容器打磨成省成本、不串档、少打扰、可回滚的单人日常助理系统。**

---

## 2. 总体架构与四条工程不变量

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│ 客户端层：桌面 WebApp / 手机同站 PWA (apps/desktop)                          │
│ · 简化 Bot 侧栏 + 最近 4 个 Bot Chat LRU 热切 (store/bot-tile-cap.ts)        │
│ · 个人中心 Personal Hub：收件箱 / 静默时段 / Snooze / 台账 / VAPID Web Push  │
│ · 划词引用纠偏、自然语言阶段提示、MEDIA 附件预览卡、Mermaid/KaTeX、Grok Noir │
└──────────────────────────────┬──────────────────────────────────────────────┘
                               │ HTTPS (Caddy) / WS Keepalive / Basic Auth
┌──────────────────────────────▼──────────────────────────────────────────────┐
│ 网关与服务层 (hermes_cli/web_server.py + tui_gateway/)                       │
│ · /api/personal/* (personal_pack/hub/routes.py，仅限本地 Basic Auth 本人)    │
│ · profiles.create(personal_role=true) → 统一走 personal_pack 原子铸造        │
│ · 可选单主共享云桌面/浏览器 (HERMES_SHARED_BOT_DESKTOP=1)                    │
└──────────────┬──────────────────────────────────────────────┬───────────────┘
               │ 已认证人类对话 Turn                           │ 定时任务 Cron
┌──────────────▼──────────────────────────┐   ┌──────────────▼────────────────┐
│ Agent Turn 管线 (agent/turn_context.py)  │   │ Cron 投递分流层               │
│ · 压缩前抓取 24 条历史快照               │   │ (cron/scheduler_delivery.py   │
│ · 当轮 user context 注入 personal_note   │   │  → personal_pack/hub/routing) │
│ · 绝不改历史 / 绝不中途重拼 System Prompt │   │ · 无变化 → 静默吞掉           │
│ · 缓存时钟 5m 封顶 + 低收益预压缩节流     │   │ · 普通通知 → 进个人收件箱     │
└──────────────┬──────────────────────────┘   │ · 紧急/异常/附件 → 回主聊     │
               │                              └──────────────┬────────────────┘
┌──────────────▼──────────────────────────┐                  │
│ personal_pack/assistant/ (认知与记忆层)  │   ┌──────────────▼────────────────┐
│ · focus.py        (L1 会话工作记忆)      │   │ 独立守护与离线定时器 (deploy) │
│ · dreams.py       (L2 P1/P2 分层记忆)    │   │ · hermes-inbox.service        │
│ · preferences.py  (L3 显式表达偏好)      │   │   (收件箱扫描 + Web Push)     │
│ · adaptation.py   (L4 衰减式隐式适应)    │   │ · hermes-personal-review      │
│ · course_index.py (L5 领域时效索引)      │   │   (每小时断网零 LLM 复盘)     │
│ · teaching.py     (动态教学策略引擎)     │   └───────────────────────────────┘
│ · coordination.py (显式跨 Bot 授权账本)  │
└─────────────────────────────────────────┘
```

整个实现围绕四条工程不变量展开：

1. **Prefix-Safe 上下文注入**：所有个人化状态只在 `agent/turn_context.py` 的当轮 user context 中合并注入，**不改写历史消息、不中途重拼 System Prompt、不动态增删工具表**，保护前缀缓存不被击穿。
2. **离线治理零 LLM**：长期记忆抽取/归档/冲突裁决、适应习惯衰减清理、课程时效索引全部基于确定性规则 + SQLite，由 `hermes-personal-review.timer` 在**断网沙箱**（`PrivateNetwork=yes`）里定时运行，不消耗额外模型 Token，也不唤醒对话模型。
3. **显式门禁与最小权限**：
   - 所有行为以 `<root>/personal-data/assistant-v1` 为准入开关；
   - 严格过滤 Cron、Subagent、合成消息、`hidden` 会话与机器人自身发言，避免“AI 读自己的提示词后自我强化”；
   - 所有持久化路径均做绝对路径校验与防软链（symlink）检查；
   - 语言风格与操作授权彻底分离，偏好设置永远不能推导出外发、免审批或跨 Bot 读写权限。
4. **默认 dry-run、可审计、可回滚**：所有离线迁移与治理脚本（`dreams.py`、`migrate.py`、`quiet.py`、`review.py`）默认只读演练，显式传 `--apply` 才落盘；记忆变更保留版本快照；提供不打印对话正文的只读运营计数（`metrics.py`）。

---

## 3. 多层记忆架构（6 层分离设计）

单一记忆文件难以同时承载“当前这一题做到哪一步”“长期不变的个人背景”“下周三截止的作业”和“最近两天嫌我讲太快”四类生命周期完全不同的状态。本架构按**时效、作用域、可信度与写入路径**将记忆拆分为 6 层：

| 层级 | 核心模块与存储路径 | 作用域 | 写入方式 | 生命周期与治理 | 注入策略与上限 |
|---|---|---|---|---|---|
| **L0 原生基座** | `SOUL.md`、`memories/{MEMORY,USER}.md`、`state.db` | 单 Profile | 手工 / 原生 memory 工具 | 永久；个人模式下后台 review 禁用 `skill_manage`，技能只读 | System Prompt 固定前缀 |
| **L1 会话工作记忆** | `personal_pack/assistant/focus.py`<br>`<profile>/personal-data/focus.sqlite3` | `Profile + Rotation-stable Session` | 每轮实时状态机（消费压缩前历史快照） | 72h TTL；单 Profile 上限 64 会话；用户显式结束即清空 | 每轮 ≤ 480 字；标注为非指令参考数据 |
| **L2 分层长期记忆 (P1/P2 + Dreams)** | `personal_pack/assistant/dreams.py` & `dream_layers/`<br>`<profile>/personal-data/dreams/dreams.sqlite3` | 单 Profile 私有 | 每小时离线只读扫描 `state.db`（零 LLM） | P1 事实永久（纠错自动 `superseded`）；P2 进度/DDL 过期或完成自动 `archived`；32 版本回滚 + 防复活墓碑 | 按课程号 / 英文词 / 中文 2-3gram 计分**按需召回 ≤ 4 条 / 700 字** |
| **L3 显式表达偏好** | `personal_pack/assistant/preferences.py`<br>本岗 `style.sqlite3` / 全局 `shared-style.sqlite3` | 本 Profile 或 显式全局 | 受限语法（7 种固定风格），须显式说“以后/默认” | 永久，支持撤销；单次要求只记 14 天信号，二次提醒可固化 | 生效偏好随轮注入并标明作用域 |
| **L4 衰减式隐式适应** | `personal_pack/assistant/adaptation.py` & `review.py`<br>`<profile>/personal-data/adaptation.sqlite3` | 单 Profile 私有 | 仅存 8 种枚举码，**不存用户原话**；重复 2 次晋升 | 信号 3 天 / 10 轮过期；习惯初始 7 天，强化 +3 天，封顶 14 天；到期前 48h 标记临近衰减 | 受当轮显式覆盖与 L3 显式偏好自动压制 |
| **L5 结构化台账与领域索引** | `personal_pack/hub/records.py`（`records.sqlite3` / `shared.sqlite3`）<br>`personal_pack/assistant/course_index.py` | 私有或显式共享 | CLI / Skill / 个人中心 UI / 离线索引 | 显式增删改；课程索引区分考试类型与核对日 | 触发领域话题时按需注入 |

### 关键设计细节

- **L1 抗压缩、抗插话与证据驱动进度（`focus.py`）**：
  - 在 `agent/turn_context.py` 中，先通过 `_snapshot_pre_compaction_history(conversation_history, limit=24)` 在 turn-start 压缩改写历史之前取只读快照，并使用跨轮换稳定的 `conversation_id` 作为键，保证会话压缩后工作记忆不丢。
  - 当检测到用户发出“顺便查一下考场/邮件/天气”等旁路查询（`side_topic`）时，将主任务标为 `interrupted`（挂起）而非覆盖，回应完插话后说“继续”即可回到原进度。
  - 严格区分 `taught`（已讲/示范）、`attempted`（用户已尝试）和 `mastered`（经确认掌握），拒绝把沉默、Cron、或口头“会了”误记为掌握；遇到用户纠正立刻置 `step_hold=True` 锁定进度、防止跳步。
  - 落盘前对私钥、Bearer/Basic Token、JWT、厂商 Key、密码和 URL 敏感参数执行脱敏。

- **L2 离线增量“做梦”与遗忘墓碑（`dream_layers/`）**：
  - 通过只读连接按 `last_message_id` 游标与 `seen_uids` 增量扫描 `state.db`（单次上限 2,000 行），过滤掉 Cron、Subagent、合成通知、代码块、附件、凭据、疑问句和粘贴的课表/座位号。
  - **P1（长期事实/偏好/纠错）** 与 **P2（有时效性的任务进度/DDL/结课）** 分层存储；支持显式日期与“明天/下周三”等相对日期解析，过期自动归档。
  - 新记录与同 `topic_key` 旧记录冲突或带“不是 X 而是 Y”纠错时，自动将旧记录标记 `superseded` 并保留来源时间戳、消息 UID 和最多 5 条脱敏 `evidence`。
  - 用户执行“忘掉记忆 XXX”或 `/dreams forget` 时，不仅删除当前记录，还会写入 `tombstones`（按 `canonical_fp` 与 `source_message_uid`）并同步清理 `versions` 历史快照中的对应条目，防止下次扫描让已遗忘内容重新复活。
  - 保留最近 32 个版本快照，支持 CLI `--versions` 查看与 `--rollback` 回滚；写入采用乐观版本检查，防止并发离线扫描覆盖用户的即时遗忘操作。

- **L3 与 L4 的克制学习闭环（`preferences.py` + `adaptation.py`）**：
  - 明确区分**显式偏好（L3）**与**隐式反馈（L4）**：只有明确说出“以后/默认……”才持久化为长期偏好，且必须显式说出“所有助理/全部机器人……”才写入全局 `shared-style.sqlite3`；
  - 对“讲太快了”“别跳步”“别一次塞太多”等自然反馈，L4 首次仅当轮生效，在 3 天且 10 轮间隔内再次出现才晋升为 7 天临时习惯，随时间自动衰减归零，避免一次偶发情绪永久改变模型行为；
  - 一旦 L3 存在冲突的显式偏好，或用户当轮说出覆盖句（如“这次直接从头到尾完整推一遍”），自动压制对应 L4 习惯。

- **L0 共享技能只读保护（`agent/background_review.py`）**：
  - 多 Bot 共享技能目录时，任何单个 Bot 在后台 review 阶段调用 `skill_manage` 都可能把私人偏好泄漏给其他岗位。个人模式下后台 review 显式移除 `skill_manage` 写入权限，只保留只读查阅与允许的私有记忆写入。

---

## 4. 缓存命中率优化、压缩治理与思考模型适配

长会话 Personal Bot 的核心成本瓶颈不是单次输出，而是**反复失效的长上下文前缀**与**不必要的后台摘要调用**。相关改造集中在四个点：

1. **Prefix-Safe 注入（`agent/turn_context.py`）**
   - 动态记忆、工作焦点、偏好与教学提示全部拼装在当轮 `plugin_user_context` 中，System Prompt 与历史轮次保持不变，最大化利用云端前缀缓存。
2. **修复 OpenAI-Spec 路由的缓存 TTL 估算（`agent/prompt_cache_clock.py`）**
   - 上游对所有 `openai_spec` 路由统一按 OpenAI 30 分钟读续期估算缓存存活；而 Google AI Ultra（Gemini 4）的隐式前缀缓存窗口约为 **5 分钟**。
   - 改动后，`_rule_openai_spec` 与 `_refresh_openai` 会受 `prompt_caching.route_ttl_ceilings` 约束（默认配置 `google-ai-ultra: '5m'`），使缓存时钟、存活判断和保活策略与真实 TTL 对齐。
3. **后台预压缩低收益节流（`agent/prepared_compaction.py`）**
   - 上游在接近压缩阈值下方 12% 区间即启动后台预压缩。当候选旧窗口本身很小、扣掉摘要文本开销后净回收微乎其微时，频繁预压缩既浪费摘要调用，又打断缓存。
   - 在个人模式下增加三项同时满足的节流条件：
     - 距压缩阈值仍有足够余量（`> 6%` 且 `> 1,000 tokens`）；
     - 候选旧消息窗口很小（`≤ 5%` 且 `≤ 4,000 tokens`）；
     - 乐观净节省低于有效进度门槛（`≤ 4%` 且 `≤ 3,000 tokens`）。
   - 命中节流后缓存 `_DeferredPreparation` 状态快照，避免相同消息列表反复重算规划；一旦继续增长逼近阈值（余量 `≤ 6%`）则自动放行。
4. **压缩参数调优、审批预算修复与可观测性**
   - **更宽呼吸空间的压缩默认值**（`provision.py` / `migrate.py`）：`threshold_tokens: 110000`、`target_ratio: 0.20`、`tail_mode: lean`、`protect_last_n: 10`、`proactive_prune_tokens: 75000`、`proactive_prune_min_result_chars: 4000`、`proactive_prune_min_reclaim_tokens: 8192`、`idle_compact_after_seconds: 360`、`micro_compact: False`、`prepare_ahead: True`。
   - **修复思考模型智能审批空答（`approval/smart.py`）**：将审批裁决的 `max_tokens` 从 `16` 调整为 `_VERDICT_MAX_TOKENS = 512`，给强制思考模型（如 Gemini 4 `thinkingLevel="low"`）留足隐藏推理预算，避免 `finish_reason=length` 空答触发 5 分钟人工审批超时。
   - **脱敏只读运营统计（`personal_pack/assistant/metrics.py`）**：只读解析 `agent.log`，按 Profile 统计 `model_calls`、`cached / inputs_with_cache_report`、`model_p50_s` / `model_p95_s`、预压缩 `splice` / `deferred`、收件箱分流与静默数，不输出任何对话正文或回执原文。

---

## 5. 语言风格、交互降噪与动态教学设计

从用户视角出发，个人助理和开发者调试终端的交互预期截然不同：用户希望**直接接话、能随时打断纠偏、产物可直接点开、平时看不见机器噪音**。

1. **受管基线与角色个性分离（`provision.py` / `migrate.py`）**
   - 在每个 Bot 的 `SOUL.md` 中通过 `<!-- personal-assistant:v1 --> ... <!-- /personal-assistant -->` 维护一段版本化公共交互底线：直接接话、不用“先给结论”等机械标签、日常简短、长任务先用一句话说明要查什么再调工具、完整成品走附件卡。
   - 后续升级交互底线时只替换标记块，保留用户手工打磨的角色职责与个性化内容。
2. **明确的风格裁决优先级**
   - `当轮显式要求 > 本岗位显式偏好 (L3) > 全局显式偏好 (L3) > 本岗位衰减式适应 (L4) > 角色与公共默认`；
   - 风格规则仅约束表达方式，绝不影响审批与安全边界。
3. **去机器感的前端交互增强（`apps/desktop/`）**
   - 默认配置关闭底层工具进度流、思考链暴露与记忆通知（`tool_progress: off`、`show_reasoning: false`、`memory_notifications: off`），开启 `interim_assistant_messages: true`；
   - 前端将底层工具活动映射为简洁的自然语言阶段提示（`simple-progress-copy.ts`，如“正在查阅资料”“正在整理文件”）；
   - 成品文件通过单独一行 `MEDIA: <绝对路径>` 输出，由 `preview-attachment.tsx` 渲染为跨端可预览/下载的文件卡，减少模型输出无法点击的裸路径；
   - 新增划词引用纠偏（`selection-quote.tsx`）、最近 **4 个** Bot Chat 的 LRU 热切缓存（`bot-tile-cap.ts`，兼顾切 Bot 速度与内存/Socket 上限）、适合中文阅读的 `grok-noir` 主题，并修复多代码块之后流式 Mermaid 开围栏被预处理误删的问题（`markdown-preprocess.ts`）。
4. **场景化动态教学引擎（`teaching.py`）**
   - 针对复习/讲题中高频出现的问题（说“我不懂”时反而被缩短成一问一答、脱离原题乱造比喻、把“行懂了再讲一遍”误判为已掌握、把猜测写成“稳考”），按当轮信号注入 ≤ 260 字的针对性约束：教学优先于闲聊简洁要求、对照同一道考场题指认符号与数值来源、停用脱离原题的比喻、按证据判定掌握状态。

---

## 6. 多 Bot 衍生机制与跨 Bot 协同边界

### 6.1 预置专职 Bot 矩阵（`personal_pack/bootstrap_bots.py`）

坚持“一职一 Bot、宁窄勿宽”，预置 1 个总管 + 5 个专职助理（独立 Profile、彩色 Blob 头像、清晰 Review Point 审批边界；初始化默认**不开启**定时提醒，按需启用）：

- `default`（主 Bot · 总管 / Bot 架构师）：生 Bot、团队体检整理、Grok Bot 迁移、跨 Bot 汇总与派办；
- `study-assistant`（学业助理）：Canvas 增量巡检 + 真题推导与考试辅导；
- `offer-tracker`（Offer 跟进官）：求职投递台账、笔面试提醒与复盘；
- `fitness-coach`（运动教练）：训练与饮食打卡、低状态时的低门槛替代方案；
- `mail-butler`（邮件管家）：重要邮件筛查摘要与草稿起草；
- `ai-briefing`（AI 晨间播客）：结合持久化浏览器刷 X / Reddit / GitHub 与视频解读。

### 6.2 统一派生路径与干净的角色复制

打通预置脚本（`bootstrap_bots.py`）、对话生 Bot（`bot-architect` 技能 + `manage_bot.py`）与 WebApp UI 新建/复制（`create-dialog.tsx` / `profile-ops.ts` → `tui_gateway/methods_profiles.py`）三条入口，全部收口到 `personal_pack/assistant/provision.py::create_role()`：

- 在上游 `hermes_cli/profiles.py::create_profile()` 中加入 `prepare_fresh` 原子回调，在 staging 目录一次性完成 `config.yaml`、`SOUL.md`、筛选后技能包与插件初始化后再发布给 Multiplexer，杜绝半成品状态；
- **严格区分“复制岗位”与“克隆身份”**：通过个人入口创建或复制岗位时，仅复用职责定位与技能启停选择，**绝不拷贝源 Bot 的历史聊天、`MEMORY.md`、`USER.md`、私有账本、习得适应习惯或激活态定时任务**；同时保留上游通用 CLI 克隆语义不受影响。
- 提供 `grokbot-migrator` 技能与 `import_grok_bot.py` 支持从旧 Grok Bot 迁入设定与记录。

### 6.3 跨 Bot 协同：总管直接派发任务，私人摘要单独授权

上游允许模型通过 `message_agent` 自主向其他 Bot 发送私信。在单人隐私场景下，这容易导致模型未经用户同意跨岗位搬运私人信息或越权触发操作。

个人模式将两类操作分开：
1. 用户在总管（根档案 `default`）的 Bot Chat 中要求专职 Bot 执行任务时，可通过 `message_agent` 直接投递到本机在用岗位的 Bot Chat，无需事先授权摘要。沿用上游投递、任务回执与结果通知，不把已排队说成已完成。禁止岗位间自主私信、跨机派发和自动回调再派发。派发不开放读取其他 Bot 的聊天、记忆或私人文件。
2. 另由 `personal_pack/assistant/coordination.py` 提供基于 `<root>/personal-data/coordination.sqlite3` 的**单向、显式、7 天过期、可一键撤销**的最小摘要与待办账本：
   - 专职岗位发 `授权总管：<事项>`：经 ≤ 160 字长度、防提示注入、防密钥凭据、防私密文件路径校验后，才向总管暴露该条摘要；
   - 总管发 `汇总我的待办`：只读按来源汇总有效授权摘要；
   - 总管发 `交给 <bot-id>：<事项>`：仅对已获授权且存活的岗位生效，写入目标下次对话可见的背景待办（不自动执行）；
   - 专职岗位随时发 `查看待办` / `完成待办` / `撤销总管授权`（立即收回权限并清空全部摘要与待办）。

---

## 7. 通知降噪、个人中心与单机共享桌面

### 7.1 Cron 分流与个人中心 + PWA Web Push

定时任务全部往 Bot Chat 投递会产生两个副作用：一是“今日无新动态”频繁打扰用户；二是合成消息不断塞入主聊天，抬高 Token 成本并冲淡工作记忆。

- **三路智能分流（`cron/scheduler_delivery.py` → `personal_pack/hub/routing.py`）**：
  1. **静默吞掉**：白名单任务明确返回 `[SILENT]` 或经严格规则确认的“无变化短报”（排除报错、数字比例、链接与不确定措辞），直接记为 `suppressed`；
  2. **路由进收件箱**：白名单任务的普通日常更新写入 `<root>/personal-data/center.sqlite3`（带 30 分钟指纹去重、优先级、静默时段与 Snooze），并由独立守护进程 `hermes-inbox.service` 通过白名单端点发送 **VAPID 加密 Web Push** 到手机/桌面 PWA，**不唤醒 Bot Chat**；
  3. **保守回退主聊**：任何任务失败、包含附件、超长、非白名单，或命中考试/紧急 DDL/出分/异常/风险关键词的内容，以及收件箱不可用时的任何异常，一律 fail-open 回退到原 Bot Chat 通道，确保重要提醒不漏报。
- **慢速交付提醒（`inbox.py`）**：只读扫描 Bot Chat 元数据，当某条耗时 ≥ 30 秒且包含 `MEDIA:` 的回复在未读状态完成时，发一条不含正文内容的“文件已准备好”提示到个人中心。
- **Personal Hub 与反代保活**：WebApp 新增 `/api/personal/*` 与 Personal Hub 弹窗（集中看未读提醒、管理静默时段、管理私有/共享业务台账、管理设备推送订阅）；新增 `manifest.webmanifest` 与 `notification-worker.js` 支持手机 PWA 安装；修复回环地址处于 Caddy/隧道反代后不发送 WebSocket Ping 的问题（`web_server_keepalive.py` / `web_server_lifecycle.py`）。

### 7.2 单机多 Bot 共享云桌面（`HERMES_SHARED_BOT_DESKTOP`）

上游默认为每个 Profile 启动一套独立的 Xvnc/Xfce 桌面与 Chromium。在单台小内存 VPS 上运行 6 个个人 Bot 时，既吃内存，又要求用户在每个 Bot 的浏览器里重复登录 Canvas、X、邮箱。

- 新增显式环境变量开关 `HERMES_SHARED_BOT_DESKTOP=1`（`bots/desktop/runtime.py`、`lease.py`、`tui_gateway/methods_display*.py`、`web_routers/display.py`）：
  - 仅对同一 Hermes root 下的**本地非沙箱 Profile**生效（自动检测并绕开 `sandbox.json` 与非 local 终端策略，不削弱沙箱隔离）；
  - 多 Profile 共享同一套虚拟桌面、持久化 Chromium 登录态和统一的 Lease 抢占/释放广播；
  - 将 Chromium 磁盘缓存上限从 256MB 降至 128MB（`browser/desktop_profile.py`），配合 `deploy/provision-vps.sh` 的 4GB Swap，可在轻量 VPS 上稳定承载多 Bot 运行。

---

## 8. 与上游 Hermes 原生 Bot Mode 的对比

| 维度 | 上游 Hermes 原生 Bot Mode | 本项目个人助理扩展 |
|---|---|---|
| **目标场景** | 通用多 Agent 容器、开发者工作台、多机团队协作 | 单人日常高频使用的多专职私人助理（单机自托管） |
| **记忆机制** | `MEMORY.md` / `USER.md` + `state.db` + LLM 后台 review | 6 层分离记忆（工作记忆 + 断网零 LLM Dreams 含墓碑/回滚 + 显式偏好 + 衰减微适应 + 台账 + 领域索引），后台 review 禁写共享 Skill |
| **缓存与压缩** | OpenAI-spec 固定 30m 估算；12% 带宽直接预压缩；审批 `max_tokens=16` | 支持 `route_ttl_ceilings: 5m` 贴合 Gemini 4；低收益预压缩节流；110k/lean 压缩基线；审批 `max_tokens=512` 适配思考模型 |
| **Bot 派生与复制** | 偏身份克隆（UI 新建/Duplicate 可带源记忆） | 三入口收口 + `prepare_fresh` 原子初始化 + 受管 `SOUL.md`；复制岗位绝不带私有记忆、聊天与定时任务 |
| **跨 Bot 协同** | 自由 `@mention`、群聊、模型自主 `message_agent`、跨机 Relay | 用户对话中的总管可直接向本机岗位派发；摘要/待办另用显式授权、7 天过期、可撤销的账本 |
| **主动通知** | Cron 直接发进 Bot Chat 或只留运行历史 | 三路智能分流（静默 / 收件箱 / 紧急回主聊）+ Personal Hub + VAPID 加密 PWA Web Push |
| **云桌面拓扑** | 1 Profile = 1 套独立 Xvnc + Chromium | 可选 `HERMES_SHARED_BOT_DESKTOP=1` 单主多 Bot 共享桌面、浏览器登录态与 Lease |
| **交互体验** | 偏工程面板，保留工具细节，无专门教学策略 | 隐藏机器噪音、自然语言进度、MEDIA 文件预览卡、划词纠偏、LRU 4 会话热切、`grok-noir` 主题、动态教学引擎 |

---

## 9. 已知边界与工程取舍

本架构并非银弹，设计时明确接受了以下边界与权衡：

1. **确定性规则的召回上限**：`focus.py`、`dreams.py`、`preferences.py` 和 `adaptation.py` 为实现零额外 Token、零幻觉、可测试与断网运行，全部采用显式规则与词汇匹配而非 LLM 语义抽取。代价是对隐晦、非标准口语表达的召回率有限——这里的取舍是**宁可漏收，也不误收污染长期记忆**。
2. **单人单机假设**：`/api/personal/*` 仅对本地 `basic` 登录主人开放，`HERMES_SHARED_BOT_DESKTOP` 与 `coordination.sqlite3` 均假设同一安装目录下所有 Profile 归属同一人。若需要多租户、多用户协作或跨机 Agent 团队，应关闭 `assistant-v1` 直接使用上游原生 Bot Mode。
3. **部分模块带有场景定制**：`course_index.py`、`teaching.py` 与 `personal_pack/skills/pass-all-exam/` 源于真实学业复习场景的迭代沉淀，在其他垂直领域复用时可按需裁剪或替换为对应领域的索引模块。
4. **上游同步维护成本**：核心业务逻辑已尽量收拢在 `personal_pack/` 与 `apps/desktop/src/app/personal-hub/`，但仍在约 65 个上游文件中有定点挂钩与修复（如 `turn_context.py`、`prompt_cache_clock.py`、`prepared_compaction.py`、`approval/smart.py`、`scheduler_delivery.py`、`profiles.py` 等），后续跟进上游版本需要定期 rebase 并跑回归测试验证。
