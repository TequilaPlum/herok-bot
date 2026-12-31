# Hermes Personal 插件

## 两分钟本地体验

在**仓库根目录**运行以下命令。需要 Hermes 开发环境、Node 22.13+ 和 pnpm。首次准备 Python 和前端依赖需要联网，耗时取决于下载速度。

```sh
UV_DEFAULT_INDEX=https://pypi.org/simple scripts/run-in-hermes-env python -m personal_plugin.quickstart --demo
```

打开终端打印的回环地址，用 `owner` 和本次随机密码登录。可以先给助理发消息，再到「收件箱 → 信息源」添加订阅。演示使用真实 Gateway、插件和构建后的网页，模型由仓库自带的本地服务模拟，无需 VPS 或 API Key。模型返回测试回复。访问真实信息源仍需联网，并受平台登录和访问限制影响。

按 Ctrl+C 停止并清理临时档案。追加 `--home <全新空目录>` 可保留演示档案，已有档案不会被接管。演示仅供自己在本机使用，模拟模型支持测试工具指令，请勿向公网开放。

只验证网页、匿名访问限制、密码登录、插件健康和四个平台列表时，运行以下命令。成功后进程自动退出。

```sh
UV_DEFAULT_INDEX=https://pypi.org/simple scripts/run-in-hermes-env python -m personal_plugin.quickstart --smoke
```

## 三层架构

1. 上游 Hermes 负责模型、档案、会话、网关和认证。补丁预算已用 **3/5**，涉及 `approval/smart.py` 的审批输出预算、`cron/scheduler_delivery.py` 的报告分流和 `justfile` 的验收入口。
2. `personal_plugin/` 通过公开 SDK 和 Dashboard API 提供五个子系统。`studio` 创建助理，`memory` 管理共享和私有记忆，`handoff` 交接任务，`connectors` 读取信息源并去重，`proactive` 根据日程和偏好分流通知。
3. `apps/personal-web/` 独立构建。REST、WebSocket 和 Zod 协议校验集中在 `src/hermes-client/`。页面不导入 Desktop，入口和预加载 JS 的 gzip 总量须小于 350 KiB。

## 同步上游与发布

每一到两周在干净的开发分支上按以下四步同步。

1. 运行 `git fetch upstream && git rebase upstream/main`。
2. 逐条复核 [补丁登记表](../patches/manifest.yaml)，删除上游已解决的补丁及对应登记。
3. 在仓库根目录运行 `UV_DEFAULT_INDEX=https://pypi.org/simple just verify-personal`，检查预算、插件、后端、前端和浏览器五项结果。
4. 协议变化优先在 SDK 和 `hermes-client` 适配层处理，重跑全部门禁，全绿后再升级。

发布时从同一版本打包插件目录和 `apps/personal-web/dist/`，记录上游版本并保留上一版回滚包。VPS 只运行一个多档案网关，启用 WebApp 登录和 `hermes-personal`。参考 [Caddyfile.example](../apps/personal-web/deploy/Caddyfile.example) 用 HTTPS 同源托管静态页面并代理 `/api/*`、`/auth/*` 和 WebSocket。上线后检查匿名拒绝、登录、消息往返、信息源权限和错误日志。演示启动器和假模型仅用于本地。

## Dashboard API

REST 前缀为 `/api/plugins/hermes-personal`。沿用 Webapp 登录和档案选择机制，每个档案请求都显式传 `?profile=<slug>`，默认档案名为 `default`。时间传带时区的 ISO 8601，返回统一使用 UTC。列表接口直接返回数组。真实请求和响应断言见 [test_gateway_smoke.py](tests/test_gateway_smoke.py)。

## 岗位与协作

- `GET /studio/presets` 返回模板。`POST /studio/blueprint` 接受 `{prompt, preset_id?}`，预览后用 `POST /studio/bots` 提交 `{blueprint, inherit_model?: false}`。创建后刷新 `GET /studio/bots`。克隆传 `{new_slug, new_display_name?}`，触发器默认停用。
- `POST /handoffs/dispatch` 和 `POST /handoffs/todo` 接受 `{target_bot, goal, known_facts?, artifacts?}`。用 `id` 跟踪回执。前者返回 `queued`，执行方须通过目标档案的 Gateway 创建会话，提交 `context_brief` 并用 `POST /handoffs/{id}/status` 写入 `{status: "running", target_session_id}`，随后写 `completed` 和 `result_summary`、`failed` 和 `error` 或 `needs_approval`。待审批可以重新进入运行态或失败。后者由目标 Bot 下轮自动领取，前端不要再投递。
- `POST /handoffs/{id}/bring-back` 返回脱敏的 `card` 供来源对话展示。`GET /suggestions?conversation_id=...&recent_media=...` 仅读取状态，点击后由客户端发送 `prompt`。

## 记忆与通知

