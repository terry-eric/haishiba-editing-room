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

## 本機資料

本儲存庫提供應用程式原始碼。原片、錄音、輸出、字幕、專案資料及模型請留在本機。`data/` 由程式在本機建立。內建素材目錄是空的，額外的字型、調色檔、轉場素材及辨識模型需自行準備。

離線中文辨識會讀取 `RIDE_LOCAL_ASR_MODEL`、`RIDE_LOCAL_ASR_VENDOR` 和 `RIDE_LOCAL_OPENCC` 指定的本機目錄。若要補上 CUDA DLL 目錄，可另外設定 `RIDE_LOCAL_ASR_CUDA_DLL_DIR`。

維護者 [@terry-eric](https://github.com/terry-eric)。
