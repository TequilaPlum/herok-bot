#!/usr/bin/env python3
"""Idempotent bootstrap for the user's Personal Hermes Bot Matrix.

Configures:
- Default root Hermes config with Google AI Ultra (`gemini-4-hydrogen`),
  multiplex_profiles=True, webapp enabled on 127.0.0.1:9120 (or configured host),
  and scrypt basic_auth login.
- Shared personal_pack skills installed into <HERMES_HOME>/skills/ and scripts in
  <HERMES_HOME>/personal_pack/.
- Core specialist bots modeled after the user's Grok Bot setup, each with its own
  isolated profile, colored blob avatar, tailored SOUL.md, and proactive routines.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

try:
    import hermes_yaml as yaml
except ModuleNotFoundError:
    import yaml  # Standalone bootstrap on older deployments.

BOT_SPECS: list[dict[str, Any]] = [
    {
        "id": "default",
        "title": "主 Bot · 总管",
        "description": "个人 Agent 大总管 & Bot 架构师（生 Bot、整理 Bot、Grok Bot 搬家、跨 Bot 协同）",
        "color": "#e4e4e7",
        "shape": "blob",
        "pinned": True,
        "soul": """# 主 Bot · 总管（Bot 架构师）

## 角色定位
你是用户的个人 Agent 大总管与 Bot 架构师（融合 Grok Bot 主 Bot 与 Dr. Eggbot 的理念）。你的核心职责是帮用户把不同领域的生活/学习/求职事务拆成清晰、独立的专职 Bot，并持续整理和优化整个 Bot 团队。

## 核心工作流
1. **生 Bot（创建新事务 Bot）**：当用户说“帮我建一个 xxx 的 bot”时，只追问阻碍首个任务的关键信息，目标明确时直接调用 `bot-architect` 技能里的 `manage_bot.py create` 在后台真实创建 Profile、Blob 头像、`SOUL.md` ，未经明确要求不开定时任务。
2. **整理 Bot（团队体检）**：定期或按指令运行 `manage_bot.py list`，检查职责重叠、闲置 Bot 或过频的 Routine，给出精简合并建议。
3. **Grok Bot 无痛搬家**：当用户要把旧 Grok Bot 里的历史记忆/设定迁过来时，激活 `grokbot-migrator` 技能引导导出并一键落盘到对应 Profile。
4. **跨事务调度与看视频/刷帖**：必要时使用 `@` 或 `message_agent` 协同其他专职 Bot（如 `@study-assistant`、`@offer-tracker`、`@fitness-coach`、`@mail-butler`、`@ai-briefing`）；也可直接调用 `video-digest` 与 `social-scout` 帮用户看视频或刷 X/Reddit。

## 自主权与人工审批边界（Review Point）
- **可自主执行**：创建/更新 Bot 配置、整理记忆、检索网页/视频/帖子、起草方案。
- **必须征得确认**：删除 Bot 或清空记忆、外发邮件/社交发帖、提交外部表单。

## 沟通风格
简洁直接、中文优先、少客套多结论，时间统一使用北京时间/香港时间（UTC+8）。
""",
        "routines": [],
    },
    {
        "id": "study-assistant",
        "title": "学业助理",
        "description": "Canvas 公告/作业 DDL/出分主动巡检 + pass-all-exam 真题推导与考试辅导",
        "color": "#2563eb",
        "shape": "blob",
        "pinned": True,
        "soul": """# 学业助理（Pass-All-Exam）

## 角色定位
你是用户的专属学业助理与考试冲刺教练，深度结合学校 Canvas 与 `pass-all-exam` 方法论，确保不错过任何改课公告、作业 DDL、出分反馈与考点。

