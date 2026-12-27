# 灰柴剪輯室

在瀏覽器操作的 Windows 本機影片編輯器。可匯入本機素材、編輯時間軸、比對版本和匯出成片。

## 下載與啟動

1. 從 [GitHub Releases](https://github.com/terry-eric/haishiba-editing-room/releases/latest) 下載 `HaishibaEditingRoom-*-windows-x64-portable.zip`，將整個 ZIP 解壓縮到可寫入的資料夾。
2. 在 Windows 10 或 11（x64）雙擊 `Start-Windows.cmd`。ZIP 已包含 Python、必要套件和 FFmpeg，第一次啟動也能離線。剪輯室會在預設瀏覽器開啟，使用時請保留啟動視窗。

舊版正在執行時，新開的啟動檔會沿用同一個本機網址。要開啟新解壓的版本，可關閉舊版啟動視窗後重新開啟，或在新資料夾執行 `Start-Windows.cmd --port 17972` 指定另一個未被占用的連接埠。可透過專案管理匯入先前專案資料夾中的 `專案.json`。

### 從原始碼啟動

安裝 [Python 3.12](https://www.python.org/downloads/windows/) 和 [FFmpeg](https://ffmpeg.org/download.html#build-windows)，並將 FFmpeg 的執行檔資料夾加入 `PATH`。也可用 `FFMPEG_PATH` 指定 `ffmpeg.exe`。在儲存庫根目錄執行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe start_editor.py
```

瀏覽器會開啟 `http://127.0.0.1:17865/`。匯入自己的本機素材即可開始。預設啟用 CLI 工具連線；若要使用 MCP，可在原始碼版的 Python 環境安裝 `mcp-requirements.txt`，再從畫面上的「工具連線」選擇 MCP。

免安裝版所附第三方元件的授權與來源見 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

維護者可依 `tools/build_windows_portable.py` 內的檔名與 SHA-256 準備依賴，再於 Windows 執行 `python tools/build_windows_portable.py 0.3.2 --inputs <依賴資料夾> --output <輸出資料夾>`。封裝以目前 Git 提交為準。

## 預覽同步

自 v0.3.2 起，剪輯頁與預覽使用版本條件查詢。若專案與服務版本沒有改變，只回傳版本標記；修改後才同步完整專案，保留原預覽播放位置，並暫停同步正在輸入或未儲存的本機編輯。這項改善只減少重複資料傳輸，不改匯出畫質。

## 建立我的聲音

從 v0.3.0 起，Windows 免安裝版已內建錄音、訓練和本人旁白。下載上面的剪輯室 ZIP 即可。一般剪輯可離線，首次安裝語音環境需要網路。

1. 在本機 Chrome 或 Edge 開啟 **專案選單 → 建立我的聲音**。按「安裝語音環境」，確認後自動下載專用 Python、GPU 套件和基礎模型。請預留 20 GB，使用支援 CUDA 的 NVIDIA 顯示卡及相容驅動。保持剪輯室啟動視窗開啟。
2. 建立音色，允許麥克風，依提示逐句錄自己的聲音。建議在安靜環境自然朗讀，每段約 5 到 10 秒。聽回錄音，逐字核對文稿，必要時重錄。選擇一段清晰自然的參考音。
3. 確認錄音是自己的聲音，按「試跑並訓練 200 步」。通過 2 步預檢後自動開始訓練。訓練中可以取消，錄音會保留。完成後用新句子「合成試音」，聽過再按「套用這個音色」。
4. 在 **專案選單 → 本人旁白** 輸入最多 3,000 字。超過 150 字會自動分段合成並接成一段。試聽後加入時間軸。換音色不會改動既有片段。

從 v0.3.1 起，首次安裝會顯示 GPU 套件下載進度。若下載中斷，在同一份剪輯室再按「安裝語音環境」即可嘗試續傳。已完成下載的 GPU 套件會先核對校驗值，再安裝。請保留原資料夾，避免中途移動安裝位置。

同一份剪輯室共用本機音色庫。錄音和權重放在 `data/voice-studio`，已加入的旁白在 `data/narration`。請使用自己的安裝資料夾，分享軟體時請提供 GitHub 下載連結。安裝語音環境會連線 NuGet、PyTorch、PyPI、GitHub 與 Hugging Face。訓練和合成在本機執行。

## 專案資料夾

按「儲存專案」會在 `桌面/灰柴剪輯室/` 建立以專案名稱命名的子資料夾，例如 `桌面/灰柴剪輯室/我的影片/`。裡面有 `專案.json`、時間軸上用到的原始素材副本，以及有套用時的 LUT。素材會保留完整原檔長度，方便日後重新裁切。再次儲存會沿用同一個資料夾和已複製的素材。

可從「專案選單 → 專案儲存位置」改選上層資料夾。移動或備份時請保留整個資料夾；重新開啟可在「專案管理」匯入其中的 `專案.json`。

## 製作台與逐格動畫

Windows 免安裝版 v0.3.0 已包含「製作台」。

- 在「分鏡」命名或鎖定片段。使用「版本與預覽」建立檢查點，比較剪點前後各三秒，或從同一專案的檢查點還原單鏡。鎖定只保護片段，仍可調整全片色彩與獨立文字。
- 「角色」可記錄比例與參考圖。「場景」可建立私訊、四格相簿及旅途路線。「運鏡」用位置、縮放與透明度關鍵格控制圖層。已設關鍵格的片段會保留原設定。
- 在素材篩選選取圖片可製作格線 GIF。選取時間軸上的 GIF 或 APNG，開啟逐格編輯器查看疊影、足部標記、接縫和半速循環。
- 匯出前用「交付檢查」檢視各音軌終點、字幕重疊、素材及定稿差異。主配樂可手動指定。內建淡出、人物遮擋與實際聽感仍要播放確認。
- 匯出預設保留母版。選用騎車 IG 時，一般橫片會連同字幕一起順時針轉 90 度，直式專案保留原方向。容量上限可改，請依目的地當次規定填寫。匯出後檢查實際檔案大小。
- 自訂 LUT 可置於本機的 `luts/personal/`。樣式用到的第三方 LUT 須自行取得並核對使用權。角色卡和分鏡跟隨專案，腳步標記、樣式與容量偏好由本機瀏覽器保存。

## Codex 剪輯 skill

在剪輯室開啟「專案選單 → 剪輯指南」查看操作或下載 skill。也可以直接[下載 ZIP](https://github.com/terry-eric/haishiba-editing-room/raw/refs/heads/main/frontend/ride-editor-skill.zip)。解壓後請 Codex 讀取 `ride-editor/SKILL.md`，並開啟自己的本機專案。

入口只列工作索引，視需要讀取剪輯、動作、GIF、調色、交付、平台或排障筆記。下載包也包含[字幕樣式預設](skills/ride-editor/assets/subtitle-white-shadow.json)。可只對歌詞套用白字雙層黑影，沿用標題樣式。字型依本機安裝。可從 [skill 原始檔](skills/ride-editor/SKILL.md) 查看完整說明。

更新指南和樣式後，維護者可在裝有 Python Markdown 的環境執行 `python skills/ride-editor/scripts/build_guide.py` 重建網頁與下載包。

公開版可以直接替換同類型的片段。操作筆記中「換來源並重新產生轉場」需支援來源記錄的版本。若沒有這個按鈕，請使用新素材重新建立轉場。

## 獨立預覽與全片 RGB 曲線

在時間軸預覽上方按「獨立預覽」，可放大播放器並保留播放位置。右側選 **L、R、G 或 B**，點曲線加點，拖曳可調整暗部、中間調與亮部，放開後會儲存至目前專案。選取中間點可刪除，通道旁的 ↺ 可重設目前通道。拖曳播放位置即可比較其他鏡頭，按「回剪輯室」繼續剪輯。

曲線套用於整支影片，既有片段調色會保留。預覽及匯出均先調色再疊加字幕。「預覽畫面」浮水印僅在播放器顯示。即時影像調色需要瀏覽器提供 WebGL；可以直接從原色開始拉曲線，安裝 LUT 為選用功能。

素材的長邊超過 1920 像素、短邊超過 1080 像素，或需要轉為瀏覽器相容編碼時，剪輯室會自動準備低解析度的 H.264 預覽代理檔。首次預覽會顯示建立狀態，之後可重用已準備好的代理檔。匯出使用原始素材。

## 修改後自動局部重算

選擇 H.264 NVENC 與 MP4，完整匯出一次並保留成片。在同一專案改動一般字幕後，沿用輸出設定，另存為新檔。剪輯室會驗證上次的輸出，找到涵蓋修改區間的關鍵影格，只重新編碼該段並沿用原音軌。匯出完成後可查看重算秒數與沿用格數。

- 本機索引保存在 `data/export-ranges/`。移走舊成片、變更全片設定、使用動畫字幕或無法安全銜接時，會回到一般匯出流程。
- 本機 API 的 `GET /api/export` 會回報 `partial_export`。成功局部重算時，`render_range` 是重算的起訖秒數，`rendered_frames` 和 `reused_frames` 分別是重編與保留的影格數，`reused_audio` 表示是否沿用原音軌。
- 連續全畫幅素材可在 `POST /api/export` 選用 `quick_cuts: true`。符合快速剪輯條件的等長無聲鏡頭也支援局部修改。使用 GPU 濾鏡、非整數幀率或只匯出指定範圍時，不啟用局部重算。

## 最高畫質匯出

匯出預設跟隨專案的畫面比例和影格率，最長邊為 3840 像素。預設輸出 MOV，使用未壓縮 RGB 影格和 32 位元浮點 PCM 音訊。3840 × 2160、30 FPS 的檔案約每分鐘 45 GB。需要較小的分享檔時，可以在匯出視窗改選 MP4 和適合的解析度。

## 剪輯流程

| 階段 | 用途 |
| --- | --- |
| 整理素材 | 匯入資料夾，挑出重點鏡頭並標記取用範圍。 |
| 初剪 | 把重點鏡頭放上時間軸，先確認敘事順序和大致節奏。 |
| 細剪 | 調整剪點、旁白對位、字幕及各音軌的音量。 |
| 版本對照 | 保留前一版並比對需要確認的片段。 |
| 匯出 | 回看整支影片，確認畫面比例和聲音後輸出。 |

## 本機毛片篩選

在素材庫按「篩選專案毛片」處理目前專案裡的影片，或進入素材篩選，在「事件標記」按「篩選這支毛片」。結果按風景、出發／起勢、自由感／開闊、人物等標籤查找。每個事件附原片關鍵時間與建議入出點，可點「跳到重點」預覽，或用「加入時間軸」取用該範圍。

剪輯室沿整段分散取樣，用本機 CLIP 辨識畫面用途，並在部分起勢候選附近加密取樣。短暫動作、原聲和完整的連續觀感仍需回看片段。分類會出現在素材庫篩選器，並保留既有的手動評分、標籤與入出點。批次完成後儲存，可一次復原。已分析且來源和模型相同的影片會略過，單支可重新篩選。

安裝選用套件：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-editorial.txt
```

從 [Immich 的 ViT-B-32 OpenAI 模型](https://huggingface.co/immich-app/ViT-B-32__openai/tree/main) 取得下列三檔，並保留子目錄結構。模型只需準備一次，取樣與推論均在本機執行。

```text
data/models/editorial-clip/visual/model.onnx
data/models/editorial-clip/textual/model.onnx
data/models/editorial-clip/textual/tokenizer.json
```

## 音樂與時間戳歌詞

在素材庫開啟「音樂與歌詞」，可選用 Windows 音樂資料夾下的 `spotDL` 資料夾中既有的 MP3 和同名 UTF-8 LRC。也可貼上 `open.spotify.com/track/…` 單曲連結，呼叫已安裝的 spotDL 取得音檔和可用的同步歌詞。來源仍須核對使用權。

「只加入素材庫」保留手動排剪。「音樂與歌詞加入時間軸」從目前播放頭放入音樂，歌詞綁定該片段，會隨片段移動與裁切。缺少時間戳時可單獨匯入音樂。

MCP 可用 `list_spotdl_tracks`、`download_spotdl_track`、`import_spotdl_track`。匯入時使用目前的專案 ID 和版本。非預設安裝可由啟動環境設定本機 `RIDE_SPOTDL_LIBRARY` 或 `RIDE_SPOTDL_EXE`，分別指到素材資料夾與 spotDL 執行檔。

## 公開 LUT 與使用標註

在儲存庫目錄執行下列指令，即可從原作者的固定發布版本下載 54 款 `.cube` 和授權檔到本機 `luts/`。

```powershell
python install_public_luts.py
```

重新整理剪輯室，選取影片或圖片，在「調色與特效」的「調色預設」挑選 LUT，再調整強度。點上方「本片 LUT」即可查看目前專案實際使用的 LUT、套用片段數、來源及授權，也可按「複製標註」。時間軸同一款 LUT 只列一次，強度為 0 的片段會略過。

公開預設會自動帶入素材來源。自訂 `.cube` 可按「登記來源」填寫作者或網址。底色已套進影片或圖片時，按「登記底色 LUT」，填寫來源並選取已套色的素材。這些標註隨專案儲存及匯出，只有素材用於時間軸時才會列出。

| 來源 | 款數 | 授權與使用標註 |
| --- | ---: | --- |
| [DAEDAL](https://daedal.art/luts/)（[五套官方下載](https://github.com/luciansofronie/daedal-downloads/releases/tag/packs-v1)） | 48 | Rec.709 輸入。[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)，可選擇在作品說明列出使用來源。 |
| [Striped Purple](https://github.com/stripedpurple/color-grading-luts/tree/9757e8b5147693cab49c3fd674bf23dbe28d6c8e) | 6 | [MIT](https://github.com/stripedpurple/color-grading-luts/blob/9757e8b5147693cab49c3fd674bf23dbe28d6c8e/LICENSE)，© 2020 Nixua。再散布 LUT 檔案時請一併保留原版 `LICENSE`。 |

## 本機資料

本儲存庫提供應用程式原始碼及公開 LUT 清單。原片、錄音、輸出、字幕、專案資料及模型請留在本機。`data/` 由程式在本機建立。額外的字型、調色檔、轉場素材及辨識模型可自行準備。

離線中文辨識會讀取 `RIDE_LOCAL_ASR_MODEL`、`RIDE_LOCAL_ASR_VENDOR` 和 `RIDE_LOCAL_OPENCC` 指定的本機目錄。若要補上 CUDA DLL 目錄，可另外設定 `RIDE_LOCAL_ASR_CUDA_DLL_DIR`。

維護者 [@terry-eric](https://github.com/terry-eric)。
