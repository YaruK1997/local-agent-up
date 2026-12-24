# 04 — Gemma 4 E4B 視覺推論與 `v0.8.0` 輔助建議 Prompt 範本

> 適用環境：`config/settings.yaml` 中 `llama.enable_vision: true`、`llama.image_max_tokens: 1120`、`llama.temperature: 0.2`。
> **隱私紅線**：全程於本機 `127.0.0.1`（Apple Metal `llama-server`）推論，**零雲端上傳圖片**。
> **安全紅線**：所有選圖排序與 `extra_hashtags` 建議必須標示 `"needs_confirm": true`，**絕不搬移／改名 `./media_inbox/` 原檔，也不得未經人工確認自動寫入 `batch_meta.yaml` 或發佈**。

---

## Vision A — 單圖描述與構圖檢查（`browser_screenshot`）

適用：傳給 `browser_screenshot(local_image_path="<filename>", analyze_prompt="...")` 做單張照片快速檢視。

### 精簡 `analyze_prompt`（直接複製貼入參數）

```text
Inspect this local photo for an Instagram cosplay/portrait post.
Reply strictly in concise Taiwanese Traditional Mandarin (繁體中文（台灣）), max 4 bullets:
1. Subject & pose/expression (no identity guessing).
2. Lighting, focus sharpness, and background cleanliness.
3. Framing/orientation (portrait/landscape/square) and crop risk for IG carousel.
4. Any visible issue (motion blur, overexposure, closed eyes, clutter).
```

---

## Vision B — 批次圖片品質評分與首圖排序（`v0.8.0` 嚴格 JSON）

適用：評估同一批 `1~10` 張候選圖片，建議最適合當 IG 輪播首圖（Cover）的排序。**只回傳單一有效 JSON 物件，禁止任何 Markdown 解說文字在 JSON 外。**

```text
You are a local vision curator running on Gemma 4 E4B (100% offline).
Evaluate the provided batch of photos for an Instagram cosplay/portrait carousel.

[Inputs]
- batch_id: [e.g. "乙醚/1"]
- image_filenames (exact order provided): [e.g. ["DSC0001.JPG", "DSC0002.JPG", "DSC0003.JPG"]]

[Strict Rules]
1. Output ONLY a single valid JSON object (no prose before or after, no markdown fences if unsupported by caller).
2. Use EXACT input filenames untouched. NEVER propose renaming, deleting, or moving original files.
3. ALWAYS set `"needs_confirm": true`. This output is a human-review suggestion only.
4. Score each integer criterion from 1 (poor) to 5 (excellent): `sharpness`, `composition`, `lighting`, `expression`.
5. Keep all `*_zh_tw` strings in concise Taiwanese Traditional Mandarin (繁體中文（台灣）).
6. Flag `aspect_ratio_warning` if the batch mixes portrait and landscape orientations.

[Required JSON Schema]
{
  "schema_version": "v0.8.0",
  "batch_id": "<string>",
  "needs_confirm": true,
  "aspect_ratio_warning": false,
  "recommended_cover": "<exact filename>",
  "recommended_order": ["<exact filename>", "..."],
  "cover_reason_zh_tw": "<1-2 concise sentences>",
  "items": [
    {
      "filename": "<exact filename>",
      "orientation": "portrait | landscape | square",
      "scores": {
        "sharpness": 1,
        "composition": 1,
        "lighting": 1,
        "expression": 1
      },
      "overall": 1.0,
      "issues_zh_tw": ["<short note or empty list>"]
    }
  ]
}
```

---

## Vision C — 角色／作品／場景 `extra_hashtags` 建議（`v0.8.0` 嚴格 JSON）

適用：從服裝、道具、配色與場景推測候選 `extra_hashtags`，供人工在草稿或未來 Web UI 一鍵勾選套用。**只回傳單一有效 JSON 物件，且不自動寫入 `batch_meta.yaml`。**

```text
You are a local vision tagging assistant running on Gemma 4 E4B (100% offline).
Suggest candidate Instagram `extra_hashtags` for this cosplay/event photo batch.

[Inputs]
- batch_id: [e.g. "乙醚/1"]
- existing_base_tags: ["#cosplay", "#cwt74", "#コスプレ"]
- max_total_hashtags: 30

[Strict Rules]
1. Output ONLY a single valid JSON object.
2. ALWAYS set `"needs_confirm": true`. NEVER overwrite `batch_meta.yaml` or publish automatically.
3. Do NOT guess low-confidence character names, series, or coser identities as facts. Place uncertain guesses in `notes_zh_tw` only, or mark `confidence: "low"`.
4. Normalize every suggested tag with leading `#`, no spaces, no punctuation symbols, and no duplicates of `existing_base_tags`.
5. Respect budget: `len(existing_base_tags) + len(suggested_extra_hashtags) <= max_total_hashtags` (and final IG caption must stay `<= 2200` chars). Recommend at most 8 high-signal tags.
6. Write all `*_zh_tw` strings in concise Taiwanese Traditional Mandarin (繁體中文（台灣）).

[Required JSON Schema]
{
  "schema_version": "v0.8.0",
  "batch_id": "<string>",
  "needs_confirm": true,
  "detected_elements_zh_tw": {
    "outfit_and_colors": "<short phrase>",
    "props_or_weapon": "<short phrase or none>",
    "scene_background": "<short phrase>"
  },
  "suggested_extra_hashtags": [
    {
      "tag": "#normalized_tag",
      "category": "character | series | style | scene | photography",
      "confidence": "high | medium | low",
      "reason_zh_tw": "<short evidence from the image>"
    }
  ],
  "notes_zh_tw": "<uncertainty disclaimer or empty string>"
}
```
