"""Sandboxed read-only file browser, previewer, and relative asset streaming."""

import hashlib
import mimetypes
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse

from ..storage import profiles_root

MAX_MARKDOWN_BYTES = 4 * 1024 * 1024
MAX_CODE_BYTES = 2 * 1024 * 1024
MAX_TREE_ENTRIES = 500
_SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache", ".mypy_cache"})
_DENY_NAMES = frozenset(
    {
        ".env",
        "auth.json",
        "auth.lock",
        "config.yaml",
        "config.yaml.lock",
        "gateway.lock",
        "vapid.json",
        ".netrc",
        ".npmrc",
        ".pypirc",
        ".git-credentials",
        ".bash_history",
        ".zsh_history",
        ".python_history",
    }
)
_DENY_HOME_DIRS = frozenset({".ssh", ".gnupg", ".aws", ".kube", ".docker", ".config"})
_DENY_ROOT_DIRS = frozenset(
    {
        "personal-data",
        "sessions",
        "pairing",
        "runtime",
        "backups",
        "plugins",
        "profiles",
        "plugin-update-checks",
    }
)
_DENY_SUFFIXES = (
    ".db",
    ".db-wal",
    ".db-shm",
    ".sqlite",
    ".sqlite3",
    ".sqlite3-wal",
    ".sqlite3-shm",
    ".key",
    ".pem",
    ".p12",
    ".pfx",
)
_BROWSE_ROOTS = ("workspace", "memories", "plans", "skills")

_CODE_LANGS = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript",
    ".jsx": "jsx",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".json": "json",
    ".jsonl": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".sh": "bash",
    ".zsh": "bash",
    ".bash": "bash",
    ".sql": "sql",
    ".css": "css",
    ".scss": "scss",
    ".xml": "xml",
    ".svg": "xml",
    ".rs": "rust",
    ".go": "go",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".java": "java",
    ".kt": "kotlin",
    ".swift": "swift",
    ".csv": "csv",
    ".tsv": "tsv",
    ".ini": "ini",
    ".cfg": "ini",
    ".log": "text",
    ".txt": "text",
}


def _is_denied(path: Path, profile_home: Path) -> bool:
    name = path.name.lower()
    if name in _DENY_NAMES or name.startswith(".env.") or name.endswith(_DENY_SUFFIXES):
        return True
    if any(part in _DENY_HOME_DIRS for part in path.parts):
        return True
    hermes_root = profiles_root(profile_home).resolve()
    if path.is_relative_to(hermes_root) and not path.is_relative_to(profile_home):
        return True
    try:
        rel = path.relative_to(profile_home)
    except ValueError:
        return False
    return bool(rel.parts and rel.parts[0] in _DENY_ROOT_DIRS)


def _preview_kind(path: Path) -> tuple[str, str]:
    ext = path.suffix.lower()
    if ext in (".md", ".markdown", ".mdx"):
        return "markdown", "markdown"
    if ext in (".html", ".htm"):
        return "html", "html"
    if ext == ".pdf":
        return "pdf", ""
    if ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp", ".ico"):
        return "image", ""
    if ext in (".mp3", ".m4a", ".ogg", ".opus", ".flac", ".wav"):
        return "audio", ""
    if ext in (".mp4", ".webm", ".mkv", ".mov"):
        return "video", ""
    if ext in _CODE_LANGS:
        return "code", _CODE_LANGS[ext]
    return "binary", ""


def _allowed_roots(profile_home: Path) -> tuple[Path, ...]:
    tmp = Path(tempfile.gettempdir()).resolve()
    roots = [profile_home.resolve(), tmp]
    user_home = Path.home().resolve()
    if user_home != Path("/") and user_home not in roots:
        roots.append(user_home)
    # On macOS /tmp symlinks to /private/tmp; keep resolved canonical root.
    if Path("/tmp").exists():
        p = Path("/tmp").resolve()
        if p not in roots:
            roots.append(p)
    return tuple(roots)


