# Hermes Bot（个人助理版）

[English](README.md) | **中文** | [详细架构设计说明](PERSONAL_ARCHITECTURE.md)

[![Built on Hermes Agent](https://img.shields.io/badge/Built%20on-NousResearch%2Fhermes--agent-6366f1?style=flat-square)](https://github.com/NousResearch/hermes-agent)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e?style=flat-square)](LICENSE)

基于 [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) 构建的自托管多专职个人助理系统。

上游 Hermes 已经提供了成熟的多 Profile Agent 运行时、永久 Bot Chat 与桌面/Web 工作台。**Hermes Bot（个人助理版）** 在其之上增加了一层 **opt-in 个人助理扩展层**——把 **Grok Bot** 一类产品所验证的“一职一 Bot + 移动端轻量交互 + 主动提醒”日常体验，与**完全本地化的数据主权、严格的 Prompt Cache 成本控制和断网零 LLM 确定性记忆治理**结合在一起。

> **准入边界说明**：所有个人助理行为均通过 `<HERMES_HOME>/personal-data/assistant-v1` 显式开启；未开启时完全保持上游原生 Hermes 行为。

---

## 为什么要在官方原生 Bot Mode 之上再做一层？

上游官方 Bot Mode 的定位是面向开发者的通用多 Agent 容器（官方定义：*"a UI over profiles... no background daemons, no extra storage"*）。但在单人日常高频使用场景（学业复习、求职跟进、运动打卡、邮件筛查、每日资讯）下，实测暴露出六类核心工程痛点：

1. **长对话插话/压缩后易丢主线**：中途顺便查个事务或触发压缩后容易忘掉当前步骤，且模型常把“自己示范过”误当成“用户已掌握”。
2. **单一 `MEMORY.md` 长期膨胀且易污染**：过期 DDL 不归档、被纠正的旧事实反复出现、删掉的记忆被再次提取复活；后台 review 若能改写共享 Skill，会把私人习惯泄漏给其他岗位。
3. **缓存估算与预压缩策略浪费 Token**：非 OpenAI 路由（如约 5 分钟隐式缓存窗口）沿用 30 分钟估算导致命中判断失真；旧消息窗口很小时盲目预压缩反而白花摘要调用并击穿缓存。
4. **强制思考模型在智能审批下卡死超时**：上游 `approval/smart.py` 将裁决限制为 `max_tokens=16`，思考模型会把预算耗尽在隐藏推理中并返回空答，导致常规读操作升级为人工审批超时。
5. **复制角色带出私有记忆**：直接克隆 Profile 会把源 Bot 的 `MEMORY.md` / `USER.md` 一并拷走，不符合“复用岗位结构但隔离隐私”的预期。
6. **自托管成本与手机端日常体验落差**：单机为 6 个 Bot 各自起 Xvnc + Chromium 极吃内存且需反复登录；定时任务直接往主聊天刷屏，既打断上下文又缺少类似 Grok Bot 的手机端集中通知与锁屏推送体验。

---

## 与官方原生 Bot Mode、Grok Bot 的对比

| 维度 | 上游官方 Hermes Bot Mode | Grok Bot | Hermes Bot（个人助理版） |
|---|---|---|---|
| **核心定位** | 通用多 Agent 工程容器、多机协作 | 闭源云端个人专职 Bot | **单人日常多专职私人助理，完整自托管** |
| **记忆与治理** | `MEMORY.md` / `USER.md` + `state.db` + LLM 后台 review | 云端黑盒托管 | **6 层确定性分离记忆**：抗压缩/抗插话工作焦点 + 断网零 LLM 分层 Dreams（32 版本回滚 + 遗忘墓碑）+ 显式偏好 + 衰减微适应 + 结构化台账 |
| **缓存与成本控制** | 默认 30m OpenAI TTL 估算；12% 带宽直接预压缩；审批 `max_tokens=16` | 官方订阅制 | **Prefix-Safe 当轮注入**、支持每路由 `route_ttl_ceilings`（如 `5m`）、低收益预压缩节流、审批预算 `max_tokens=512` 适配思考模型 |
| **角色派生与隐私** | Profile 克隆会带出源记忆与状态 | 引导式生 Bot | CLI / 对话 / UI 三入口收口到原子 `create_role()`；**复制岗位绝不拷走聊天记录、`MEMORY.md`、`USER.md` 或激活态定时任务** |
| **主动提醒与手机端** | Cron 直接发进主聊天 | 原生 App 推送 | **三路智能分流**（无变化静默吞掉 / 个人中心 + VAPID 加密 PWA Web Push 支持静默时段与 Snooze / 紧急异常保守回主聊） |
| **云端桌面与浏览器** | 1 Profile = 1 套独立 Xvnc + Chromium | 云端沙箱 | 可选 `HERMES_SHARED_BOT_DESKTOP=1`，本地非沙箱多 Bot 共享单套持久化桌面与浏览器登录态，轻量 VPS 即可承载 |
| **日常交互体验** | 偏开发者调试面板，暴露工具细节 | 极简移动端对话体验 | 去机器噪音（自然语言进度提示、`MEDIA:` 交互文件卡、划词引用纠偏、最近 4 会话 LRU 热切、Grok Noir 主题、同站手机 PWA） |
| **数据主权与模型** | 本地开源、模型无关 | 闭源、厂商绑定 | **100% 本地 SQLite 与文件存储、MIT 开源、模型无关** |

---

## 核心工程亮点

1. **6 层确定性记忆与断网零 LLM 做梦引擎（`personal_pack/assistant/`）**
   - **L0 原生基座**：System Prompt 固定前缀；个人模式下后台 review 显式移除 `skill_manage` 写入权限，保护共享技能只读。
   - **L1 会话工作焦点（`focus.py`）**：压缩前先抓 24 条历史快照，跨会话轮换稳定保存；遇到旁路查询自动挂起主线（`interrupted`）；严格区分 `taught / attempted / mastered` 证据状态。
   - **L2 分层长期记忆（`dreams.py` / `dream_layers/`）**：每小时在断网沙箱（`PrivateNetwork=yes`）中零 LLM 增量扫描 `state.db`，区分永久事实（P1）与时效任务/DDL（P2），自动归档过期项与裁决冲突，保留 32 版本回滚并写入**遗忘墓碑（`tombstones`）**防止已删记忆复活。
   - **L3 显式偏好 & L4 衰减式适应（`preferences.py` / `adaptation.py`）**：仅在明确说“以后/默认”时持久化偏好；对口头反馈仅存 8 种枚举码（不存原话），2 次强化晋升、7~14 天自动衰减归零。
   - **L5 结构化台账与领域索引（`hub/records.py` / `course_index.py`）**：按需注入，不污染主提示词。
2. **缓存命中、压缩与并发调度优化**
   - [`agent/turn_context.py`](agent/turn_context.py)：Prefix-Safe 当轮注入，绝不改写历史或中途重拼 System Prompt；
   - [`agent/prompt_cache_clock.py`](agent/prompt_cache_clock.py)：按路由配置 `route_ttl_ceilings` 校准真实缓存 TTL；
   - [`agent/prepared_compaction.py`](agent/prepared_compaction.py)：旧窗口过小、净回收低于门槛时节流延迟预压缩；
   - [`approval/smart.py`](approval/smart.py)：将审批裁决预算提升至 `512` tokens，彻底解决强制思考模型空答卡死；
   - [`tui_gateway/builds/scheduler.py`](tui_gateway/builds/scheduler.py)：交互需求优先 + 预热槽位隔离 + 突发防饿死构建队列。
3. **媲美 Grok Bot 的日常交互与手机 PWA（`apps/desktop/`）**
   - 简化 Bot 通讯录侧栏、手机单屏导航与长按快捷操作、最近 4 个 Bot Chat LRU 热切缓存、划词引用纠偏、`MEDIA:` 文件预览卡、自然语言阶段提示与 `grok-noir` 阅读主题；
   - **个人中心（Personal Hub）+ 端到端加密 Web Push**：集中管理未读提醒、静默时段、Snooze、私有/共享台账，采用 VAPID + `aes128gcm` 加密推送到桌面与手机 PWA（推送负载不含对话正文）。
4. **可控的跨 Bot 协同与一键迁移**
   - 预置总管 + 5 类专职助理模板，并内置 `grokbot-migrator` 技能辅助从旧 Grok Bot 无痛迁入设定与记忆；
   - 总管在用户对话中可直接派发任务给本机专职岗位，而跨 Bot 摘要与待办通过 [`coordination.py`](personal_pack/assistant/coordination.py) 实施 7 天过期、一键可撤销的显式授权账本。

---

## 快速开始

### 1. 本地初始化个人助理矩阵

按上游方式安装环境（`source ./activate` 或 `uv`）后，执行初始化脚本（默认不开启定时提醒，按需启用）：

```bash
python3 personal_pack/bootstrap_bots.py \
  --hermes-home ~/.hermes \
  --provider openrouter \
  --model your-preferred-model \
  --auth-user admin \
  --auth-password "choose-a-strong-password"
```

### 2. 单机 VPS 自托管部署（`deploy/`）

```bash
# 1. 复制并填写你的 VPS 连接配置（已在 .gitignore 中忽略，不会入库）
cp deploy/.env.vps.example deploy/.env.vps

# 2. 在 VPS 上执行一次性环境初始化（4GB Swap + Xvnc/Chromium + Caddy + systemd）
bash /opt/hermes-bot/deploy/provision-vps.sh

# 3. 本地构建前端并同步发布到 VPS
./deploy/sync-vps.sh

# 4. 为你的域名开启自动 HTTPS 与 PWA 推送
./deploy/enable-https.sh agent.yourdomain.com
```

### 3. 运行回归测试

```bash
./scripts/run_tests.sh \
  personal_pack/assistant \
  personal_pack/hub \
  tests/agent/test_personal_preparation.py \
  tests/tui_gateway/test_build_scheduler.py
```

---

## 已知边界与工程取舍

- **宁漏勿错的确定性规则**：记忆抽取与适应模块坚持零额外 LLM、断网可测，对隐晦口语表达召回有限，换取零额外费用与零幻觉污染。
- **单人单机假设**：`/api/personal/*`、`HERMES_SHARED_BOT_DESKTOP` 与跨 Bot 授权账本均默认同一安装目录下所有 Profile 归属同一主人；若需多租户协作，移除 `personal-data/assistant-v1` 即可回到上游原生模式。
- **场景模块可裁剪**：`course_index.py`、`teaching.py` 与 `pass-all-exam` 源于真实学业复习场景沉淀，可根据你的个人领域替换或裁剪。

更多架构设计细节与表结构请阅读 [PERSONAL_ARCHITECTURE.md](PERSONAL_ARCHITECTURE.md)。

---

## 上游致谢与协议说明

本项目基于 [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) 构建，沿用 **MIT License**（详见 [LICENSE](LICENSE)）。

遵循上游 `LICENSE` 中的 **Third-Party Credentials and Fork Notice**：任何开源衍生或再分发版本须自行配置第三方 OAuth 凭据，不得复用 Nous Research 注册的 Google Cloud OAuth Client ID。
