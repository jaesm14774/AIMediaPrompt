#!/usr/bin/env python3
"""
Prompt 生命週期管理 / Prompt lifecycle manager

每個產出都必須在 Prompt/Image 或 Prompt/Video 有對應檔案，並只會處於三種狀態之一：

    pending   Prompt/{Image,Video}/<name>.md           產出後、Discord 審核前
    shared    Prompt/{Image,Video}/shared/<name>.md    審核通過且發布完成
    abandon   Prompt/{Image,Video}/abandon/<name>.md   審核被退回

對應的 Post 教學文同步移動：Post/（或 Post/Test/）→ Post/shared/ 或 Post/abandon/。
所有狀態變更都會寫進 data/review_log.jsonl（含退回原因），供每日靈感引擎避開雷區。

用法 / Usage:
    python scripts/prompt_lifecycle.py status
    python scripts/prompt_lifecycle.py audit
    python scripts/prompt_lifecycle.py ensure "名稱" [--type image|video]
    python scripts/prompt_lifecycle.py approve "名稱" [--reviewer discord-user]
    python scripts/prompt_lifecycle.py reject  "名稱" --reason "概念太普通" [--reviewer ...]
    python scripts/prompt_lifecycle.py restore "名稱"        # abandon / shared → pending

Discord 端（Bot / Webhook / 手動）審核後，只需呼叫 approve / reject 即可。
"""

import argparse
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROMPT_ROOT = PROJECT_ROOT / "Prompt"
POST_ROOT = PROJECT_ROOT / "Post"
LOCAL_MEDIA = PROJECT_ROOT / "Local_Media"
REVIEW_LOG = PROJECT_ROOT / "data" / "review_log.jsonl"

MEDIA_DIRS = {"image": "Image", "video": "Video"}
STATES = ("pending", "shared", "abandon")
DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}-(.+)$")


# ---------------------------------------------------------------- 路徑工具 ---

def _find_subdir(parent: Path, name: str) -> Path:
    """大小寫不敏感地找子資料夾（相容舊的 Shared），找不到則回傳小寫路徑（尚未建立）。"""
    if parent.exists():
        for child in parent.iterdir():
            if child.is_dir() and child.name.lower() == name.lower():
                return child
    return parent / name.lower()


def prompt_dir(media_type: str, state: str) -> Path:
    base = PROMPT_ROOT / MEDIA_DIRS[media_type]
    return base if state == "pending" else _find_subdir(base, state)


def post_dirs(state: str) -> List[Path]:
    """Post 各狀態的資料夾；pending 包含 Post/ 根目錄與 Post/Test/（草稿）。"""
    if state == "pending":
        return [POST_ROOT, POST_ROOT / "Test"]
    return [_find_subdir(POST_ROOT, state)]


def strip_date(stem: str) -> str:
    m = DATE_PREFIX.match(stem)
    return m.group(1) if m else stem


def is_comedy_output(folder: Path) -> bool:
    """comedy-video skill 的成品（comedy/ 子資料夾或 final_comedy*.mp4）由劇本逐幕生成，本來就沒有 Prompt Template。"""
    return (folder / "comedy").is_dir() or any(folder.glob("final_comedy*.mp4"))


def list_md(folder: Path) -> List[Path]:
    if not folder.exists():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix == ".md")


def all_prompts() -> List[Tuple[Path, str, str]]:
    """回傳 [(路徑, media_type, state)]"""
    out = []
    for media_type in MEDIA_DIRS:
        for state in STATES:
            for p in list_md(prompt_dir(media_type, state)):
                out.append((p, media_type, state))
    return out


def all_posts() -> List[Tuple[Path, str]]:
    out = []
    for state in STATES:
        for folder in post_dirs(state):
            for p in list_md(folder):
                out.append((p, state))
    return out


# ---------------------------------------------------------------- 比對工具 ---

def resolve_prompt(name: str, media_type: Optional[str], states: Tuple[str, ...]) -> Tuple[Path, str, str]:
    """用名稱（可含日期前綴、可為部分字串）找出唯一的 Prompt 檔。"""
    key = strip_date(Path(name).stem if name.endswith(".md") else name)
    candidates = [
        (p, t, s) for (p, t, s) in all_prompts()
        if s in states and (media_type is None or t == media_type)
    ]
    exact = [c for c in candidates if c[0].stem == key]
    if len(exact) == 1:
        return exact[0]
    partial = exact or [c for c in candidates if key in c[0].stem]
    if len(partial) == 1:
        return partial[0]
    if not partial:
        raise SystemExit(f"[Error] 找不到 Prompt / Prompt not found: {name}（狀態 {'/'.join(states)}）")
    names = "\n  ".join(str(c[0].relative_to(PROJECT_ROOT)) for c in partial)
    raise SystemExit(f"[Error] 名稱不唯一，請給更完整的名稱 / Ambiguous name:\n  {names}")


