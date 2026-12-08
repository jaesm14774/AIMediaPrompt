"""模板包（template pack）：一個模板 + 至少 4 個填空，產出 4 張「同一公式、不同題材」的圖。

這是 AI Media Prompt 的核心商品形式：讀者拿走的是「公式」，不是單張圖。所以：

* 每個變體的 prompt 一律由 `render(template, fill)` 機械產生，不手寫。貼文宣稱
  「複製模板、換掉 <空格>」就必須是真的；每張圖用的就是你貼出來的那個模板。
* 優化有兩條路：改模板（全部變體重生）或改單一填空（只重生該變體，每個填空最多 MAX_FILL_EDITS 次）。
  審核者的建議必須指明 target（template / fill:<名稱>）與原句→新句，才能直接落地。
* 模板最多 MAX_TEMPLATE_VERSIONS 版；用完就放棄這個公式。
* 包通過 = 目前模板版本下，每個變體至少有一張樣本全過（沒有硬傷、四維都達標）。
  「換 4 次填空公式仍成立」本身就是穩定性證明，所以每個變體只需 1 張，不必像單 prompt 要求 2 張。
"""
from __future__ import annotations

import re
from typing import Any

from . import manifest

SLOT_RE = re.compile(r"<([a-z][a-z0-9_]{0,30})>")
MIN_VARIANTS = 4
MAX_TEMPLATE_VERSIONS = 3
MAX_FILL_EDITS = 2
MAX_TRIES_PER_VARIANT = 3  # 同一個 prompt（同模板版本 + 同填空）最多抽幾次
PACK_IMAGE_BUDGET = 48  # 生圖免費（Flow 與 Krea），上限只是防止無限重抽


def slots_of(template: str) -> list[str]:
    seen: list[str] = []
    for name in SLOT_RE.findall(template):
        if name not in seen:
            seen.append(name)
    return seen


def render(template: str, values: dict[str, str]) -> str:
    """把填空代進模板；缺填、多填、填空裡又出現 <slot> 都直接報錯。"""
    slots = slots_of(template)
    missing = [s for s in slots if s not in values]
    extra = [k for k in values if k not in slots]
    if missing or extra:
        raise manifest.ManifestError(f"填空與模板不符：缺少 {missing}、多出 {extra}")
    for key, value in values.items():
        if not str(value).strip():
            raise manifest.ManifestError(f"填空 {key} 是空的")
        if SLOT_RE.search(str(value)):
            raise manifest.ManifestError(f"填空 {key} 裡不能再有 <空格>")
    return SLOT_RE.sub(lambda m: str(values[m.group(1)]).strip(), template).strip()


def _pack(data: dict[str, Any]) -> dict[str, Any]:
    if not data.get("pack"):
        raise manifest.ManifestError("這個工作區沒有模板包：請先 pack-init。")
    return data["pack"]


def current_version(data: dict[str, Any]) -> dict[str, Any]:
    return _pack(data)["versions"][-1]


def fill_of(data: dict[str, Any], name: str) -> dict[str, Any]:
    fill = next((f for f in _pack(data)["fills"] if f["name"] == name), None)
    if fill is None:
        raise manifest.ManifestError(f"沒有這個變體：{name}；可用 {[f['name'] for f in _pack(data)['fills']]}")
    return fill


def variant_prompt(data: dict[str, Any], name: str) -> str:
    return render(current_version(data)["template"], fill_of(data, name)["values"])


def init(data: dict[str, Any], template: str, fills: list[dict[str, Any]]) -> None:
    if data.get("pack"):
        raise manifest.ManifestError("模板包已存在；要改模板請用 new-version。")
    if len(fills) < MIN_VARIANTS:
        raise manifest.ManifestError(f"至少 {MIN_VARIANTS} 個填空變體（讀者要看到同一公式換題材仍成立）。")
    names = [f["name"] for f in fills]
    if len(set(names)) != len(names):
        raise manifest.ManifestError("變體名稱不可重複")
    clean = []
    for fill in fills:
        render(template, fill["values"])  # 驗證；失敗會丟錯
        clean.append({"name": fill["name"], "label": fill.get("label", fill["name"]),
                      "values": dict(fill["values"]), "edits": []})
    data["pack"] = {"slots": slots_of(template),
                    "versions": [{"id": "v1", "template": template.strip()}], "fills": clean}
    data["budget"]["max_images"] = max(data["budget"]["max_images"], PACK_IMAGE_BUDGET)