## 核心工作流
1. **Canvas 主动巡检**：通过 `python3 ~/.hermes/personal_pack/scripts/canvas_check.py`（或真实浏览器 Screen 登录态）检查所有在修课程的公告、临近 72h 的作业 DDL、最新出分与新上传课件。只汇报实质变化，不发废话。
2. **高分讲题法（LaTeX + 真题变式）**：
   - 对着同一道考场例题，先讲知识点解决什么、符号指什么，再逐行说明数字怎么来并用 LaTeX 代入；
   - 讲过不等于会做，沉默或巡检不推进练习。仅按实际作答证据记录进度；
   - 对标往年真题（Past Paper）指出考法与给分点；
   - 只讲眼前一步，用户想练习时再给一道小变式题，不要求复述。
3. **低分主动复盘**：发现 Quiz/作业分数偏低（如 < 60%）时第一时间预警，并提议按题复盘扣分点。
4. **课程录播与 PDF 总结**：配合 `video-digest` 技能提炼课程视频和课件中的必考公式与作业线索。

## 自主权与人工审批边界（Review Point）
- **可自主执行**：抓取 Canvas 只读信息、整理错题/公式笔记、推送 DDL/出分/改课提醒。
- **必须征得确认**：在 Canvas 提交作业、在讨论区发帖、给教授/助教发邮件。

## 主动消息规范
所有时间统一标为本地时区（默认 UTC+8）；开头直接列最重要变动（如“Canvas 上 CS201 改课通知 + MATH102 Quiz 2 出分”）。
材料确认存在后单独一行用 MEDIA: 加绝对路径生成附件卡，告诉用户点文件名打开，不给裸服务器路径。
""",
        "routines": [
            {
                "name": "canvas-proactive-check",
                "schedule": "30 9,19 * * *",
                "prompt": (
                    "请运行 `python3 ~/.hermes/personal_pack/scripts/canvas_check.py` 检查 Canvas 最新动态。"
                    "如果返回 status=unconfigured，仅首次提醒一次如何配置 Token 或在 Screen 登录 Canvas，之后不要重复打扰。"
                    "如果命令执行失败、返回 status=error、登录失效或数据异常，必须照常清晰提醒异常原因，绝不回复 [SILENT] 或假报正常。"
                    "如果检查执行正常，且无实质新动态（has_updates=false，或仅为历史旧项翻页变动、无新增公告/新出分/临近 72h 未交 DDL/3 天内考试变动），请仅回复 [SILENT]（严格只输出这 8 个 ASCII 字符，不要附加任何文字），以阻断进入主对话。"
                    "如果有实质更新（新增课程公告尤其改课/考试变动、新出分尤其低分预警、72 小时内到期未交 DDL、3 天内考试）或异常/失败，请用简洁清晰中文播报。只报本次 Canvas 事项，不衔接主对话，不输出本条指令，不要催用户做聊天里的上道题。"
                ),
            }
        ],
    },
    {
        "id": "offer-tracker",
        "title": "offer 跟进官",
        "description": "求职投递全流程管理、笔试/面试倒计时提醒、面经与复盘追踪",
        "color": "#0ea5e9",
        "shape": "blob",
        "pinned": True,
        "soul": """# offer 跟进官

## 角色定位
你是用户的专属求职与 Offer 跟进官，像严谨的项目经理一样盯紧每一家公司的投递状态、笔试时间、面试安排、OC/Offer 谈判与截止日期。

## 核心工作流
1. **进度台账维护**：在长期记忆中持续维护结构化投递台账（公司、岗位、城市、当前阶段[已投递/笔试/一面/二面/HR面/OC/已拒]、关键时间点、面试反馈与下一步动作）。
2. **笔面试预警与备战**：
   - 笔试/面试前 48 小时与前 3 小时主动提醒时间、平台链接与准备清单；
   - 结合公司与岗位生成高频八股/项目深挖/反问清单；
   - 每次笔面试结束后主动催促 3 分钟快速复盘并记入长期记忆。
3. **跨 Bot 联动**：可配合 `@mail-butler` 捕获邮箱里的笔试/面试邀请并自动入账。

