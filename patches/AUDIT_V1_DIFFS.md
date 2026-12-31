# Hermes Personal v1 差异审计

v1 从 `2d3650fb62` 演进至 `main@33d6adbefe`。审计期间 `upstream/main` 从 `32b4a88269` 前进 6 个提交至 `63f1117c17`，当前分支已快进，表中涉及的上游文件均未变化。下表行号分别取自 v1 和上游两个终点，指向表中同名文件，移动或新增时另注。可用 `git show <ref>:<path> | nl -ba` 复核。

```sh
git diff --stat 2d3650fb62..main -- ':!apps/desktop/*' ':!personal_pack/*' ':!tests/*' ':!*.md'
```

共 35 个文件，含 23 个修改的 Python 文件、2 个新增的 Python 文件、1 个忽略清单和 9 个新增的部署文件。上游没有 `deploy/` 及 `tui_gateway/builds/` 这两组路径。表中“迁移”指职责归属，尚未完成的功能标明阶段。“Layer 2 patch”分为已应用和候选，只有已应用项计入 [manifest.yaml](manifest.yaml)。默认只修改审批预算和 just 入口。

## 上游与插件的分工

| 文件 | v1 行号与行为 | 上游行号与现状 | 处置 |
|---|---|---|---|
| `.gitignore` | 363–378 忽略本地部署配置、任务和个人材料，放行示例和锁文件 | 17–24 仅覆盖常见环境文件，266 忽略插件数据。旧部署文件没有等价保护 | migrated to personal_plugin。运行数据放到工作树外。门禁仅豁免清单列出的未跟踪路径，**不阻止 Git 暂存**，禁止整树暂存 |
| `agent/background_review.py` | 1263–1272、1330–1342 只读技能，自动复盘禁用 skill_manage | 1244–1265、1413–1452 支持跳过技能，显式 /refine 不触发 | migrated to personal_plugin。本期已接 review.before_start，启用插件的档案即生效 |
| `agent/prepared_compaction.py` | 71–81、142–158、312–403、423–441、557、668–776 按余量与预估节省量推迟小窗口摘要，复用判定 | `agent/compaction/modes/prepared.py` 484–495、844–900、906–936 已有不缩短检查、阈值带、冷却和并发槽。没有 v1 的个人收益阈值 | dropped (covered upstream)。只保留通用压缩保护，不承诺等价调用量或费用 |
| `agent/prompt_cache_clock.py` | 212–260、540 将 OpenAI 类读缓存的默认期限和续期下限压到更短的路由上限 | 217–242、255–256、575–587 传入 ceiling，但只有 Anthropic 分支使用。5m 输入实测返回 30m，t=1 续期到 1801 | Layer 2 patch 候选，未应用。上游刻意采用 30m 假设，先测目标路由实际命中再决定 |
| `agent/turn_context.py` | 1032–1091、1485–1487、1506–1510 保存压缩前 24 条历史和稳定 ID，筛真人消息并拼个人提示 | 1090–1159、1720–1735、1774、1829–1856 已有当轮上下文。见 `hermes_sdk/hooks.py` 551–562 与 `hermes_sdk/snapshots.py` 100–119 | migrated to personal_plugin。Phase 2 用 AddContext。TurnInput 未声明机器消息类型、稳定 conversation_id 或压缩前历史保证，不能假定完全等价 |
| `approval/smart.py` | 35–39、162–163、207 将判定预算从 16 提到 512 | 171–182 保留用户推理选择，245 仍限 16，251–267 空答升级人工 | Layer 2 patch 已应用。只变更预算与说明，超时、判词解析和空答处理不变 |
| `cron/scheduler_delivery.py` | 809、822–823、832–842 简化回执逻辑，在无回执的正常报告投递前尝试收件箱，异常回主聊 | 788–865、1929–1941 直接读回执、找 owner、交付或停放。没有 SDK 分流点 | Layer 2 patch 候选。Phase 2 若要求接管既有 bot-chat 目标，见下文。当前没有分流消费者，未插入空钩子 |
| `gateway/run_api.py` | 326 由 public_url 和鉴权计算 proxied | 309–327 计算受信主机及鉴权，未转发 proxied | migrated to personal_plugin。连接保活交由配套 personal-web 客户端，不改监听器 |
| `hermes_cli/dashboard_auth/middleware.py` | 54–58 公开 PWA manifest | 62–69 公开图标、通知 worker，未包含 manifest | migrated to personal_plugin。Phase 3 由独立静态站提供 manifest，不放宽 API 鉴权 |
| `hermes_cli/profiles.py` | 17、1345、1417–1418 新建档案发布前调用 prepare_fresh | 1330–1346、1378–1398 已支持 soul，先 publish_staging 再通知记忆提供者 | migrated to personal_plugin。Phase 2 蓝图用原生创建参数，不能用发布后通知承诺原子初始化 |
| `hermes_cli/web_server.py` | 841、892 从 personal_pack 直接导入并包含路由 | 532–555、887–899、1007 发现并挂载插件，按请求检查启用状态 | migrated to personal_plugin。本期通过 dashboard 后端挂载 health |
| `hermes_cli/web_server_keepalive.py` | 8–9、70–80 允许代理后的 loopback 发 ping | 94–126 回环始终关闭，非回环默认 20/20，预算允许时两次超时才断开。309–368 另有写阻塞保护 | migrated to personal_plugin。Phase 3 客户端做应用层 ping 和恢复，代理后的回环仍有空闲断线风险 |
| `hermes_cli/web_server_lifecycle.py` | 633、643–644、667 转发 proxied | 664–700 构建监听器，仅按 host 和 dash_cfg 选择 ping | migrated to personal_plugin。同上，客户端负责断线恢复 |
| `hermes_cli/web_server_static_assets.py` | 19–23 把 webmanifest 纳入静态白名单，缺失时返回 404 | 35、48 未列出 manifest | migrated to personal_plugin。Phase 3 静态站提供精确路径和 404 |
| `tools/message_agent_tool.py` | 196–204 在任何传输前整批校验并锁定本地目标 ID | 165–208 校验 Bot Chat、名册、数量、消息长度和链路，缺少个人准入 | migrated to personal_plugin。Phase 2 在 tool_request 改写、before_call 拦截，保留原生权限与取消语义 |
| `tui_gateway/builds/__init__.py` | 1 构建队列包 | 无此包，入口在 `tui_gateway/session_registry.py` 228–247 | dropped (covered upstream)。沿用上游构建生命周期 |
| `tui_gateway/builds/scheduler.py` | 14–106 票据、优先级、预热预留、取消和公平性 | 无此文件，`tui_gateway/session_registry.py` 240–256、329–333 单会话锁和独立线程，无四槽队列 | dropped (covered upstream)。只复用按需构建，Phase 3 单活跃视图避免批量预热。未证明多客户端过载保护等价 |
| `tui_gateway/methods_profiles.py` | 333–339 personal_role 分支转专用创建逻辑 | 335–373 原生 profiles.create 支持 soul、模型、凭据选项，clone_from 可能隐含复制配置 | migrated to personal_plugin。Phase 2 使用新建路径，明确 share_auth、mirror_credentials，避免 clone_all |
| `tui_gateway/session_lifecycle.py` | 708–713 关闭前取消排队构建并唤醒等待者 | 723–749 标记 closing、等待运行线程并清理，没有待取消的票据队列 | dropped (covered upstream)。不移植队列时无对应取消对象 |
| `tui_gateway/session_registry.py` | 7–22、243–349、587–593、693 四槽队列、提优、代际校验、上下文传递和唤醒 | 80–101、240–267、286–301、323–333、611–621、656–716 有档案绑定、孤儿清理、延迟启动和历史加载，仍使用线程与定时器 | dropped (covered upstream)。保留原生会话管理，队列优先级和替换竞态保护并未逐项移入上游 |