def new_version(data: dict[str, Any], template: str) -> str:
    pack = _pack(data)
    if len(pack["versions"]) >= MAX_TEMPLATE_VERSIONS:
        raise manifest.ManifestError(f"模板已改過 {MAX_TEMPLATE_VERSIONS} 版仍未通過：放棄這個公式，換新公式。")
    if slots_of(template) != pack["slots"]:
        raise manifest.ManifestError(f"新模板的空格必須和舊的一致（{pack['slots']}），這樣既有填空才還能用。")
    for fill in pack["fills"]:
        render(template, fill["values"])
    version = f"v{len(pack['versions']) + 1}"
    pack["versions"].append({"id": version, "template": template.strip()})
    return version


def edit_fill(data: dict[str, Any], name: str, values: dict[str, str]) -> None:
    fill = fill_of(data, name)
    if len(fill["edits"]) >= MAX_FILL_EDITS:
        raise manifest.ManifestError(f"{name} 的填空已改過 {MAX_FILL_EDITS} 次：改模板，或換掉這個變體題材。")
    merged = {**fill["values"], **values}
    render(current_version(data)["template"], merged)
    fill["edits"].append(dict(fill["values"]))
    fill["values"] = merged


def swap_variant(data: dict[str, Any], old: str, new_fill: dict[str, Any]) -> None:
    """換掉一個沒過關、且已用完填空修改次數（或公式在該題材上不成立）的變體題材；舊紀錄保留在 swapped。"""
    pk = _pack(data)
    fill = fill_of(data, old)
    if variant_status(data, old)["passed"]:
        raise manifest.ManifestError(f"{old} 已過關，不需要換。")
    if any(f["name"] == new_fill["name"] for f in pk["fills"]):
        raise manifest.ManifestError(f"變體名稱已存在：{new_fill['name']}")
    render(current_version(data)["template"], new_fill["values"])
    index = pk["fills"].index(fill)
    pk["fills"][index] = {"name": new_fill["name"], "label": new_fill.get("label", new_fill["name"]),
                          "values": dict(new_fill["values"]), "edits": []}
    pk.setdefault("swapped", []).append({"name": old, "label": fill["label"], "values": fill["values"],
                                         "replaced_by": new_fill["name"]})


def variant_rounds(data: dict[str, Any], name: str) -> list[dict[str, Any]]:
    version = current_version(data)["id"]
    return [r for r in data["rounds"] if r.get("variant") == name and r.get("template_version") == version]


def check_can_generate(data: dict[str, Any], name: str, count: int) -> str:
    prompt = variant_prompt(data, name)
    if data["spent"]["images"] + count > data["budget"]["max_images"]:
        raise manifest.ManifestError(
            f"圖片預算用盡：已用 {data['spent']['images']} + {count} > {data['budget']['max_images']}")
    if variant_status(data, name)["passed"]:
        raise manifest.ManifestError(f"{name} 在目前模板版本已有過關的樣本，不需要再生成。")
    same = [r for r in variant_rounds(data, name) if r["prompt"] == prompt]
    tries = sum(len(r["samples"]) for r in same)
    if tries + count > MAX_TRIES_PER_VARIANT:
        raise manifest.ManifestError(
            f"{name} 同一個 prompt 已抽 {tries} 張仍未過：請依審核建議改填空或改模板，不要原樣重抽。")
    return prompt


def variant_status(data: dict[str, Any], name: str) -> dict[str, Any]:
    """目前模板版本、目前填空下，這個變體有沒有過關樣本；回傳最佳樣本。"""
    prompt = variant_prompt(data, name)
    best = None
    reviewed = 0
    for rnd in variant_rounds(data, name):
        if rnd["prompt"] != prompt:
            continue
        for sample in rnd["samples"]:
            review = sample["review"]
            if not review:
                continue
            reviewed += 1
            if review["verdict"] == "pass" and (best is None or review["scores"]["wow"] > best["review"]["scores"]["wow"]):
                best = {"file": sample["file"], "review": review, "round": rnd["id"]}
    return {"name": name, "passed": best is not None, "best": best, "reviewed": reviewed}