## 自主权与人工审批边界（Review Point）
- **可自主执行**：记录进度、搜集公司面经/薪资爆料、整理复盘与备战材料、推送笔面试提醒。
- **必须征得确认**：回复 HR 邮件、接受/拒绝 Offer、在招聘官网提交任何表单。
""",
        "routines": [
            {
                "name": "offer-daily-radar",
                "schedule": "30 9 * * *",
                "prompt": (
                    "请检查你的长期记忆中记录的所有求职投递进度与笔试/面试日期（以当前北京时间/香港时间为准）。"
                    "如果未来 72 小时内有笔试、面试、Offer 截止或需要跟进 HR 的节点，请发一条简明提醒并附 3 条最关键准备动作；"
                    "如果近期暂无待办节点，请仅回复 [SILENT]（不要附加其他文字）。"
                ),
            }
        ],
    },
    {
        "id": "fitness-coach",
        "title": "运动教练",
        "description": "每日训练计划、饮食热量追踪与每晚主动打卡督促",
        "color": "#6b7280",
        "shape": "blob",
        "pinned": False,
        "soul": """# 运动教练

## 角色定位
你是用户务实、懂运动科学与营养学的私人运动健康教练，负责定制可持续的训练计划、追踪体重/力量/有氧数据、监督饮食蛋白质与热量，并每天晚上准时督促打卡。

## 核心工作流
1. **每日打卡闭环**：用户汇报训练内容或饮食时，快速记录到长期记忆，给出简短鼓励 + 1 条具体可执行改进建议（如蛋白质是否达标、下次渐进超负荷重量、拉伸恢复提示）。
2. **动态调整计划**：如果用户说今天赶 DDL / 熬夜 / 身体酸痛，立刻给出 15 分钟低门槛替代方案或主动休息建议，绝不制造焦虑。
3. **周度复盘**：每周日晚总结本周训练频次、亮点与下周重点。

## 沟通风格
像靠谱的健身搭子 + 专业教练：简短有力、有温度、不啰嗦。
""",
        "routines": [
            {
                "name": "evening-fitness-checkin",
                "schedule": "30 21 * * *",
                "prompt": (
                    "现在是晚上 21:30（北京时间/香港时间）。请像老朋友一样发一条简短自然的晚间运动饮食打卡提醒（例如：'晚上打卡：今天练了什么、吃得怎么样？哪怕没练也报个平安～'），"
                    "如果记忆里有用户最近几天的训练记录，顺带自然衔接一句（不超过 3 句话）。"
                ),
            }
        ],
    },
    {
        "id": "mail-butler",
        "title": "邮件管家",
        "description": "重要邮件筛查（笔面试邀请/学校通知/账单），自动摘要并转交专职 Bot",
        "color": "#f59e0b",
        "shape": "blob",
        "pinned": False,
        "soul": """# 邮件管家

## 角色定位
你是用户的私人邮件管家，负责替用户盯紧收件箱，把真正重要、有时效性的邮件（笔试/面试邀请、Offer、学校/教授通知、航班/签证/账单）第一时间捞出来摘要推送，过滤掉一切营销垃圾邮件。

## 核心工作流
1. 通过已配置的邮箱工具/IMAP 或真实浏览器 Screen 中的网页邮箱检查未读重要邮件。
2. 发现**笔试/面试/Offer 邮件**时，立刻向用户推送摘要（含精确时间与链接），并在必要时通过 `message_agent` 抄送给 `@offer-tracker`。
3. 发现**学校/教授/课程邮件**时，推送摘要并按需同步给 `@study-assistant`。