- 新会话自动获得团队名单和协作规则。每轮召回仍由 `turn.before_start` 提供。无需修改既有助理的 `SOUL.md`。
- 每个档案在首次符合条件的原生空闲巡检时开始提炼，后续间隔一小时。正常对话累计三轮且距上次检查满 15 分钟也会后台检查。消息网关的首次巡检时间由宿主决定。
- 提炼读取本档案有变化的 `memories/USER.md`、`memories/MEMORY.md`（每份每次最多 8000 字符，超长部分下次继续）及 Bot Chat 最新 30 条、共至多 10000 字符的增量。脱敏后连同已有记忆交给该档案配置的模型，可能产生模型费用。无新增时仅清理超过 24 小时的旧日程，模型失败时保留游标。共享事实按规范化正文、日程按标题和时间阻止已撤销内容被再次提炼。
- `GET /memory/distill/status` 列出各助理的上次状态、时间、计数和错误类别。记忆页「立即提炼」调用 `POST /memory/distill/run` 检查当前档案。可选请求体 `{"force":true}` 允许在无增量时检查模型，不重放已处理材料。

- 共享事实与日程通过 POST 全量写入，传现有 `id` 可更新。私有记忆回滚传 `{version}`。已遗忘的内容无法通过回滚恢复。
- 团队事件 REST 接受 `target_bots`、`target_tags` 数组。工具参数 `target_bots_or_tags` 支持 Bot 名、`*`、`#tag` 或 `tag:name`。事件流用 `revoked_at` 标识撤回。历史轮次保持原样。
- `GET /proactive/routines` 展示模板和当前档案的实际调度状态。修改时用该行 `bot` 作为请求档案，PATCH 提交 `{enabled?, schedule?}`。检查 `state` 和 `next_run_at` 确认调度器已注册。修改其他档案的任务返回 422。
- `GET /proactive/push/status` 返回 URL-safe Base64 的 `public_key`。注册 Service Worker 后提交浏览器的 `{endpoint, keys: {auth, p256dh}}`。DELETE 传 `{endpoint}`。上线前将共享目录下 `vapid.json` 中的 `subject` 设置为实际联系地址，保留原密钥。推送结果中的 delivered 表示推送服务接受，设备展示需另验。
- `GET /proactive/inbox` 可恢复未忽略的通知。将 `plugin.hermes-personal.urgent` 作为刷新提示，按 `item_id` 或 `event_id` 取回正文。原生 cron 的紧急报告直接进入 Bot Chat，不要重复发送。普通报告和静默处理只在已启用插件的档案生效。
- 单条测试推送使用 `POST /proactive/push/test`。通知权限、Service Worker 与手机系统展示由浏览器端验收。

## 信息源

`fetch_media(url, refresh=False)` 工具和 `POST /connectors/fetch` 共用服务。读取前检查当前助理蓝图的 `allowed_connectors`，空列表允许全部平台。返回正文或字幕、热门评论、原文链接和缓存状态。错误提供 `code`、`detail`、`platform`、`user_action` 和 `retryable`。遇到登录或校验提示时应暂停重试。

| 平台 | 订阅目标示例 |
| --- | --- |
| X | `@handle`、X 或 Twitter 帖子链接 |
| Reddit | `r/MachineLearning`、`r/MachineLearning/.rss`、帖子链接 |
| 哔哩哔哩 | BV 号、数字 UID、空间或视频链接、b23.tv 短链 |
| 抖音 | 用户主页、`@sec_uid`、关键词、视频或 v.douyin.com 分享链接 |

- `GET /connectors/platforms` 列出平台。`GET /connectors/cache` 最多显示当前蓝图允许的 50 条有效记录。多助理共用 `personal-data/media_cache.sqlite3`，内容脱敏后保存 24 小时，主动刷新传 `refresh: true`。
- `GET /connectors/subscriptions` 列出当前助理的订阅。POST 同一路径传 `{platform, target, label?, tags?, enabled?}`，相同目标更新已有订阅。删除用 `DELETE /connectors/subscriptions/{id}`。
- 点击「检查更新」调用 `POST /connectors/subscriptions/poll`。返回检查数、新增数、分流统计和逐项错误。默认不启动定时轮询。订阅读取最新一批内容，按订阅和内容哈希去重，匹配未来 48 小时内日程的信号可进入紧急提醒。登录过期会在信息源和健康灯中提示。
- 接入自有提供方时可向连接器传 `http_get(url)` 返回平台 JSON 或未自动跟随重定向的 HTTP 响应，给视频连接器传 `transcript_fn(canonical_url)` 返回转写文本。默认只访问公开接口，不自动读取共享浏览器 Cookie 或启动付费 ASR。平台拒绝匿名访问时需要另行接入获准的会话提供方。列表可能只有摘要，查看详情时可勾选「跳过缓存」。

## 离线验收

沿用仓库隔离环境。执行 `UV_DEFAULT_INDEX=https://pypi.org/simple scripts/run-in-hermes-env python scripts/verify_personal.py`。上游 cron 回归执行 `UV_DEFAULT_INDEX=https://pypi.org/simple scripts/run_tests.sh tests/cron/`。启用了 macOS 系统代理时，可在后一条命令末尾加 `-- -p personal_plugin.tests.loopback`，仅让上游模拟域名留在回环测试服务器。
