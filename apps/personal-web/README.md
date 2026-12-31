# Hermes 私人助理

## 两分钟本地体验

在**仓库根目录**运行以下命令。需要 Hermes 开发环境、Node 22.13+ 和 pnpm。首次准备 Python 和前端依赖需要联网，耗时取决于下载速度。

```sh
UV_DEFAULT_INDEX=https://pypi.org/simple scripts/run-in-hermes-env python -m personal_plugin.quickstart --demo
```

打开终端打印的回环地址，用 `owner` 和本次随机密码登录。可以先给助理发消息，再到「连接应用 → 自媒体信息源 → 管理」添加订阅。演示使用真实 Gateway、插件和构建后的网页，模型由仓库自带的本地服务模拟，无需 VPS 或 API Key。模型返回测试回复。访问真实信息源仍需联网，并受平台登录和访问限制影响。

按 Ctrl+C 停止并清理临时档案。追加 `--home <全新空目录>` 可保留演示档案，已有档案不会被接管。演示仅供自己在本机使用，模拟模型支持测试工具指令，请勿向公网开放。

只验证网页、匿名访问限制、密码登录、插件健康和四个平台列表时，运行以下命令。成功后进程自动退出。

```sh
UV_DEFAULT_INDEX=https://pypi.org/simple scripts/run-in-hermes-env python -m personal_plugin.quickstart --smoke
```

## 对话和详情

在手机上点列表中的助理进入对话，点左上角返回。点对话顶部的助理名称打开详情。「动态」可以调整当前助理的例行任务，查看 Bot 电脑状态。桌面预览只在网关已安装并运行桌面时提供，有人接管时暂停。「记忆」管理共享事实、日程、团队动态和私有记忆。「资料库」按需读取会话中的文件和允许访问的信息源缓存。

列表底部可进入设置、连接应用和收件箱。外观和发送快捷键保存在当前浏览器。官方连接器取决于网关配置和账户状态。演示环境没有官方连接器时，仍可使用自媒体信息源。

## 自媒体信息源

粘贴帖子或视频链接可以查看正文、热门评论和缓存标识。「添加订阅」支持 X 用户名、Reddit 社区、哔哩哔哩 BV 号或 UID、抖音用户或关键词。标签可用逗号分隔。点击「检查更新」仅检查当前助理，重复内容不会重复提醒。若出现登录或校验提示，请检查信息源服务的会话接入。详见[连接器说明](../../personal_plugin/README.md#信息源)。

## 三层架构

1. 上游 Hermes 负责模型、档案、会话、网关和认证。补丁预算已用 **3/5**，涉及 `approval/smart.py` 的审批输出预算、`cron/scheduler_delivery.py` 的报告分流和 `justfile` 的验收入口。
2. `personal_plugin/` 通过公开 SDK 和 Dashboard API 提供五个子系统。`studio` 创建助理，`memory` 管理共享和私有记忆，`handoff` 交接任务，`connectors` 读取信息源并去重，`proactive` 根据日程和偏好分流通知。
3. `apps/personal-web/` 独立构建。REST、WebSocket 和 Zod 协议校验集中在 `src/hermes-client/`。页面不导入 Desktop，入口和预加载 JS 的 gzip 总量须小于 350 KiB。

## 同步上游与发布

每一到两周在干净的开发分支上按以下四步同步。

1. 运行 `git fetch upstream && git rebase upstream/main`。
2. 逐条复核 [补丁登记表](../../patches/manifest.yaml)，删除上游已解决的补丁及对应登记。
3. 在仓库根目录运行 `UV_DEFAULT_INDEX=https://pypi.org/simple just verify-personal`，检查预算、插件、后端、前端和浏览器五项结果。
4. 协议变化优先在 SDK 和 `hermes-client` 适配层处理，重跑全部门禁，全绿后再升级。

发布时从同一版本打包插件目录和 `apps/personal-web/dist/`，记录上游版本并保留上一版回滚包。VPS 只运行一个多档案网关，启用 WebApp 登录和 `hermes-personal`。参考 [Caddyfile.example](deploy/Caddyfile.example) 用 HTTPS 同源托管静态页面并代理 `/api/*`、`/auth/*` 和 WebSocket。上线后检查匿名拒绝、登录、消息往返、信息源权限和错误日志。演示启动器和假模型仅用于本地。

## 前端开发

在本目录使用 Node 22.13+ 和 pnpm。项目有独立的依赖与锁文件。

```sh
pnpm install --ignore-workspace --frozen-lockfile
pnpm run dev
```

开发代理默认指向 http://127.0.0.1:9119，可在启动 Vite 前设置 `HERMES_GATEWAY_URL`。需要启用 WebApp 登录、档案会话服务和 hermes-personal 插件。新助理使用网关为该档案提供的模型。克隆不会复制凭据。网关重新扫描档案后，浏览器会自动重连。

`pnpm run build` 生成 dist 并检查协议边界和入口脚本体积。生产代理示例见 [Caddyfile.example](deploy/Caddyfile.example)。在网关配置对应的公开域名、代理来源和原生 WebApp 路径。推送需要 HTTPS 或本机回环地址，服务端需配置 VAPID 联系方式。测试推送显示服务接收结果，手机通知展示需另行确认。

## 验收

先按仓库说明准备 Hermes 开发环境和本机 Chromium。可设置 `CHROMIUM_PATH` 指定浏览器可执行文件。测试不会下载浏览器。

```sh
pnpm run e2e
cd ../..
UV_DEFAULT_INDEX=https://pypi.org/simple scripts/run-in-hermes-env python scripts/verify_personal.py
```

每条场景使用单独的临时用户目录、随机密码、回环假模型和一个多档案网关。测试启动器为新档案指定假模型并立即注册会话服务。长聊样本通过仓库的存储测试工具写入临时档案。测试覆盖窄屏 Chromium，不能代表物理手机的后台冻结或系统通知。

客户端切换助理时先显示缓存和草稿，首次打开时通过只读接口获取最近 80 条 Bot Chat 消息。后台连接完成后补充引用信息，最多保留 128 条消息。空闲连接最多保留 30 秒，超过三个连接时优先关闭最早闲置的连接。即时协作在浏览器内跟踪，切换助理不会中断任务。执行期间关闭整个页面会停止回执跟踪，网关上的任务可能仍在执行。待办交给目标助理下一轮领取。
