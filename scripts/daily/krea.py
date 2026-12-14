"""Krea 2 Turbo（本機 ComfyUI）後端：沿用 mediaoverload 驗證過的工作流，不另造一份。

只負責「提交 → 等待 → 取回圖片」；登記、預算、審核閘門都在 flow.py / manifest.py，與 gflow 後端完全相同。
不呼叫 /free，不重啟 ComfyUI（那是使用者的共用服務）；失敗就回報，不自動重試。
"""
from __future__ import annotations

import copy
import json
import os
import random
import time
import uuid
from pathlib import Path

import requests

from . import manifest

COMFY_URL = os.getenv("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")
WORKFLOW = Path(os.getenv(
    "KREA2_WORKFLOW",
    r"C:\Users\jaesm14774\Desktop\self_project\mediaoverload\configs\workflow\krea2_turbo.json"))
# 3:4 直式（與 gflow 的 3:4 同比例）。8GB 顯卡先用 768x1024，之後可用 KREA2_SIZE=WxH 覆寫。
SIZES = {"3:4": (768, 1024), "4:3": (1024, 768), "1:1": (1024, 1024), "9:16": (576, 1024), "16:9": (1024, 576)}
TIMEOUT_SECONDS = 600


def _size(aspect: str) -> tuple[int, int]:
    override = os.getenv("KREA2_SIZE", "")
    if override:
        w, h = override.lower().split("x")
        return int(w), int(h)
    if aspect not in SIZES:
        raise manifest.ManifestError(f"Krea 後端不支援比例：{aspect}")
    return SIZES[aspect]


def build_workflow(prompt: str, *, width: int, height: int, seed: int, prefix: str) -> dict:
    wf = copy.deepcopy(json.loads(WORKFLOW.read_text(encoding="utf-8")))
    wf["4"]["inputs"]["value"] = " ".join(prompt.split())
    wf["7"]["inputs"]["value"] = width
    wf["8"]["inputs"]["value"] = height
    wf["10"]["inputs"]["seed"] = seed
    wf["12"]["inputs"]["filename_prefix"] = prefix
    return wf


def generate(prompt: str, *, aspect: str, count: int, out_dir: Path) -> list[Path]:
    """依序出 count 張（每張不同 seed），回傳實際取回的檔案。"""
    try:
        requests.get(f"{COMFY_URL}/system_stats", timeout=5).raise_for_status()
    except requests.RequestException as exc:
        raise manifest.ManifestError(f"ComfyUI 不可用（{COMFY_URL}）：{exc}") from exc
    width, height = _size(aspect)
    out_dir.mkdir(parents=True, exist_ok=True)
    produced: list[Path] = []
    for i in range(1, count + 1):
        seed = random.randint(1, 2**31 - 1)
        wf = build_workflow(prompt, width=width, height=height, seed=seed, prefix=f"daily_{uuid.uuid4().hex[:8]}")
        print(f"[krea2] {i}/{count} {width}x{height} seed={seed}", flush=True)
        resp = requests.post(f"{COMFY_URL}/prompt", timeout=30,
                             # mediaoverload_guard：有標記的請求要換模型時會被拒絕（409），不會疊載進同一個
                             # 行程（本機會藍屏）。這裡不重啟共用的 ComfyUI，被拒就回報失敗。
                             json={"prompt": wf, "client_id": uuid.uuid4().hex, "mediaoverload_pipeline": True})
        if resp.status_code != 200:
            print(f"[krea2] 提交失敗 HTTP {resp.status_code}: {resp.text[:300]}")
            continue
        prompt_id = resp.json()["prompt_id"]
        deadline = time.monotonic() + TIMEOUT_SECONDS
        entry = None
        while time.monotonic() < deadline:
            history = requests.get(f"{COMFY_URL}/history/{prompt_id}", timeout=15).json()
            if prompt_id in history:
                entry = history[prompt_id]
                break
            time.sleep(2)
        if entry is None or entry.get("status", {}).get("status_str") == "error":
            print(f"[krea2] 第 {i} 張失敗或逾時：{json.dumps(entry or {}, ensure_ascii=False)[:300]}")
            continue
        for node in entry["outputs"].values():
            for img in node.get("images", []):
                data = requests.get(f"{COMFY_URL}/view", params={
                    "filename": img["filename"], "subfolder": img.get("subfolder", ""), "type": img.get("type", "output")},
                    timeout=60)
                data.raise_for_status()
                target = out_dir / f"krea_{i}_{img['filename']}"
                target.write_bytes(data.content)
                produced.append(target)
    return produced
