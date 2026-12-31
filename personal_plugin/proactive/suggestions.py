"""Read-only, deterministic next-turn prompts."""

from ..handoff.store import Handoffs
from ..memory.event_bus import EventBus
from ..memory.private_memory import PrivateMemory
from ..redact import redact_text
from ..storage import shared_root
from ..studio.forge import bot_home, bot_tags


def get_next_suggestions(home, profile_name, conversation_id=None, recent_media=None):
    profile = bot_home(home, profile_name)
    result = []

    def add(source, key, label, prompt, reason):
        result.append(
            dict(
                id=f"{source}-{key}",
                label=label,
                prompt=redact_text(prompt)[:320],
                reason=reason,
                source=source,
            )
        )

    focus = PrivateMemory(profile).focus(conversation_id) if conversation_id else None
    if focus and focus["status"] == "interrupted":
        add("focus", conversation_id, "继续主线", f"回到之前的任务：{focus['task']}", "上次被插话打断")
    for event in EventBus(shared_root(home)).query_unread_for_bot(profile_name, bot_tags(profile), limit=1):
        add(
            "team_event",
            event["id"],
            "查看团队更新",
            f"跟进这条更新：{event['topic']}，{event['summary']}",
            "有未读同步",
        )
    store = Handoffs(home)
    for task in store.list(profile_name):
        if (
            task["source_bot"] == profile_name
            and task["status"] == "completed"
            and not task["brought_back_at"]
        ):
            add(
                "handoff",
                task["id"],
                "带回协作结果",
                f"请总结 {task['target_bot']} 的结果：{task['result_summary']}",
                "协作已完成",
            )
            break
    if recent_media:
        media = recent_media if isinstance(recent_media, str) else recent_media[-1]
        if media.startswith("MEDIA:"):
            add("media", "recent", "检查最新文件", f"请检查并总结 {media}", "刚生成了文件")
    for todo in store.todos(profile_name, limit=1):
        add("todo", todo["id"], "处理待办", f"请处理待办：{todo['goal']}", "有同伴交来的任务")
    if not result:
        add("start", profile_name, "安排下一步", "帮我确定今天最重要的一件事。", "暂无待处理的协作")
    return result[:3]
