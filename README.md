# 灰柴剪輯室

在瀏覽器操作的 Windows 本機影片編輯器。可匯入本機素材、編輯時間軸、比對版本和匯出成片。

## 啟動

使用 Python 3.11 或以上版本，並將含 `ffmpeg` 和 `ffprobe` 的 FFmpeg 安裝到 `PATH`。也可用 `FFMPEG_PATH` 指定本機的 `ffmpeg.exe`。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe start_editor.py
```

瀏覽器會開啟 `http://127.0.0.1:17865/`。匯入自己的本機素材即可開始。預設啟用 CLI 工具連線；若要使用 MCP，在同一個 Python 環境安裝 `mcp-requirements.txt` 後，從畫面上的「工具連線」選擇 MCP。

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

## 本機資料

本儲存庫提供應用程式原始碼。原片、錄音、輸出、字幕、專案資料及模型請留在本機。`data/` 由程式在本機建立。內建素材目錄是空的，額外的字型、調色檔、轉場素材及辨識模型需自行準備。

離線中文辨識會讀取 `RIDE_LOCAL_ASR_MODEL`、`RIDE_LOCAL_ASR_VENDOR` 和 `RIDE_LOCAL_OPENCC` 指定的本機目錄。若要補上 CUDA DLL 目錄，可另外設定 `RIDE_LOCAL_ASR_CUDA_DLL_DIR`。

維護者 [@terry-eric](https://github.com/terry-eric)。
