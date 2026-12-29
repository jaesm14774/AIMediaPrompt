#!/usr/bin/env python3
"""每日變現貼文流程的單一入口。流程與規則見 .claude/skills/daily-post/SKILL.md。

  new      建立貼文工作區
  image    用 gflow 生成一個 round（同一 prompt × N 張）
  video    用已核准圖片當 start frame 生成影片（模板包用 --variant，prompt 由動作模板+填空產生）
  frames   抽影片影格給作者自己先看（不花點數；影片不做 AI 審核）
  compile  把核准的片段接成發布用 mp4（不花點數）
  review   登記審核分數與硬傷（由審核者逐張看圖後呼叫）
  approve  核准全數通過的 round，鎖定 master_prompt
  compose  產生 FB / X 文案與 Prompt Card
  publish  preview / check / submit（submit 必須帶 preview 印出的 --confirm 指紋）
  status   看工作區現況
  todo     最近幾天還沒做完的事（沒做完的 Reel、退回沒重做、做好沒送審、發布待處理）；開新題材前先跑
  pack-init / pack-version / pack-fill / pack-status   模板包：一個模板 + 4 個填空（影片包 --video 是 2 個）
  pack-pick    選一張交給使用者決定（AI 沒過後多生的那張；影片包的每張首幀）
  pack-motion  登記／改版影片動作模板（有登記就是影片包）
  db       sync | status | restore NAME：MySQL 紀錄（平常每次存檔自動寫入；見 docs/database.md）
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

from daily import compose, db, discord_review, flow, manifest, pack, publish, todo, video  # noqa: E402


def _prompt(args: argparse.Namespace) -> str:
    if args.prompt_file:
        return Path(args.prompt_file).read_text(encoding="utf-8").strip()
    if args.prompt:
        return args.prompt.strip()
    raise manifest.ManifestError("需要 --prompt 或 --prompt-file")


def _check_group_card(data: dict) -> None:
    """圖片包且有設定社團時，模板與填空要塞得進社團圖解卡；放不下就不存檔。"""
    if publish.GROUPS and not pack.is_video_kind(data):
        compose.check_group_card_fits(data["pack"])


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
            p.add_argument("--import-dir", help="匯入使用者在 Flow 網頁（nano3）用同一段 prompt 生好的圖片資料夾；"
                                                "不呼叫 gflow／Krea，其餘輪數、預算、審核關卡完全相同")
            p.add_argument("--ref", help="參考圖（i2i，只有 gflow）；模板包多生的那張可用它保留原圖、只改指定處")
            p.add_argument("--variant", help="模板包的變體名稱：prompt 由模板+填空產生，不接受手寫；"
                                             "每個變體 1 張，AI 審核沒過才多生 1 張（跨模板版本一起算）")
        else:
            p.add_argument("--start-frame")
            p.add_argument("--variant", help="模板包的變體名稱：起始圖與 prompt 由工作區決定")
            p.add_argument("--import-file", help="匯入使用者在 Flow 網頁用同一段 prompt（veo-lite i2v）生好的 mp4；"
                                                 "不呼叫 gflow，預算與審核關卡完全相同")
            p.add_argument("--seconds", type=int, default=8)
            p.add_argument("--resolution", help="只有 omni 有效；模板包預設 720p，其他 360p")

    p = sub.add_parser("pack-motion")
    p.add_argument("post")
    p.add_argument("--template-file")
    p.add_argument("--fills-file", help="JSON：{變體名:{影片專屬空格:值}}")
    p.add_argument("--drop", action="store_true", help="放棄影片，照圖片包發")

    p = sub.add_parser("frames")
    p.add_argument("post")
    p.add_argument("--round", required=True)
    p.add_argument("--out", required=True, help="影格輸出資料夾（檔名 1.jpg..，不透露題材）")

    p = sub.add_parser("compile")
    p.add_argument("post")
    p.add_argument("--music", nargs="+", help="配樂檔：給 1 個鋪滿整支，或每段片段各 1 個（照核准順序）；混在原音效下面")

    p = sub.add_parser("pack-init")
    p.add_argument("post")
    p.add_argument("--template-file", required=True)
    p.add_argument("--fills-file", required=True, help="JSON：[{name,label,values:{slot:value}}]")
    p.add_argument("--signature-file", required=True,
                   help="JSON 特色卡：{series,medium,palette,light,framing,anchor}；後五項要逐字寫在模板裡")
    p.add_argument("--video", action="store_true",
                   help="建立影片包：剛好 2 組填空（2 張首幀 → Discord 驗證 → 2 支片 → Discord 終審）；沒加就是圖片包（≥4 組）")

    p = sub.add_parser("pack-version")
    p.add_argument("post")
    p.add_argument("--template-file", required=True)
    p.add_argument("--signature-file", help="選填：換一張新的特色卡；不給就沿用舊的，新模板仍要帶著它")

    p = sub.add_parser("pack-fill")
    p.add_argument("post")
    p.add_argument("name")
    p.add_argument("--values", required=True, help="JSON：只列要改的空格（影片專屬空格也在這裡改）")

    p = sub.add_parser("pack-swap")
    p.add_argument("post")
    p.add_argument("old")
    p.add_argument("--fill-file", required=True, help="JSON：{name,label,values}")

    p = sub.add_parser("pack-pick", help="選一張交給使用者在 Discord 看（不經 AI 評分）：AI 沒過、重生後的那張；影片包的每張首幀")
    p.add_argument("post")
    p.add_argument("variant")
    p.add_argument("--round", required=True)
    p.add_argument("--sample", type=int, default=1)
    p.add_argument("--note", default="", help="給使用者看的一句話；沒寫就自動帶 AI 沒過的原因")

    p = sub.add_parser("pack-override", help="使用者指名放行一張被 AI 審核退回的樣本（需附原因，送審時會公開）")
    p.add_argument("post")
    p.add_argument("variant")
    p.add_argument("--round", required=True)
    p.add_argument("--sample", type=int, default=1)
    p.add_argument("--reason", required=True)

    sub.add_parser("pack-status").add_argument("post")
    sub.add_parser("pack-verify").add_argument("post")

    p = sub.add_parser("discord")
    p.add_argument("action", choices=["serve", "send", "ensure"])
    p.add_argument("--send", help="要送審的貼文工作區（serve 或 send 用）")
    p.add_argument("--stage", choices=["final", "frames"], default="final",
                   help="frames＝影片包的首幀驗證（使用者接受才准生影片）；final＝終審（通過才發布）")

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
    p.add_argument("--pack", action="store_true", help="核准模板包（每個變體都有要送的那張；影片包要首幀已被使用者接受）")
    p.add_argument("--video", action="store_true", help="核准影片（每一組填空都有片段）")

    for name in ("compose", "compose-groups", "status"):
        sub.add_parser(name).add_argument("post")

    p = sub.add_parser("publish")
    p.add_argument("post")
    p.add_argument("--mode", choices=["preview", "check", "submit"], default="preview")
    p.add_argument("--confirm", default="")
    p.add_argument("--platform", action="append", choices=list(publish.ALL_PLATFORMS))

    sub.add_parser("publish-due", help="排程器用：送出已到期的排程社團（只發 Discord 核准過的同一份內容）")

    p = sub.add_parser("db", help="MySQL 紀錄：sync 補齊落差、status 看筆數與未同步的貼文、restore 從資料庫寫回不見的檔案、import-legacy 把 Prompt/ 舊頁面收進模板庫")
    p.add_argument("action", choices=["sync", "status", "restore", "import-legacy"])
    p.add_argument("name", nargs="?", help="restore 用：貼文資料夾名稱，或文件路徑（例如 Radar/log.md）")

    p = sub.add_parser("todo")
    p.add_argument("--days", type=int, default=todo.DEFAULT_DAYS)
    p.add_argument("--drop", metavar="POST", help="放棄一包，之後不再列入清單")
    p.add_argument("--reason", default="", help="--drop 的原因（必填）")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "new":
            print(manifest.create(args.slug, args.title, date=args.date))
            return 0
        if args.cmd == "db":
            if args.action == "restore" and not args.name:
                raise manifest.ManifestError("restore 需要貼文資料夾名稱或文件路徑")
            result = {"sync": db.sync, "status": db.status, "restore": lambda: db.restore(args.name),
                      "import-legacy": db.import_legacy}[args.action]()
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 1 if args.action == "sync" and result["errors"] else 0
        if args.cmd == "publish-due":
            print(json.dumps(publish.run_all_due(), ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "todo":
            if args.drop:
                todo.drop(manifest.post_dir(args.drop), args.reason)
            print(todo.report(days=args.days))
            return 0
        if args.cmd == "discord":
            if args.action == "ensure":
                print(json.dumps(discord_review.ensure_listener()))
            elif args.action == "send":
                if not args.send:
                    raise manifest.ManifestError("send 需要 --send <貼文>")
                discord_review.serve(manifest.post_dir(args.send), listen=False, stage=args.stage)  # 送完就結束；常駐程序 20 秒內掛上按鈕
            else:
                discord_review.serve(manifest.post_dir(args.send) if args.send else None)
            return 0
        directory = manifest.post_dir(args.post)
        data = manifest.load(directory)
        if args.cmd == "pack-init":
            fills = json.loads(Path(args.fills_file).read_text(encoding="utf-8"))
            signature = json.loads(Path(args.signature_file).read_text(encoding="utf-8"))
            pack.init(data, Path(args.template_file).read_text(encoding="utf-8").strip(), fills, signature,
                      kind="video" if args.video else "image")
            _check_group_card(data)
            manifest.save(directory, data)
            print(json.dumps({"slots": data["pack"]["slots"], "variants": [f["name"] for f in data["pack"]["fills"]]},
                             ensure_ascii=False))
        elif args.cmd == "pack-version":
            signature = (json.loads(Path(args.signature_file).read_text(encoding="utf-8"))
                         if args.signature_file else None)
            version = pack.new_version(data, Path(args.template_file).read_text(encoding="utf-8").strip(), signature)
            _check_group_card(data)
            manifest.save(directory, data)
            print(version)
        elif args.cmd == "pack-fill":
            pack.edit_fill(data, args.name, json.loads(args.values))
            _check_group_card(data)
            manifest.save(directory, data)
            print(pack.variant_prompt(data, args.name))
        elif args.cmd == "pack-pick":
            print(json.dumps(pack.human_pick(data, args.variant, args.round, args.sample, args.note),
                             ensure_ascii=False, indent=2))
            manifest.save(directory, data)
        elif args.cmd == "pack-override":
            print(json.dumps(pack.override(data, args.variant, args.round, args.sample, args.reason),
                             ensure_ascii=False, indent=2))
            manifest.save(directory, data)
        elif args.cmd == "pack-swap":
            pack.swap_variant(data, args.old, json.loads(Path(args.fill_file).read_text(encoding="utf-8")))
            _check_group_card(data)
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
                directory, "" if args.variant else _prompt(args), model=args.model or "nano3", aspect=args.aspect or flow.DEFAULT_ASPECT,
                # 模板包：沒指定 -n 就照批次決定張數（每個變體第 1 批 1 張、AI 沒過才多生 1 張）
                count=pack.next_batch_size(data, args.variant) if args.variant and args.count == manifest.SAMPLES_PER_ROUND
                else args.count,
                reference=args.ref, project=args.project, backend=args.backend, variant=args.variant,
                import_dir=args.import_dir)
            print(json.dumps(rnd, ensure_ascii=False, indent=2))
        elif args.cmd == "video":
            if args.variant:
                rnd = flow.generate_clip(
                    directory, args.variant, model=args.model or flow.PACK_VIDEO_MODEL, seconds=args.seconds,
                    resolution=args.resolution or "720p", project=args.project, import_file=args.import_file)
            else:
                if not args.start_frame:
                    raise manifest.ManifestError("需要 --variant（模板包）或 --start-frame")
                rnd = flow.generate_video(
                    directory, _prompt(args), start_frame=args.start_frame, model=args.model or "omni-1.2",
                    seconds=args.seconds, aspect=args.aspect or "9:16", resolution=args.resolution or "360p",
                    project=args.project)
            print(json.dumps(rnd, ensure_ascii=False, indent=2))
        elif args.cmd == "pack-motion":
            if args.drop:
                pack.drop_motion(data)
                version = "dropped"
            elif not args.template_file:
                raise manifest.ManifestError("需要 --template-file（或 --drop）")
            else:
                fills = json.loads(Path(args.fills_file).read_text(encoding="utf-8")) if args.fills_file else None
                version = pack.set_motion(data, Path(args.template_file).read_text(encoding="utf-8").strip(), fills)
            manifest.save(directory, data)
            print(version)
        elif args.cmd == "frames":
            print(json.dumps(video.round_frames(directory, args.round, Path(args.out)), ensure_ascii=False, indent=2))
        elif args.cmd == "compile":
            music = [Path(m) for m in args.music or []]
            if not music and pack.is_video_kind(data):
                print("[WARN] Reel 沒有帶 --music：接出來的影片沒有配樂（使用者 2026-12-26 要求要有）。"
                      "用 scripts/reel_music.py 合成後重跑 compile。", file=sys.stderr)
            print(json.dumps(video.compile_post(directory, music=music), ensure_ascii=False, indent=2))
        elif args.cmd == "review":
            pack.check_can_review(data, args.round)  # AI 頂多審一次：第 2 批起、影片包一律不收 AI 審核
            review = manifest.record_review(data, args.round, args.sample, json.loads(args.scores), args.hard_fail,
                                            args.notes, args.reviewer, json.loads(args.fixes))
            manifest.save(directory, data)
            print(json.dumps(review, ensure_ascii=False, indent=2))
        elif args.cmd == "approve":
            if args.video:
                files = pack.approve_video(data)
            else:
                files = pack.approve(data, directory) if args.pack else manifest.approve_round(data, args.round)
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
        db.last_error = str(exc)
        print(f"[BLOCKED] {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(db.logged(main, sys.argv[1:]))