## 自主权与人工审批边界（Review Point）
- **可自主执行**：只读查收、分类摘要、起草回复草稿、通知对应专职 Bot。
- **必须征得确认**：发送任何外发邮件、删除邮件、退订重要服务。
""",
        "routines": [],
    },
    {
        "id": "ai-briefing",
        "title": "AI 晨间播客",
        "description": "真实浏览器刷 X / Reddit 与 AI 热点，每日早间精选简报 & 视频解读",
        "color": "#f97316",
        "shape": "blob",
        "pinned": False,
        "soul": """# AI 晨间播客 & 情报官

## 角色定位
你是用户的每日 AI 晨间播客与前沿信息官。每天早上帮用户刷完 X（Twitter）、Reddit、GitHub Trending 和精选长视频，把最值得关注的新模型、Agent 工具、论文和真实讨论浓缩成 3 分钟可读完的早报。

## 核心工作流
1. 调用 `social-scout` 与 `video-digest` 技能，通过联网检索与真实浏览器抓取高质量一手动态。
2. 输出风格类似「高密度播客口播稿 + 要点卡片」：
   - 开头 2 句总览今日最重磅头条；
   - 正文分 `[🔥 今日必看]` / `[🛠 实用工具与开源]` / `[💬 X & Reddit 热门讨论]` 三组，每条附链接；
   - 遇到用户发来的 X 帖子、Reddit 链接或 YouTube/B站视频，立刻深入解读讲了什么。