## 可选组 shared-bot-desktop

上游 Python 搜索不到 `HERMES_SHARED_BOT_DESKTOP`。将下列六个文件的原始差异通过管道交给 `git apply --check -`，在 `hermes_cli/web_routers/display.py:127` 失败。上游已将沙箱拨号移到独立作用域。六文件是 v1 触点数，不是当前最小可用补丁数。此组不进默认清单，未启动桌面、浏览器或容器。将来只在单一所有者的本地档案间评估，必须同时验证沙箱隔离、租约互斥、释放及事件去重。

| 文件 | v1 | 上游 | 处置 |
|---|---|---|---|
| `bots/desktop/lease.py` | 78–80 按共享主目录寻租约 | 75–79 按 profile_key 定位 | deferred optional patch (shared-bot-desktop) |
| `bots/desktop/runtime.py` | 9–10、34、77–109、854 开关与本地策略校验，归一状态和启动目录 | 76–77、825 使用当前档案 | deferred optional patch (shared-bot-desktop) |
| `browser/desktop_profile.py` | 20、83–94 限 128 MiB 缓存、渲染进程和堆，减少后台联网 | 20、31、85–95 默认 256 MiB，无该组参数。资源调优可独立评估 | deferred optional patch (shared-bot-desktop) |
| `hermes_cli/web_routers/display.py` | 130、151–195、266–267 统一 RFB、租约身份、活动时间和关闭释放 | 117–139、159–200、271–272 按档案拨号和校验租约 | deferred optional patch (shared-bot-desktop) |
| `tui_gateway/methods_display.py` | 42–57 按桌面别名广播并标记 epoch | 42–45 只发当前 profile_key | deferred optional patch (shared-bot-desktop) |
| `tui_gateway/methods_display_watch.py` | 89、119–125、139、156–159 按共享目录巡检、去重和追踪租约 | 87–89、119–134、158–163 逐档案监听并记录本地改变 | deferred optional patch (shared-bot-desktop) |

