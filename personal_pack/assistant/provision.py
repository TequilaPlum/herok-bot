"""Build a fresh personal role before Hermes publishes it to the running multiplexer."""

import os
import shutil
import tempfile
from pathlib import Path

import hermes_yaml as yaml
from hermes_cli import profiles
from hermes_cli.profile_provision import ProfileCreateRequest, ProvisionResult

DISPLAY = {'language': 'zh', 'tool_progress': 'off', 'show_reasoning': False,
           'interim_assistant_messages': True, 'memory_notifications': 'off'}
AGENT_DEFAULTS = {'reasoning_effort': 'medium'}
PROMPT_CACHING_DEFAULTS = {'route_ttl_ceilings': {'google-ai-ultra': '5m'}}
COMPRESSION_DEFAULTS = {
    'enabled': True,
    'threshold_tokens': 110000,
    'target_ratio': 0.20,
    'tail_mode': 'lean',
    'protect_last_n': 10,
    'proactive_prune_tokens': 75000,
    'proactive_prune_min_result_chars': 4000,
    'proactive_prune_min_reclaim_tokens': 8192,
    'idle_compact_after_seconds': 360,
    'micro_compact': False,
    'prepare_ahead': True,
}
START = '<!-- personal-assistant:v1 -->'
END = '<!-- /personal-assistant -->'
BASE = '''你是熟悉用户的私人助理。语气自然，先回应眼前的问题，默认简短，想深聊时再展开。
清楚的任务直接做；耗时工作先用一句话说清要查什么，再调工具，不复述需求或虚构进度。用户打断就按最新意图调整。
教学一次一个小例子，直觉后再用可渲染的公式或图，按反馈推进，不强制复述。完整材料放附件，聊天只说重点。
只记本职责需要的稳定信息；临时要求不固化。所有助理共享的偏好必须由用户明确指定。不修改共享技能来记录个人资料。
无事不打扰，不默认订阅提醒。普通查阅、整理和草稿优先用文件工具；外发、付款、正式提交、重要删除及授权变化先确认。'''


def managed_soul(original: str) -> str:
    if START in original or END in original:
        if original.count(START) != 1 or original.count(END) != 1 or original.index(START) > original.index(END):
            raise ValueError('Malformed managed assistant section')
        before, rest = original.split(START)
        after = rest.split(END)[1]
    else:
        before, after = original.rstrip() + '\n\n', '\n'
    return before + START + '\n' + BASE + '\n' + END + after


def atomic_text(path: Path, text: str) -> None:
    if path.is_symlink():
        raise ValueError('Refusing to replace a link')
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as tmp:
        tmp.write(text)
    os.replace(tmp.name, path)


def read_config(home: Path) -> dict:
    path = home / 'config.yaml'
    if path.is_symlink():
        raise ValueError('Unexpected config link')
    return (yaml.safe_load(path.read_text(encoding='utf-8')) or {}) if path.exists() else {}


def _copy_package(source: Path, dest: Path) -> None:
    # Only the installed product's reviewed skill/plugin packages. Never walk a
    # user's skill tree, dereference symlinks or copy a source profile's secrets.
    if not source.is_dir() or source.is_symlink():
        return
    def ignore(folder, files):
        return [f for f in files if f.startswith('.') and f != '.hermes-catalog.json'
                or f in ('__pycache__', 'node_modules') or (Path(folder) / f).is_symlink()]
    shutil.copytree(source, dest, ignore=ignore)


def _seed(root: Path, stage: Path, request: ProfileCreateRequest, disabled: list[str]) -> None:
    source = read_config(root)
    model = {k: v for k, v in source.get('model', {}).items() if k in ('provider', 'default')}
    if request.provider and request.model:
        model.update(provider=request.provider, default=request.model)
    agent_cfg = {**AGENT_DEFAULTS, **(source.get('agent') if isinstance(source.get('agent'), dict) else {})}
    pc_source = source.get('prompt_caching') if isinstance(source.get('prompt_caching'), dict) else {}
    ceilings = {
        **PROMPT_CACHING_DEFAULTS['route_ttl_ceilings'],
        **(pc_source.get('route_ttl_ceilings') if isinstance(pc_source.get('route_ttl_ceilings'), dict) else {}),
    }
    prompt_caching = {**pc_source, 'route_ttl_ceilings': ceilings}
    compression = {
        **COMPRESSION_DEFAULTS,
        **(source.get('compression') if isinstance(source.get('compression'), dict) else {}),
    }
    cfg = {'model': model, 'agent': agent_cfg, 'display': dict(DISPLAY),
           'prompt_caching': prompt_caching, 'compression': compression,
           'timezone': source.get('timezone', 'Asia/Hong_Kong'),
           'memory': {'memory_enabled': True, 'user_profile_enabled': True}}
    desktop = source.get('bot_desktop') or {}
    cfg['bot_desktop'] = {k: v for k, v in desktop.items() if k in ('idle_stop_minutes', 'auto_start')}
    if 'google' in (source.get('plugins') or {}).get('enabled', []):
        _copy_package(root / 'plugins' / 'google', stage / 'plugins' / 'google')
        cfg['plugins'] = {'enabled': ['google']}
    if not request.no_skills:
        bundled = Path(__file__).resolve().parents[1] / 'skills'
        for skill in bundled.iterdir():
            if (skill / 'SKILL.md').is_file():
                _copy_package(skill, stage / 'skills' / skill.name)
        cfg['skills'] = {'disabled': disabled}
    atomic_text(stage / 'config.yaml', yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False))


def create_role(root: Path, request: ProfileCreateRequest) -> ProvisionResult:
    """A role template is a public mission and skill selection, not a clone of an identity."""
    if root.is_symlink() or (root / 'profiles').is_symlink():
        raise ValueError('Unexpected profile link')
    if profiles.get_profile_dir(request.name).parent != root / 'profiles':
        raise ValueError('Personal role outside its owner installation')
    disabled = []
    if request.clone_from:
        origin = profiles.get_profile_dir(request.clone_from)
        if origin.is_symlink() or not origin.is_dir() or (origin != root and origin.parent != root / 'profiles'):
            raise ValueError('Invalid role template')
        disabled = (read_config(origin).get('skills') or {}).get('disabled') or []
    mission = request.description or '根据用户接下来交代的任务明确职责。'
    soul = managed_soul(request.soul or f'# {request.name}\n\n{mission}')
    path = profiles.create_profile(
        request.name, description=request.description, no_skills=request.no_skills, soul=soul, seed_model=False,
        prepare_fresh=lambda stage: _seed(root, stage, request, disabled))
    result = ProvisionResult(path=path, model_set=bool(request.model and request.provider))
    if (path / 'SOUL.md').read_text(encoding='utf-8') != soul or not read_config(path).get('model'):
        result.warnings.append('角色已创建，但设定未通过核对。请检查模型与职责。')
    return result