def resolve_readable_file(profile_home: Path, raw_path: str, *, base: str = "") -> Path:
    if not raw_path or "\x00" in raw_path:
        raise ValueError("Invalid file path")
    home_resolved = profile_home.resolve()
    if base:
        base_file = resolve_readable_file(profile_home, base)
        candidate = (base_file.parent / raw_path).resolve()
        # Relative assets from a previewed file may never escape the base file's root boundary.
        allowed = (home_resolved,) if base_file.is_relative_to(home_resolved) else (base_file.parent.resolve(),)
    else:
        p = Path(raw_path).expanduser()
        candidate = (home_resolved / p).resolve() if not p.is_absolute() else p.resolve()
        allowed = _allowed_roots(profile_home)

    if not any(candidate.is_relative_to(root) for root in allowed):
        raise PermissionError("File path is outside allowed profile scope")
    if _is_denied(candidate, home_resolved):
        raise PermissionError("File is not readable in preview")
    if not candidate.is_file():
        raise LookupError("File not found")
    return candidate


def _etag(stat: os.stat_result) -> str:
    raw = f"{stat.st_mtime_ns}:{stat.st_size}".encode()
    return '"' + hashlib.sha256(raw).hexdigest()[:20] + '"'


def _extract_toc(markdown_text: str) -> list[dict[str, Any]]:
    toc: list[dict[str, Any]] = []
    in_fence = False
    for line in markdown_text.splitlines():
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = re.match(r"^(#{1,4})\s+(.+?)\s*#*$", stripped)
        if match:
            title = re.sub(r"[`*_~\[\]]", "", match.group(2)).strip()
            if title:
                toc.append({"depth": len(match.group(1)), "text": title[:120], "index": len(toc)})
                if len(toc) >= 200:
                    break
    return toc


def list_workspace_tree(profile_home: Path, rel_dir: str = "", query: str = "") -> dict[str, Any]:
    home_resolved = profile_home.resolve()
    rel_clean = rel_dir.strip().strip("/")
    q = query.strip().casefold()

    if not rel_clean and not q:
        roots: list[dict[str, Any]] = []
        for root_name in _BROWSE_ROOTS:
            folder = home_resolved / root_name
            if folder.is_dir() and not folder.is_symlink():
                st = folder.stat()
                roots.append(
                    {
                        "name": root_name,
                        "path": str(folder),
                        "rel_path": root_name,
                        "kind": "dir",
                        "size": 0,
                        "mtime": st.st_mtime,
                        "preview_kind": "dir",
                    }
                )
        soul = home_resolved / "SOUL.md"
        if soul.is_file() and not soul.is_symlink():
            st = soul.stat()
            roots.append(
                {
                    "name": "SOUL.md",
                    "path": str(soul),
                    "rel_path": "SOUL.md",
                    "kind": "file",
                    "size": st.st_size,
                    "mtime": st.st_mtime,
                    "preview_kind": "markdown",
                }
            )
        # If workspace exists and is the only content folder with files, include its direct entries for convenience.
        return {"dir": "", "parent": "", "entries": roots}

    if rel_clean:
        target = (home_resolved / rel_clean).resolve()
        if not target.is_relative_to(home_resolved) or _is_denied(target, home_resolved):
            raise PermissionError("Directory is outside allowed profile scope")
        if not target.is_dir():
            raise LookupError("Directory not found")
        search_roots = [target]
        parent = str(target.parent.relative_to(home_resolved)) if target.parent != home_resolved else ""
        if parent == ".":
            parent = ""
    else:
        search_roots = [
            home_resolved / name for name in _BROWSE_ROOTS if (home_resolved / name).is_dir() and not (home_resolved / name).is_symlink()
        ]
        parent = ""

    entries: list[dict[str, Any]] = []
    if q:
        stack = list(search_roots)
        while stack and len(entries) < MAX_TREE_ENTRIES:
            current = stack.pop()
            try:
                with os.scandir(current) as it:
                    for entry in it:
                        if entry.is_symlink():
                            continue
                        p = Path(entry.path)
                        if _is_denied(p, home_resolved):
                            continue
                        if entry.is_dir():
                            if entry.name in _SKIP_DIRS:
                                continue
                            stack.append(p)
                            continue
                        if not entry.is_file():
                            continue
                        rel = str(p.relative_to(home_resolved))
                        if q in entry.name.casefold() or q in rel.casefold():
                            st = entry.stat()
                            kind, _ = _preview_kind(p)
                            entries.append(
                                {
                                    "name": entry.name,
                                    "path": str(p),
                                    "rel_path": rel,
                                    "kind": "file",
                                    "size": st.st_size,
                                    "mtime": st.st_mtime,
                                    "preview_kind": kind,
                                }
                            )
                            if len(entries) >= MAX_TREE_ENTRIES:
                                break
            except OSError:
                continue
        entries.sort(key=lambda item: (-item["mtime"], item["name"].casefold()))
    else:
        target = search_roots[0]
        try:
            with os.scandir(target) as it:
                for entry in it:
                    if entry.is_symlink():
                        continue
                    p = Path(entry.path)
                    if _is_denied(p, home_resolved):
                        continue
                    if entry.is_dir():
                        if entry.name in _SKIP_DIRS:
                            continue
                        st = entry.stat()
                        entries.append(
                            {
                                "name": entry.name,
                                "path": str(p),
                                "rel_path": str(p.relative_to(home_resolved)),
                                "kind": "dir",
                                "size": 0,
                                "mtime": st.st_mtime,
                                "preview_kind": "dir",
                            }
                        )
                    elif entry.is_file():
                        st = entry.stat()
                        kind, _ = _preview_kind(p)
                        entries.append(
                            {
                                "name": entry.name,
                                "path": str(p),
                                "rel_path": str(p.relative_to(home_resolved)),
                                "kind": "file",
                                "size": st.st_size,
                                "mtime": st.st_mtime,
                                "preview_kind": kind,
                            }
                        )
        except OSError as exc:
            raise LookupError("Directory unreadable") from exc
        entries.sort(key=lambda item: (0 if item["kind"] == "dir" else 1, -item["mtime"], item["name"].casefold()))
        entries = entries[:MAX_TREE_ENTRIES]

    return {"dir": rel_clean, "parent": parent, "entries": entries}