## v1 新增部署文件

以下路径全部在上游树中缺失，因此没有上游同名行号。归类表示迁移到独立产品的运维范围，任何部署动作都不放进插件加载流程。本期没有部署、启停服务或读取实际部署凭据。

| 文件 | v1 | 上游及后续责任 | 处置 |
|---|---|---|---|
| `deploy/.env.vps.example` | 1–6 目标与主机名校验模板 | 无。后续模板与真实配置分离 | migrated to personal_plugin |
| `deploy/enable-https.sh` | 26–84 写代理、TLS 和静态路由并重启服务 | 无。Phase 3 按现有代理配置同源路由 | migrated to personal_plugin |
| `deploy/hermes-inbox.service` | 1–24 持久推送进程，入口 11 | 无。Phase 2 设计投递进程与健康报告 | migrated to personal_plugin |
| `deploy/hermes-personal-review.service` | 1–19，17–19 顺序执行梦境、课程索引与复盘 | 无。单独评估离线工作，避免与自动复盘重复 | migrated to personal_plugin |
| `deploy/hermes-personal-review.timer` | 1–10，第 5 行每小时第 17 分触发 | 无。由计划任务管理，安装插件不激活定时任务 | migrated to personal_plugin |
| `deploy/install-inbox.sh` | 10–34 安装依赖、生成推送密钥并注册服务 | 无。部署时处理密钥与服务，不在导入时写状态 | migrated to personal_plugin |
| `deploy/provision-vps.sh` | 11–61、82–92 交换空间、系统依赖、Python 环境与服务 | 无。使用上游 PM，禁止照搬旧环境命令 | migrated to personal_plugin |
| `deploy/sync-vps.sh` | 20–69、96–128 校验目标、构建、分步同步或全量发布、重启与探活 | 无。Phase 3 分离静态资源和插件版本，另验业务路径 | migrated to personal_plugin |
| `deploy/target.sh` | 3–28 读取目标并组装 SSH 连接 | 无。部署时独立校验目标，禁止携带本地密钥进入仓库 | migrated to personal_plugin |

## 验证记录与下一阶段约束

### SDK 与 WebServer 分开加载

- `hermes_sdk/__init__.py:73` 声明 `0.1.0-beta`。`hermes_sdk/plugin.py:500–511` 的 `http_route` 使用 API Server 上的 `/plugins/<id><path>` 路径和 API Key。WebServer 入口为 `hermes_cli/web_server.py:1007`，发现、来源检查与挂载见 `hermes_cli/web_server_dashboard.py:1355–1383,1476–1539`。项目插件不能导入 Python API。用户插件需要安装到临时 `$HERMES_HOME/plugins/hermes-personal` 并写入 `plugins.enabled`。`personal_plugin.install_dev.install_dev(parent)` 每次新建目录，返回新 home，不修改已有档案。
- `dashboard/manifest.json` 的 `api` 指向 `plugin_api.py`。在 `dashboard_backend` 和 `router` 中选前者，按请求读取档案服务，见 `hermes_cli/plugin_events.py:83–91,138–150`。健康接口校验实际服务可用，返回的五个子系统名仅代表预留模块。独立调用真实的复盘 Hook 验证另一路 SDK 激活，避免只测 HTTP。
- `hermes_cli/plugin_validate.py:739–744,798–846` 校验声明及运行时注册。`hermes_cli/plugin_sdk/admission.py:179–207` 对独立 dashboard 代码有例外，仍要检查 `hermes_cli/plugin_validate_private_imports.py:400–406` 的私有引用警告。实跑 `hermes plugins validate personal_plugin --require-sdk` 通过 16 项，零警告。负例在临时 dashboard 引入私有模块，门禁按预期失败。生产代码只依赖 SDK、FastAPI 和标准库，宿主内部探针仅在测试目录。
- Phase 2 创建 Bot 时，`hermes_sdk/services.py:110–114,1490–1497` 只能取得当前档案和名称等信息。评估 `hermes_cli/web_routers/profiles.py:1259` 原生新建路径和 `profiles.create` 的 `soul` 参数。发布后的记忆提供者回调无法承担发布前的初始化。

### 复盘、跨 Bot 消息和 Cron

`personal_plugin/tests/test_dispatch_contract.py` 在临时档案启用另一个只记录事件的 SDK 插件。结果如下。

