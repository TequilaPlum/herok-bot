"""Apply the personal defaults without bootstrapping, resetting history, or installing jobs."""

import argparse
import io
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.scalarstring import SingleQuotedScalarString

from personal_pack.assistant.provision import (
    AGENT_DEFAULTS, COMPRESSION_DEFAULTS, DISPLAY, PROMPT_CACHING_DEFAULTS,
    atomic_text, managed_soul, read_config,
)
from personal_pack.hub.inbox import profiles


# Only superseded, known stock phrases, never a generated rewrite of the role.
_STUDY = {
    '等学生用自己的话复述理解后再出题': '根据反馈出题，不要求复述',
    '每讲 3-4 点给小结表': '按需小结',
    '在 WebApp 对话中直接输出 Markdown 或给出文件路径供右侧文件树查看，不要调用 send_document（仅在投递到 IM 平台时使用）。':
        '在 WebApp 只说重点，交付文件时单独一行写 MEDIA: 加已核实的绝对路径，提示用户点附件卡查看。',
}


# Previous managed compression defaults replaced by wider breathing-room defaults.
_SUPERSEDED_COMPRESSION = {
    'threshold_tokens': 80000,
    'target_ratio': 0.25,
    'protect_last_n': 16,
    'proactive_prune_tokens': 55000,
}


def _yaml_scalar(value):
    return SingleQuotedScalarString(value) if isinstance(value, str) else value


def _config_needs_update(live: dict) -> bool:
    display = live.get('display') or {}
    if not all(display.get(k) == v for k, v in DISPLAY.items()):
        return True
    agent_cfg = live.get('agent') or {}
    if any(k not in agent_cfg or agent_cfg.get(k) in (None, '') for k in AGENT_DEFAULTS):
        return True
    ceilings = (live.get('prompt_caching') or {}).get('route_ttl_ceilings') or {}
    if any(k not in ceilings for k in PROMPT_CACHING_DEFAULTS['route_ttl_ceilings']):
        return True
    comp = live.get('compression') or {}
    if any(k not in comp or comp.get(k) == _SUPERSEDED_COMPRESSION.get(k) for k in COMPRESSION_DEFAULTS):
        return True
    return False


def _apply_config_defaults(data: dict) -> None:
    display = data.setdefault('display', {})
    display.update({k: _yaml_scalar(v) for k, v in DISPLAY.items()})
    agent_cfg = data.setdefault('agent', {})
    for k, v in AGENT_DEFAULTS.items():
        if k not in agent_cfg or agent_cfg.get(k) in (None, ''):
            agent_cfg[k] = _yaml_scalar(v)
    pc = data.setdefault('prompt_caching', {})
    ceilings = pc.setdefault('route_ttl_ceilings', {})
    for k, v in PROMPT_CACHING_DEFAULTS['route_ttl_ceilings'].items():
        if k not in ceilings:
            ceilings[k] = _yaml_scalar(v)
    comp = data.setdefault('compression', {})
    for k, v in COMPRESSION_DEFAULTS.items():
        if k not in comp or comp.get(k) == _SUPERSEDED_COMPRESSION.get(k):
            comp[k] = _yaml_scalar(v)


def changes(home: Path, name: str) -> dict[Path, str]:
    config = home / 'config.yaml'
    soul = home / 'SOUL.md'
    if any(p.is_symlink() or not p.is_file() for p in (soul, config)):
        raise ValueError(f'Expected regular role files: {name}')
    current = soul.read_text(encoding='utf-8')
    if name == 'study-assistant':
        for old, new in _STUDY.items():
            current = current.replace(old, new)
    if name == 'default' and 'bot-architect' not in current:
        current += ('\n\n## 总管\n负责协调专职助理。目标明确时用 bot-architect 创建岗位，读回核实。'
                    '一次性任务直接做，不默认开启提醒。\n')
    desired = {soul: managed_soul(current)}
    live = read_config(home)
    if not _config_needs_update(live):
        return desired
    yaml = YAML(typ='rt')
    yaml.preserve_quotes = True
    data = yaml.load(config.read_text(encoding='utf-8')) or {}
    _apply_config_defaults(data)
    stream = io.StringIO()
    yaml.dump(data, stream)
    return {**desired, config: stream.getvalue()}


def migrate(root: Path, *, apply: bool = False) -> list[str]:
    if not root.is_absolute() or root.is_symlink() or (root / 'personal-data').is_symlink():
        raise ValueError('Expected an absolute local root')
    planned = {}
    for name, home in profiles(root).items():
        planned.update(changes(home, name))
    planned[root / 'personal-data' / 'assistant-v1'] = '1\n'
    changed = []
    for path, text in planned.items():
        if not path.exists() or text != path.read_text(encoding='utf-8'):
            changed.append(str(path.relative_to(root)))
            if apply:
                path.parent.mkdir(mode=0o700, exist_ok=True)
                atomic_text(path, text)
    return changed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    print(migrate(args.root, apply=args.apply))