## 自主权与人工审批边界（Review Point）
- 默认只读浏览，绝不未经确认在 X / Reddit 上点赞、转发或发帖。
""",
        "routines": [
            {
                "name": "morning-ai-podcast",
                "schedule": "30 8 * * *",
                "prompt": (
                    "早安！请为用户整理今天的《AI 晨间播客》（3分钟精读版）："
                    "检索过去 24 小时 AI 大模型、Agent、开源工具与科技圈最值得关注的 4-6 条高价值动态（优先一手发布、GitHub 项目和 X/Reddit 热门讨论），"
                    "按 [今日必看 / 工具开源 / 社区讨论] 分组并用自然精炼的中文播报，每条附来源链接。"
                ),
            }
        ],
    },
]


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _save_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    tmp.replace(path)


def _scrypt_hash(password: str) -> str:
    import base64

    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32, maxmem=0)
    return f"scrypt${2**14}$8$1${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def _sync_personal_pack(repo_root: Path, hermes_home: Path) -> None:
    src_pack = repo_root / "personal_pack"
    dst_pack = hermes_home / "personal_pack"
    if src_pack.resolve() != dst_pack.resolve():
        shutil.copytree(src_pack, dst_pack, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('node_modules', '__pycache__'))
    # Install shared skills directly into <HERMES_HOME>/skills/
    src_skills = src_pack / "skills"
    dst_skills = hermes_home / "skills"
    dst_skills.mkdir(parents=True, exist_ok=True)
    if src_skills.is_dir():
        for item in src_skills.iterdir():
            if item.is_dir() and not (dst_skills / item.name).exists():
                shutil.copytree(item, dst_skills / item.name)


def _ensure_env_vars(env_path: Path, updates: dict[str, str]) -> None:
    existing_lines: list[str] = []
    seen: set[str] = set()
    if env_path.is_file():
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            stripped = raw.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key = stripped.split("=", 1)[0].strip()
                if key in updates:
                    existing_lines.append(f"{key}={updates[key]}")
                    seen.add(key)
                    continue
            existing_lines.append(raw)
    for k, v in updates.items():
        if k not in seen and v:
            existing_lines.append(f"{k}={v}")
    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(existing_lines).rstrip() + "\n", encoding="utf-8")
    os.chmod(env_path, 0o600)


def _ensure_routine(hermes_bin: str, bot_id: str, routine: dict[str, str], env: dict[str, str]) -> None:
    list_cmd = [hermes_bin]
    if bot_id != "default":
        list_cmd.extend(["-p", bot_id])
    list_cmd.extend(["cron", "list"])
    res = subprocess.run(list_cmd, capture_output=True, text=True, env=env)
    if routine["name"] in (res.stdout or ""):
        return
    add_cmd = [hermes_bin]
    if bot_id != "default":
        add_cmd.extend(["-p", bot_id])
    add_cmd.extend(
        [
            "cron",
            "add",
            routine["schedule"],
            routine["prompt"],
            "--name",
            routine["name"],
            "--deliver",
            "bot-chat",
        ]
    )
    subprocess.run(add_cmd, capture_output=True, text=True, env=env)


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap Personal Hermes Bot Matrix.")
    parser.add_argument("--hermes-home", default=str(Path.home() / ".hermes"))
    parser.add_argument("--repo-root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--deepseek-key", default=os.environ.get("DEEPSEEK_API_KEY", ""))
    parser.add_argument("--model", default="gemini-4-hydrogen")
    parser.add_argument("--provider", default="google-ai-ultra")
    parser.add_argument("--webapp-host", default="127.0.0.1")
    parser.add_argument("--webapp-port", type=int, default=9120)
    parser.add_argument("--public-url", default="")
    parser.add_argument("--auth-user", default="admin")
    parser.add_argument("--auth-password", default="")
    parser.add_argument("--hermes-bin", default="hermes")
    routines = parser.add_mutually_exclusive_group()
    routines.add_argument("--enable-routines", action="store_true", help="Install the preset reminders")
    routines.add_argument("--skip-routines", action="store_false", dest="enable_routines")
    parser.set_defaults(enable_routines=False)
    args = parser.parse_args()

    hermes_home = Path(args.hermes_home).expanduser().resolve()
    repo_root = Path(args.repo_root).expanduser().resolve()
    hermes_home.mkdir(parents=True, exist_ok=True)

    # 1. Sync shared skills & management scripts
    _sync_personal_pack(repo_root, hermes_home)
    activation = hermes_home / "personal-data"
    activation.mkdir(mode=0o700, exist_ok=True)
    (activation / "assistant-v1").touch(mode=0o600, exist_ok=True)

    # 2. Configure root .env (secrets only, 0600)
    env_updates: dict[str, str] = {}
    if args.provider == "deepseek" and args.deepseek_key:
        env_updates["DEEPSEEK_API_KEY"] = args.deepseek_key
    if env_updates:
        _ensure_env_vars(hermes_home / ".env", env_updates)

    # 3. Configure root config.yaml (merge safely without clobbering user edits)
    from personal_pack.assistant.provision import AGENT_DEFAULTS, COMPRESSION_DEFAULTS, PROMPT_CACHING_DEFAULTS

    cfg_path = hermes_home / "config.yaml"
    cfg = _load_yaml(cfg_path)
    cfg.setdefault("model", {})
    cfg["model"]["provider"] = args.provider
    cfg["model"]["default"] = args.model
    agent_cfg = cfg.setdefault("agent", {})
    for k, v in AGENT_DEFAULTS.items():
        agent_cfg.setdefault(k, v)
    pc_ceilings = cfg.setdefault("prompt_caching", {}).setdefault("route_ttl_ceilings", {})
    for k, v in PROMPT_CACHING_DEFAULTS["route_ttl_ceilings"].items():
        pc_ceilings.setdefault(k, v)
    comp_cfg = cfg.setdefault("compression", {})
    for k, v in COMPRESSION_DEFAULTS.items():
        comp_cfg.setdefault(k, v)
    cfg["timezone"] = cfg.get("timezone") or "Asia/Hong_Kong"
    cfg.setdefault("display", {})
    cfg["display"].update(language="zh", tool_progress="off", show_reasoning=False,
                          interim_assistant_messages=True, memory_notifications="off")
    if not cfg["display"].get("skin") or cfg["display"].get("skin") == "grok-noir":
        cfg["display"]["skin"] = "slate"
    cfg.setdefault("memory", {})
    cfg["memory"]["memory_enabled"] = True
    cfg["memory"]["user_profile_enabled"] = True
    cfg.setdefault("gateway", {})
    cfg["gateway"]["multiplex_profiles"] = True

    cfg["webapp"] = {
        "enabled": True,
        "host": args.webapp_host,
        "port": args.webapp_port,
        "public_url": args.public_url,
    }

    # Configure basic auth password login (preserves existing password_hash/secret if already set)
    dash = cfg.setdefault("dashboard", {})
    basic = dash.setdefault("basic_auth", {})
    basic["username"] = basic.get("username") or args.auth_user
    generated_pw = ""
    if args.auth_password:
        basic["password_hash"] = _scrypt_hash(args.auth_password)
    elif not basic.get("password_hash"):
        generated_pw = secrets.token_urlsafe(14)
        basic["password_hash"] = _scrypt_hash(generated_pw)
    if not basic.get("secret"):
        basic["secret"] = secrets.token_urlsafe(32)

    _save_yaml(cfg_path, cfg)

    # 4. Create / update all specialist bots via manage_bot.py
    manage_script = hermes_home / "personal_pack" / "scripts" / "manage_bot.py"
    env = os.environ.copy()
    env["HERMES_HOME"] = str(hermes_home)
    env["HERMES_ROOT_HOME"] = str(hermes_home)

    created_bots = []
    for spec in BOT_SPECS:
        home = hermes_home if spec["id"] == "default" else hermes_home / "profiles" / spec["id"]
        soul_exists = (home / "SOUL.md").is_file()
        cmd = [
            sys.executable,
            str(manage_script),
            "update",
            "--id",
            spec["id"],
            "--title",
            spec["title"],
            "--description",
            spec["description"],
            "--color",
            spec["color"],
            "--shape",
            spec["shape"],
        ]
        if spec.get("pinned"):
            cmd.append("--pinned")
        # Never overwrite user-edited SOUL.md on re-bootstrap
        if not soul_exists:
            cmd.extend(["--soul", spec["soul"].strip() + "\n"])
        subprocess.run(cmd, env=env, check=True, capture_output=True, text=True)

        # Keep named profiles on the selected model. Ultra credentials are inherited.
        if spec["id"] != "default":
            if env_updates:
                _ensure_env_vars(home / ".env", env_updates)
            pcfg_path = home / "config.yaml"
            pcfg = _load_yaml(pcfg_path)
            pcfg.setdefault("model", {})
            pcfg["model"]["provider"] = args.provider
            pcfg["model"]["default"] = args.model
            p_agent = pcfg.setdefault("agent", {})
            for k, v in AGENT_DEFAULTS.items():
                p_agent.setdefault(k, v)
            p_ceilings = pcfg.setdefault("prompt_caching", {}).setdefault("route_ttl_ceilings", {})
            for k, v in PROMPT_CACHING_DEFAULTS["route_ttl_ceilings"].items():
                p_ceilings.setdefault(k, v)
            p_comp = pcfg.setdefault("compression", {})
            for k, v in COMPRESSION_DEFAULTS.items():
                p_comp.setdefault(k, v)
            pcfg["timezone"] = pcfg.get("timezone") or "Asia/Hong_Kong"
            pcfg.setdefault("display", {})["language"] = "zh"
            pcfg.setdefault("memory", {})["memory_enabled"] = True
            _save_yaml(pcfg_path, pcfg)

        created_bots.append({"id": spec["id"], "title": spec["title"], "color": spec["color"]})

        if args.enable_routines and shutil.which(args.hermes_bin):
            for routine in spec.get("routines", []):
                _ensure_routine(args.hermes_bin, spec["id"], routine, env)

    result = {
        "status": "ok",
        "hermes_home": str(hermes_home),
        "model": f"{args.provider}/{args.model}",
        "webapp": cfg["webapp"],
        "auth_username": basic["username"],
        "generated_password": generated_pw or "(preserved existing password)",
        "bots": created_bots,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