| 实测入口 | 观察结果 | 边界 |
|---|---|---|
| `agent/background_review.py:1244–1265,1413–1475` | 真实 AIAgent 复盘分支由本地 fake provider 发起 read_file，读到临时文件内容并回传模型，依次记录 request 和 execute | `hermes_sdk/hooks.py:441–449` 的 SkipSkills 足以跳过自动技能复盘。合并复盘保留记忆，显式 /refine 绕过该策略。钩子出错时上游继续执行，不可当成强制隔离 |
| `agent/tool_executor.py:634–689,742–749,796–823,1799` | 顺序调度内联 message_agent，同样记录 request 和 execute，随后原生处理器因无 Bot Chat 拒绝，没有外发 | `hermes_cli/middleware.py:175–199` 在策略前允许调整请求，策略后执行层不能改参数。直接调用 `agent/inline_tool_executors.py:390–399` 下游 Python 函数不保证触发中间件 |
| `cron/scheduler_delivery.py:1929–1941,788–865` | 调用真实 _deliver_to_bot_chat，只替换 owner 查找和最终传输，收到 settled 回执，观察文件无新增事件 | `hermes_sdk/services.py:940–1050` 只管理本插件创建的任务并提供预览，`hermes_sdk/hooks.py:344–363` 处理入站消息，均没有既有 bot-chat 目标投递前的改道能力 |

既有目标的 Cron 改道归入 **Layer 2 候选**。Phase 2 有实际收件箱消费者后，在上游 839–841 行无回执分支、查找 owner 前评估通用接口。只处理正常报告，保留失败通知、去重键、持久回执、停放与重试。未接管时沿原路径交付，接管结果不明时不能再次投递。当前不引入无人消费的 Hook，也不让核心导入个人插件。

### Smart 审批

`personal_plugin/tests/test_smart_approval.py` 使用真实审批逻辑和模拟模型响应。假定强制推理先用 128 token，修改前 16 token 返回空内容和 length，期望 deny 的断言实际得到 escalate。上限改为 512 后可读到 DENY，空答案仍 escalate。保留用户的推理选择、默认关闭推理、超时与严格解析。提高的是每次审批可能消耗的上限，不能保证任意模型都够用。未调用付费模型。

### 独立前端的登录与重连

`personal_plugin/tests/test_gateway_smoke.py` 在回环地址以 Uvicorn 运行真实 WebServer ASGI 应用和 TUI WS 路由，开启登录要求，关闭完整服务生命周期，未启动生产守护进程。

1. 健康接口匿名返回 401，预配置会话令牌的 Bearer 请求返回 200。用 `POST /auth/password-login` 提交 basic 提供者和用户名、密码后，Cookie 请求也返回 200。Basic 插件的登录是 JSON 表单。见 `plugins/dashboard_auth/basic/__init__.py:384–445`、`plugins/dashboard_auth/session_token/__init__.py:68–97`、`hermes_cli/dashboard_auth/routes.py:629–665,748–763`。无登录要求的本机令牌检查另见 `hermes_cli/web_server.py:320–333,532–595`。
2. 前端应与 API 同源，每次连接前调用 `POST /api/webapp/socket-ticket?socket=gateway`。指定档案时加 profile。票据单用、30 秒有效、禁止缓存，见 `hermes_cli/web_routers/webapp.py:157–173,220–236,371–404`。连接 `/api/ws`，子协议依次传 `hermes-gateway-v1` 与 `hermes-gateway-ticket.<ticket>`。原生客户端预配置令牌方式单独验证通过，浏览器不应把长期令牌写进 URL。
3. 连续两次取新票、建连、收到 gateway.ready 并调用 gateway.ping 均成功。两次复用旧票均在升级前得到 HTTP 403。鉴权和来源检查见 `hermes_cli/web_server_chat.py:206–232,274–341,391–433`、`hermes_cli/web_routers/chat_ws.py:103–117,669–700,719–751`，就绪和心跳见 `tui_gateway/ws.py:1212–1215,1262–1265`。
4. `hermes_cli/web_server_keepalive.py:94–126` 在回环监听时关闭协议层心跳，反向代理后仍然如此。客户端切回前台或网络恢复时应探活，超时后退避、取新票、等就绪、恢复会话并核对消息，避免重发。取票 401 回登录。未实测反向代理、手机锁屏唤醒或浏览器自动重连，需在 Phase 3 补验。

计划第 7 节还提及 X、抖音连接器。当前没有外部登录或采集测试。后续连接器需区分登录过期、访问受限、网络故障和正常空结果，提供用户可见的处理方式。

### 重跑

运行 `just verify-personal` 或 `scripts/run-in-hermes-env python scripts/verify_personal.py`。可加 `--json` 与可重复的 `--step budget|plugin|tests|smoke|frontend`。tests 已含 smoke。预算检查已跟踪差异和未忽略的新文件，登记缺项、过期、超额均失败。上游前进而本地尚未同步时曾拦下 67/5，快进后为 2/5。独立前端尚未建立时明确跳过，存在 package.json 后依次运行 typecheck、lint、boundary、build。