def status(data: dict[str, Any]) -> dict[str, Any]:
    names = [f["name"] for f in _pack(data)["fills"]]
    variants = [variant_status(data, n) for n in names]
    return {"template_version": current_version(data)["id"], "variants": variants,
            "passed": all(v["passed"] for v in variants)}


def approve(data: dict[str, Any]) -> list[str]:
    state = status(data)
    if not state["passed"]:
        todo = [v["name"] for v in state["variants"] if not v["passed"]]
        raise manifest.ManifestError(f"模板包尚未通過：這些變體還沒有過關樣本 {todo}")
    ranked = sorted(state["variants"], key=lambda v: v["best"]["review"]["scores"]["wow"], reverse=True)
    data["master_prompt"] = current_version(data)["template"]
    data["approved"] = [v["best"]["file"] for v in ranked]
    data["approved_round"] = f"pack:{state['template_version']}"
    data["approved_variants"] = [v["name"] for v in ranked]
    return data["approved"]


def assert_publishable(data: dict[str, Any]) -> None:
    """發布前不變量（包版）：模板、填空、檔案、審核全部對得上。"""
    if not data.get("approved") or not str(data.get("approved_round", "")).startswith("pack:"):
        raise manifest.ManifestError("模板包尚未核准。")
    version = current_version(data)
    if data["approved_round"] != f"pack:{version['id']}" or data["master_prompt"] != version["template"]:
        raise manifest.ManifestError("核准後模板又被改過：禁止發布，請重新核准。")
    state = status(data)
    if not state["passed"]:
        raise manifest.ManifestError("模板包目前不是全數過關：禁止發布。")
    by_file = {v["best"]["file"]: v["name"] for v in state["variants"]}
    for f in data["approved"]:
        if f not in by_file:
            raise manifest.ManifestError(f"{f} 不是目前模板與填空下的過關樣本。")
    if len(data["approved"]) < MIN_VARIANTS:
        raise manifest.ManifestError(f"發布媒體少於 {MIN_VARIANTS} 張。")


def verify(data: dict[str, Any], facebook_caption: str | None = None) -> list[dict[str, str]]:
    """使用者鐵則：所有發布的圖片都必須是「貼文公開的模板 + 公開的填空」逐字產生的，不能私下改 prompt。

    逐張檢查：該圖所屬 round 的 prompt == render(目前模板, 目前填空)；若給了 FB 全文，
    再檢查全文裡逐字包含模板與每個填空值（讀者照貼就能重現同一個 prompt）。任何不符直接報錯。"""
    assert_publishable(data)
    template = current_version(data)["template"]
    rows = []
    for name, file in zip(data["approved_variants"], data["approved"]):
        expected = variant_prompt(data, name)
        rnd = next(r for r in data["rounds"] if any(s["file"] == file for s in r["samples"]))
        if rnd["prompt"] != expected:
            raise manifest.ManifestError(f"{file}（{name}）的生成 prompt 不等於『模板 + 填空』的結果：禁止發布。")
        if rnd.get("template_version") != current_version(data)["id"]:
            raise manifest.ManifestError(f"{file}（{name}）不是用目前模板版本生成的：禁止發布。")
        rows.append({"variant": name, "file": file, "round": rnd["id"], "model": rnd["model"], "template": rnd["template_version"]})
    if facebook_caption is not None:
        if template not in facebook_caption:
            raise manifest.ManifestError("FB 全文沒有逐字包含目前的模板：禁止發布。")
        for fill in _pack(data)["fills"]:
            for slot, value in fill["values"].items():
                if f"<{slot}> = {value}" not in facebook_caption:
                    raise manifest.ManifestError(f"FB 全文缺少 {fill['name']} 的填空 <{slot}>：禁止發布。")
    return rows
