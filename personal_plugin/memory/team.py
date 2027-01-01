"""Static session guidance and a compact, credential-free team directory."""

from hermes_sdk.services import Services
from hermes_sdk.surface import PromptSession

from ..redact import contains_hard_secret, redact_text
from ..storage import profile_name
from ..studio.forge import list_bots

LIMIT = 940
_GUIDANCE = (
    "团队协作：当日程或 DDL 变动、面试、考试、账单、健康或可用时间变化、重大项目告警"
    "确实影响其他助理时，主动调用 share_to_team(topic, summary, target_bots_or_tags=[相关助理标识])。"
    "只同步必要的行动和时间，避免重复、广播或分享凭证、私聊原文、病情细节及用户要求保密的信息。"
    "仅本岗位需要的偏好留在私有记忆。无合适接收方时不要发送。"
    "当用户要求新建专职助理时，务必调用 create_bot(slug, display_name, role_summary, soul_markdown, opening_greeting)，"
    "不要手写档案目录，以确保自动启用插件、接入团队记忆并向用户发送首句开场白。"
    "当用户要求置顶某条消息、结论或讲义文件卡片时，可调用 pin_message(content, message_id) 直接置顶（每助理最多 5 条）。"
)


def roster(home):
    def brief(text, limit):
        return " ".join(redact_text(text).split())[:limit]

    return {
        bot["slug"]: {
            "name": brief(bot["display_name"], 32),
            "role": brief((bot.get("blueprint") or {}).get("role_summary", ""), 70),
        }
        for bot in list_bots(home)
        if not contains_hard_secret(bot["slug"])
    }


def team_prompt(session: PromptSession, services: Services) -> str:
    try:
        home = services.profile_home
        peers = roster(home)
        peers.pop(profile_name(home), None)
    except (OSError, RuntimeError, ValueError, LookupError, TypeError):
        return _GUIDANCE
    text = _GUIDANCE
    for slug, peer in peers.items():
        line = f"\n{slug} · {peer['name']} · {peer['role'][:32]}".rstrip(" ·")
        if len(text) + len(line) > LIMIT:
            break
        text += line
    return text
