---
name: ride-editor
description: 使用本機 Ride Editor 挑選素材、剪輯時間軸、處理同步歌詞與字幕、預覽全片調色及匯出成片。適合在現有剪輯室專案中協助剪片與看稿。
---

# Ride Editor 剪輯助手

在使用者選定的剪輯室專案中工作。先讀[剪輯操作指南](references/editing.md)。涉及全片曲線、LUT、局部修正或原色對照時，再讀[調色與對照](references/color.md)。新剪輯採以下工作預設，使用者或目標專案已有明確選擇時沿用其設定。

- **字幕與歌詞**　一般字重、白字、可見雙層黑影、零描邊與透明底框。分享包附有[字幕樣式欄位](assets/subtitle-white-shadow.json)，可讀取為 `update_text` 的 `changes`，用目標專案的文字 ID 逐段套用。已有字型時略過 `font_id`；新字幕優先用內建霞鶩文楷 TC，一律以該安裝可用字型為準。保留歌詞的時間與音樂綁定。
- **收尾**　最後一鏡與配樂各自淡出。依片段長度和樂句決定秒數，在對應片段更新 `video_fade_out` 或 `audio_fade_out`。
- **看稿與調色**　先開獨立大預覽，RGB 曲線與 LUT 預設調全片影像，文字層保留原色與陰影。需要修指定區域時才改單鏡。確認定稿再匯出。

## 接手與修改

1. 沿用已開啟的剪輯室與目標專案。服務未啟動時，用該安裝隨附的啟動程式。本機統一版預設網址為 `http://127.0.0.1:17865/`。用剪輯室工具或 `GET /api/project` 核對專案名稱、`_project_id` 和 `_revision`。
2. 挑片可用安裝內的 `sample_footage.sample_footage(path, times)` 批次取樣，時間從來源檔起點算。用小圖篩候選後，回到原片尺寸與播放速度複核。該模組未安裝時，可直接在素材工作區看原片。
3. 使用現有剪輯室工具修改時間軸。公開版可在儲存庫目錄執行 `python ride_cli.py batch plan.json`，計畫包含 `project_id`、`revision`、`operations`。版本衝突或部分完成時，重新讀取現況，只補尚未套用的操作。
4. 先核對版本是否提供全片調色。在支援的版本中送出 `global_grade` 動作，`changes` 只填此次修改的欄位。修改 `curves` 前先合併現有通道，服務接收的是整個曲線物件。控制點座標介於 0 和 1，各通道包含輸入 0 與 1 的兩端。用 `GET /api/luts` 取得當前安裝可用的 LUT 路徑。
5. 基本版直接使用時間軸播放器看稿，從「匯出影片」輸出。提供獨立預覽的版本可用該服務的 `/?view=preview&preview=秒數&project=專案ID` 開啟獨立大畫面。試調用即時預覽；定稿或使用者明確要求輸出時，再依指定格式匯出。若需要完整 H.264 NVENC MP4 且安裝目錄有該腳本、硬體亦支援，可用 `python export_current.py PORT PROJECT_ID REVISION OUTPUT.mp4 --bitrate-kbps BITRATE`。其他編碼使用剪輯室的匯出選單。
6. 核對實際交付版本的畫質、歌詞進出點、字幕陰影與片尾。回報實際檢查範圍，並指出成片或可操作的預覽位置。

## 如何使用這個 skill

在可讀取此資料夾的 Codex 對話中，指定使用 `ride-editor/SKILL.md`，再描述目標，例如「把選好的片段剪成直式短片，先開預覽給我看」。若已安裝在 Codex 的技能目錄，可直接使用 `$ride-editor`。需搭配本機 Ride Editor 和使用者自己的素材，實際指令與功能以安裝版本為準。