def build_preview_payload(profile_home: Path, raw_path: str) -> tuple[dict[str, Any], str]:
    target = resolve_readable_file(profile_home, raw_path)
    st = target.stat()
    etag = _etag(st)
    kind, language = _preview_kind(target)
    mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    base: dict[str, Any] = {
        "name": target.name,
        "path": str(target),
        "kind": kind,
        "language": language,
        "mime": mime,
        "size": st.st_size,
        "mtime": st.st_mtime,
        "truncated": False,
        "content": "",
        "toc": [],
    }
    if kind == "markdown":
        raw = target.read_bytes()[: MAX_MARKDOWN_BYTES + 1]
        truncated = len(raw) > MAX_MARKDOWN_BYTES
        text = raw[:MAX_MARKDOWN_BYTES].decode("utf-8", errors="replace")
        base["content"] = text
        base["truncated"] = truncated
        base["toc"] = _extract_toc(text)
    elif kind == "html":
        raw = target.read_bytes()[: MAX_MARKDOWN_BYTES + 1]
        base["truncated"] = len(raw) > MAX_MARKDOWN_BYTES
        base["content"] = raw[:MAX_MARKDOWN_BYTES].decode("utf-8", errors="replace")
    elif kind == "code":
        raw = target.read_bytes()[: MAX_CODE_BYTES + 1]
        base["truncated"] = len(raw) > MAX_CODE_BYTES
        base["content"] = raw[:MAX_CODE_BYTES].decode("utf-8", errors="replace")
    return base, etag


def mount(api: APIRouter, Home):
    @api.get("/files/tree")
    def tree(home: Home, dir: str = "", q: str = ""):
        try:
            return list_workspace_tree(home, dir, q)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    @api.get("/files/preview")
    def preview(request: Request, response: Response, home: Home, path: str):
        try:
            payload, etag = build_preview_payload(home, path)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "private, max-age=60"})
        response.headers["ETag"] = etag
        response.headers["Cache-Control"] = "private, max-age=60"
        return payload

    @api.get("/files/raw")
    def raw(request: Request, home: Home, path: str, base: str = ""):
        try:
            target = resolve_readable_file(home, path, base=base)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        st = target.stat()
        etag = _etag(st)
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "private, max-age=300"})
        mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        # Prevent active HTML/SVG script execution if opened directly via raw URL.
        if mime in ("text/html", "image/svg+xml"):
            mime = "text/plain; charset=utf-8" if mime == "text/html" else "image/svg+xml"
        headers = {
            "ETag": etag,
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        }
        return FileResponse(target, media_type=mime, headers=headers)