def find_posts(prompt_stem: str, states: Tuple[str, ...]) -> List[Tuple[Path, str]]:
    return [(p, s) for (p, s) in all_posts() if s in states and strip_date(p.stem) == prompt_stem]


# ---------------------------------------------------------------- 移動邏輯 ---

def _log(entry: Dict) -> None:
    REVIEW_LOG.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": datetime.now().isoformat(timespec="seconds"), **entry}
    with REVIEW_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _move(src: Path, dst_dir: Path, force: bool, dry_run: bool) -> Path:
    dst = dst_dir / src.name
    if dst.exists():
        if not force:
            raise SystemExit(f"[Error] 目標已存在，加 --force 覆蓋 / Target exists: {dst.relative_to(PROJECT_ROOT)}")
        if not dry_run:
            dst.unlink()
    print(f"[{'Dry-run' if dry_run else 'Move'}] {src.relative_to(PROJECT_ROOT)} → {dst.relative_to(PROJECT_ROOT)}")
    if not dry_run:
        dst_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
    return dst


def transition(
    name: str,
    to_state: str,
    media_type: Optional[str] = None,
    reason: str = "",
    reviewer: str = "",
    source: str = "cli",
    force: bool = False,
    dry_run: bool = False,
) -> Dict:
    """把 Prompt（與對應的 Post）移到 to_state，並寫入審核紀錄。"""
    from_states = {
        "shared": ("pending",),
        "abandon": ("pending", "shared"),
        "pending": ("shared", "abandon"),
    }[to_state]
    prompt_path, mtype, from_state = resolve_prompt(name, media_type, from_states)
    stem = prompt_path.stem

    moved = [_move(prompt_path, prompt_dir(mtype, to_state), force, dry_run)]
    for post_path, _ in find_posts(stem, from_states):
        target_dir = post_dirs(to_state)[0]
        moved.append(_move(post_path, target_dir, force, dry_run))

    if not dry_run:
        _log({
            "action": {"shared": "approve", "abandon": "reject", "pending": "restore"}[to_state],
            "name": stem, "type": mtype, "from": from_state, "to": to_state,
            "reason": reason, "reviewer": reviewer, "source": source,
        })
    return {"name": stem, "type": mtype, "from": from_state, "to": to_state,
            "moved": [str(m.relative_to(PROJECT_ROOT)) for m in moved]}


def move_to_shared(post_path: Optional[Path], prompt_path: Optional[Path], media_type: Optional[str],
                   source: str = "publish_to_social") -> None:
    """給 publish_to_social.py 使用：發布成功後移到 shared/（覆蓋同名舊檔，與舊行為一致）。"""
    if prompt_path and prompt_path.exists():
        mtype = media_type or ("video" if "Video" in prompt_path.parts else "image")
        transition(prompt_path.stem, "shared", mtype, source=source, force=True)
        return
    # 沒有 Prompt 檔時（理應不會發生），至少把 Post 移走並留紀錄
    if post_path and post_path.exists():
        _move(post_path, post_dirs("shared")[0], force=True, dry_run=False)
        _log({"action": "approve", "name": strip_date(post_path.stem), "type": media_type or "unknown",
              "from": "pending", "to": "shared", "reason": "no prompt file", "source": source})


# ------------------------------------------------------------------ 指令 ---

def cmd_status(_args) -> int:
    print(f"{'':8}{'pending':>9}{'shared':>9}{'abandon':>9}")
    for mtype in MEDIA_DIRS:
        counts = [len(list_md(prompt_dir(mtype, s))) for s in STATES]
        print(f"{mtype:8}{counts[0]:>9}{counts[1]:>9}{counts[2]:>9}")
    post_counts = [sum(len(list_md(d)) for d in post_dirs(s)) for s in STATES]
    print(f"{'post':8}{post_counts[0]:>9}{post_counts[1]:>9}{post_counts[2]:>9}")
    return 0


