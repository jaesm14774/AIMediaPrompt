#!/usr/bin/env python3
"""每日變現貼文流程的單一入口。流程與規則見 .claude/skills/daily-post/SKILL.md。

  new      建立貼文工作區
  image    用 gflow 生成一個 round（同一 prompt × N 張）
  video    用已核准圖片當 start frame 生成影片
  review   登記審核分數與硬傷（由審核者逐張看圖後呼叫）
  approve  核准全數通過的 round，鎖定 master_prompt
  compose  產生 FB / X 文案與 Prompt Card
  publish  preview / check / submit（submit 必須帶 preview 印出的 --confirm 指紋）
  status   看工作區現況
  pack-init / pack-version / pack-fill / pack-status   模板包：一個模板 + 4 個填空
  discord  ensure | send --send POST | serve：常駐監聽 Discord 按鈕；按「通過並發布」才會真的發出
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from daily import compose, discord_review, flow, manifest, pack, publish  # noqa: E402


def _prompt(args: argparse.Namespace) -> str:
    if args.prompt_file:
        return Path(args.prompt_file).read_text(encoding="utf-8").strip()
    if args.prompt:
        return args.prompt.strip()
    raise manifest.ManifestError("需要 --prompt 或 --prompt-file")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("new")
    p.add_argument("slug")
    p.add_argument("--title", required=True)
    p.add_argument("--date")

    for name in ("image", "video"):
        p = sub.add_parser(name)
        p.add_argument("post")
        p.add_argument("--prompt")
        p.add_argument("--prompt-file")
        p.add_argument("--aspect")
        p.add_argument("--model")
        p.add_argument("--project", default="")
        if name == "image":
            p.add_argument("-n", "--count", type=int, default=manifest.SAMPLES_PER_ROUND)
            p.add_argument("--backend", choices=["gflow", "krea"], default="gflow")
            p.add_argument("--ref")
            p.add_argument("--variant", help="模板包的變體名稱：prompt 由模板+填空產生，不接受手寫")
        else:
            p.add_argument("--start-frame", required=True)
            p.add_argument("--seconds", type=int, default=8)
            p.add_argument("--resolution", default="360p")

    p = sub.add_parser("pack-init")
    p.add_argument("post")
    p.add_argument("--template-file", required=True)
    p.add_argument("--fills-file", required=True, help="JSON：[{name,label,values:{slot:value}}]")

    p = sub.add_parser("pack-version")
    p.add_argument("post")
    p.add_argument("--template-file", required=True)

    p = sub.add_parser("pack-fill")
    p.add_argument("post")
    p.add_argument("name")
    p.add_argument("--values", required=True, help="JSON：只列要改的空格")

    p = sub.add_parser("pack-swap")
    p.add_argument("post")
    p.add_argument("old")
    p.add_argument("--fill-file", required=True, help="JSON：{name,label,values}")

    sub.add_parser("pack-status").add_argument("post")
    sub.add_parser("pack-verify").add_argument("post")

    p = sub.add_parser("discord")
    p.add_argument("action", choices=["serve", "send", "ensure"])
    p.add_argument("--send", help="要送審的貼文工作區（serve 或 send 用）")

    p = sub.add_parser("review")
    p.add_argument("post")
    p.add_argument("--round", required=True)
    p.add_argument("--sample", type=int, required=True)
    p.add_argument("--scores", required=True, help='JSON，例如 {"stop_scroll":9,...}')
    p.add_argument("--hard-fail", action="append", default=[])
    p.add_argument("--notes", default="")
    p.add_argument("--reviewer", default="")
    p.add_argument("--fixes", default="[]", help='JSON：[{"target":"template|fill:<名稱>","replace":"原句","with":"新句"}]')

    p = sub.add_parser("approve")
    p.add_argument("post")
    p.add_argument("--round")
    p.add_argument("--pack", action="store_true", help="核准模板包（4 個變體都過關）")

    for name in ("compose", "compose-groups", "status"):
        sub.add_parser(name).add_argument("post")

    p = sub.add_parser("publish")
    p.add_argument("post")
    p.add_argument("--mode", choices=["preview", "check", "submit"], default="preview")
    p.add_argument("--confirm", default="")
    p.add_argument("--platform", action="append", choices=list(publish.ALL_PLATFORMS))

    args = parser.parse_args(argv)
    try:
        if args.cmd == "new":
            print(manifest.create(args.slug, args.title, date=args.date))
            return 0
        if args.cmd == "discord":
            if args.action == "ensure":
                print(json.dumps(discord_review.ensure_listener()))
            elif args.action == "send":
                if not args.send:
                    raise manifest.ManifestError("send 需要 --send <貼文>")
                discord_review.serve(manifest.post_dir(args.send), listen=False)  # 送完就結束；常駐程序 20 秒內掛上按鈕
            else:
                discord_review.serve(manifest.post_dir(args.send) if args.send else None)
            return 0
        directory = manifest.post_dir(args.post)
        data = manifest.load(directory)
        if args.cmd == "pack-init":
            fills = json.loads(Path(args.fills_file).read_text(encoding="utf-8"))
            pack.init(data, Path(args.template_file).read_text(encoding="utf-8").strip(), fills)
            manifest.save(directory, data)
            print(json.dumps({"slots": data["pack"]["slots"], "variants": [f["name"] for f in data["pack"]["fills"]]},
                             ensure_ascii=False))
        elif args.cmd == "pack-version":
            version = pack.new_version(data, Path(args.template_file).read_text(encoding="utf-8").strip())
            manifest.save(directory, data)
            print(version)
        elif args.cmd == "pack-fill":
            pack.edit_fill(data, args.name, json.loads(args.values))
            manifest.save(directory, data)
            print(pack.variant_prompt(data, args.name))
        elif args.cmd == "pack-swap":
            pack.swap_variant(data, args.old, json.loads(Path(args.fill_file).read_text(encoding="utf-8")))
            manifest.save(directory, data)
            print(json.dumps(pack.status(data)["variants"][0:0] or "ok"))
        elif args.cmd == "pack-verify":
            fb = directory / "out" / "facebook.txt"
            rows = pack.verify(data, fb.read_text(encoding="utf-8") if fb.is_file() else None)
            print(json.dumps({"ok": True, "images": rows}, ensure_ascii=False, indent=2))
        elif args.cmd == "pack-status":
            print(json.dumps(pack.status(data), ensure_ascii=False, indent=2))
        elif args.cmd == "image":
            if args.variant:
                args.prompt = args.prompt_file = None
            rnd = flow.generate_image(
                directory, "" if args.variant else _prompt(args), model=args.model or "nano2", aspect=args.aspect or flow.DEFAULT_ASPECT,
                count=1 if args.variant and args.count == manifest.SAMPLES_PER_ROUND else args.count,
                reference=args.ref, project=args.project, backend=args.backend, variant=args.variant)
            print(json.dumps(rnd, ensure_ascii=False, indent=2))
        elif args.cmd == "video":
            rnd = flow.generate_video(
                directory, _prompt(args), start_frame=args.start_frame, model=args.model or "omni-1.2",
                seconds=args.seconds, aspect=args.aspect or "9:16", resolution=args.resolution, project=args.project)
            print(json.dumps(rnd, ensure_ascii=False, indent=2))
        elif args.cmd == "review":
            review = manifest.record_review(data, args.round, args.sample, json.loads(args.scores), args.hard_fail,
                                            args.notes, args.reviewer, json.loads(args.fixes))
            manifest.save(directory, data)
            print(json.dumps(review, ensure_ascii=False, indent=2))
        elif args.cmd == "approve":
            files = pack.approve(data) if args.pack else manifest.approve_round(data, args.round)
            manifest.save(directory, data)
            print(json.dumps({"approved": files, "master_prompt": data["master_prompt"]}, ensure_ascii=False, indent=2))
        elif args.cmd == "compose":
            result = compose.compose(directory)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.cmd == "compose-groups":
            print(json.dumps(compose.compose_groups(directory), ensure_ascii=False, indent=2))
        elif args.cmd == "publish":
            platforms = tuple(args.platform) if args.platform else None
            print(json.dumps(publish.run(directory, mode=args.mode, confirm=args.confirm, platforms=platforms),
                             ensure_ascii=False, indent=2))
        elif args.cmd == "status":
            summary = {
                "title": data["title"], "spent": data["spent"], "budget": data["budget"],
                "prompts_used": len(manifest.distinct_prompts(data)),
                "rounds": [{"id": r["id"], "kind": r["kind"], "passed": r["passed"],
                            "means": [s["review"]["mean"] if s["review"] else None for s in r["samples"]]}
                           for r in data["rounds"]],
                "approved_round": data.get("approved_round"),
                "pack": pack.status(data) if data.get("pack") else None,
                "review": (data.get("review") or {}).get("status"),
                "publish": [{"platform": x["platform"], "status": x["status"]} for x in data.get("publish", [])],
            }
            print(json.dumps(summary, ensure_ascii=False, indent=2))
    except manifest.ManifestError as exc:
        print(f"[BLOCKED] {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
