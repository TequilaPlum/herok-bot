---
name: grokbot-migrator
description: 帮助用户把自己在 xAI Grok Bot 里的各个专属 Bot（人设、长期记忆、课程/投递清单、Routine 规则）无痛搬家到本个人 Agent 系统中。当用户提到“迁移/导入我的 Grok Bot”、“抄我的 Grok Bot 历史记录或记忆”时激活。
---

# Grok Bot 无痛搬家指南

由于 xAI Grok Bot 目前不对外提供读取历史聊天记录的开放 API，最高效、最无损的迁移方式是**「让原 Grok Bot 自述导出 + 本系统一键导入」**，每个 Bot 只需 30 秒：

## 第一步：把下面这段「导出咒语」发给你想搬家的 Grok Bot
（例如发给你的「学业助理」、「offer 跟进官」、「运动教练」等）：

> 请把我之前和你沉淀的全部信息整理成一份标准 Markdown 搬家包，方便我备份：
> 1. **你的角色设定与工作规则**（包括审批边界、沟通风格、常用技能如 pass-all-exam 的具体做法）
> 2. **你的定时主动任务（Routines）**（触发时间、检查内容、推送条件）
> 3. **你记住的关于我的全部长期事实与当前进度**（课程清单/分数/DDL、投递公司与笔面试进度、训练计划、个人偏好等，越完整越好，不要省略具体日期和数字）

## 第二步：把 Grok Bot 回复的 Markdown 直接粘贴发给「主 Bot（大总管）」
并附一句：“帮我导入到 `<对应 Bot 名>`（或新建一个 Bot）”。

## 第三步：主 Bot 自动执行落盘
主 Bot 收到用户粘贴的搬家 Markdown 后：
1. 将内容保存至临时文件 `/tmp/grok_import.md`。
2. 调用脚本自动拆分并写入对应 Profile 的 `SOUL.md`（设定与边界）和长期记忆文件 `memories/MEMORY.md`（事实与当前进度），同时提取其中的定时任务建议：
```bash
python3 ~/.hermes/personal_pack/scripts/import_grok_bot.py \
  --id "<bot_id>" \
  --title "<中文名>" \
  --input /tmp/grok_import.md
```
3. 完成后向用户汇报：已写入哪些设定、沉淀了多少条核心记忆、是否要立即启用里面的定时主动提醒 Routine。