def cmd_audit(args) -> int:
    issues: List[str] = []
    prompts = all_prompts()
    by_stem: Dict[str, List[Tuple[Path, str, str]]] = {}
    for item in prompts:
        by_stem.setdefault(item[0].stem, []).append(item)

    # 1. 每篇 Post 都要有對應 Prompt，且狀態一致
    for post_path, p_state in all_posts():
        if p_state == "shared" and not args.all:
            continue  # 歷史已發布內容（2026-01 前的英文檔名等）預設不檢查，--all 才含
        stem = strip_date(post_path.stem)
        matches = by_stem.get(stem, [])
        rel = post_path.relative_to(PROJECT_ROOT)
        if not matches:
            issues.append(f"Post 沒有對應 Prompt / orphan post: {rel}")
        elif all(m[2] != p_state for m in matches):
            states = ",".join(sorted({m[2] for m in matches}))
            issues.append(f"Post 狀態({p_state})與 Prompt 狀態({states})不一致: {rel}")

    # 2. Local_Media 資料夾要有 Prompt
    if LOCAL_MEDIA.exists():
        for d in sorted(p for p in LOCAL_MEDIA.iterdir() if p.is_dir()):
            if strip_date(d.name) not in by_stem and not is_comedy_output(d):
                issues.append(f"Local_Media 沒有對應 Prompt / media without prompt: {d.relative_to(PROJECT_ROOT)}")

    # 3. 同類型、同名 Prompt 出現在多個狀態（image 與 video 同名是合法的）
    for stem, items in by_stem.items():
        for mtype in MEDIA_DIRS:
            same = [i for i in items if i[1] == mtype]
            if len(same) > 1:
                where = ", ".join(str(i[0].relative_to(PROJECT_ROOT)) for i in same)
                issues.append(f"同名 Prompt 出現在多個狀態 / duplicate: {where}")

    # 4. 舊流程殘留
    legacy_test = PROJECT_ROOT / "Test"
    if legacy_test.exists() and list_md(legacy_test):
        issues.append("Test/ 內仍有 Prompt（新流程應直接寫入 Prompt/Image|Video/）")
    for mtype in MEDIA_DIRS:
        base = PROMPT_ROOT / MEDIA_DIRS[mtype]
        for child in base.iterdir() if base.exists() else []:
            if child.is_dir() and child.name.lower() in ("shared", "abandon") and child.name not in ("shared", "abandon"):
                issues.append(f"資料夾大小寫不一致 / casing: {child.relative_to(PROJECT_ROOT)}")

    if issues:
        print(f"[Audit] 發現 {len(issues)} 個問題 / issues:")
        for i in issues:
            print(f"  - {i}")
        return 1
    print("[Audit] OK：所有產出都有對應 Prompt，狀態一致。")
    return 0


def cmd_ensure(args) -> int:
    path, mtype, state = resolve_prompt(args.name, args.type, ("pending", "shared", "abandon"))
    rel = path.relative_to(PROJECT_ROOT)
    if state != "pending":
        print(f"[Warn] Prompt 已在 {state}: {rel}")
    print(f"[OK] {mtype} prompt: {rel}")
    return 0


def _transition_cmd(args, to_state: str) -> int:
    if to_state == "abandon" and not args.reason:
        raise SystemExit("[Error] 退回必須附上 --reason（會寫入 review_log，供靈感引擎避雷）")
    result = transition(
        args.name, to_state, args.type,
        reason=getattr(args, "reason", "") or "", reviewer=args.reviewer or "",
        source=args.source, force=args.force, dry_run=args.dry_run,
    )
    print(f"[OK] {result['name']} ({result['type']}): {result['from']} → {result['to']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Prompt 生命週期：pending / shared / abandon")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="各狀態數量").set_defaults(func=cmd_status)
    audit = sub.add_parser("audit", help="檢查 Post/媒體是否都有對應 Prompt、狀態是否一致")
    audit.add_argument("--all", action="store_true", help="連歷史已發布（shared）的 Post 一起檢查")
    audit.set_defaults(func=cmd_audit)

    for cmd, help_text in [("ensure", "確認產出已有對應 Prompt 檔（pipeline 結尾必跑）"),
                           ("approve", "審核通過並發布完成 → shared/"),
                           ("reject", "審核退回 → abandon/"),
                           ("restore", "從 shared/abandon 還原到待審")]:
        p = sub.add_parser(cmd, help=help_text)
        p.add_argument("name", help="Prompt 名稱（可含日期前綴或部分字串）")
        p.add_argument("--type", choices=list(MEDIA_DIRS), help="image / video（名稱重複時用來區分）")
        if cmd != "ensure":
            p.add_argument("--reviewer", help="審核者（如 Discord 使用者名稱）")
            p.add_argument("--source", default="cli", help="來源（cli / discord）")
            p.add_argument("--force", action="store_true", help="目標已存在時覆蓋")
            p.add_argument("--dry-run", action="store_true")
        if cmd == "reject":
            p.add_argument("--reason", help="退回原因（必填）")

    args = parser.parse_args()
    if args.cmd == "ensure":
        return cmd_ensure(args)
    if args.cmd in ("approve", "reject", "restore"):
        return _transition_cmd(args, {"approve": "shared", "reject": "abandon", "restore": "pending"}[args.cmd])
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
