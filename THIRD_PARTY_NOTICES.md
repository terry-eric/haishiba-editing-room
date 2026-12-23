# Windows 免安裝版第三方元件

元件依各自的授權提供。完整授權文件保留在 `runtime/` 下的元件資料夾。

| 元件 | 版本與來源 | ZIP 內的授權文件 |
| --- | --- | --- |
| CPython | [Windows x64 embeddable package 3.13.17](https://www.python.org/downloads/release/python-31317/) | `runtime/python/LICENSE.txt` |
| Tcl/Tk | [CPython 3.13.17 的 Tcl/Tk MSI](https://www.python.org/ftp/python/3.13.17/amd64/tcltk.msi)，[Tcl 8.6.15 原始碼](https://github.com/python/cpython-source-deps/tree/tcl-core-8.6.15.0)，[Tk 8.6.15 原始碼](https://github.com/python/cpython-source-deps/tree/tk-8.6.15.0) | `runtime/python/tcl/tcl8.6/license.terms`、`runtime/python/tcl/tk8.6/license.terms` |
| zlib | Tcl 使用 [zlib 1.3.1](https://github.com/madler/zlib/tree/v1.3.1)，隨 Tcl/Tk MSI 提供 | `runtime/python/zlib-1.3.1-LICENSE` |
| PyAV | [17.0.1 的原始碼與 Windows wheel](https://pypi.org/project/av/17.0.1/#files) | `runtime/python/Lib/site-packages/av-17.0.1.dist-info/licenses/` |
| NumPy | [2.5.5 的原始碼與 Windows wheel](https://pypi.org/project/numpy/2.5.5/#files) | `runtime/python/Lib/site-packages/numpy-2.5.5.dist-info/licenses/` |
| Pillow | [10.4.0 的原始碼與 Windows wheel](https://pypi.org/project/pillow/10.4.0/#files) | `runtime/python/Lib/site-packages/pillow-10.4.0.dist-info/LICENSE` |
| FFmpeg、ffprobe 與其 DLL | [FFmpeg 8.1.3 MSVC x64 shared GPL build](https://github.com/System233/ffmpeg-msvc-prebuilt/releases/tag/ffmpeg-8.1.3-261201) | `runtime/ffmpeg/LICENSE.txt`、`runtime/ffmpeg/share/ffmpeg/copyright` |

FFmpeg 指令列程式是以獨立子程序執行的 GPL 組建。可下載 [FFmpeg n8.1.3 原始碼](https://github.com/FFmpeg/FFmpeg/archive/refs/tags/n8.1.3.tar.gz) 及[該組建的腳本、套件設定與修補檔](https://github.com/System233/ffmpeg-msvc-prebuilt/archive/refs/tags/ffmpeg-8.1.3-261201.tar.gz)。`runtime/ffmpeg/share/ffmpeg/sbom.spdx.json` 記載了編入的元件、對應原始碼及版本。

PyAV wheel 隨附另一套 FFmpeg 程式庫。請參考 [PyAV 17.0.1 的依賴設定](https://github.com/PyAV-Org/PyAV/blob/v17.0.1/scripts/ffmpeg-latest.json)、[PyAV FFmpeg 8.0.1-5 的組建腳本與依賴來源](https://github.com/PyAV-Org/pyav-ffmpeg/tree/8.0.1-5) 和 [FFmpeg n8.0.1 原始碼](https://github.com/FFmpeg/FFmpeg/archive/refs/tags/n8.0.1.tar.gz)。

## 選用的本機語音功能

使用者在剪輯室確認安裝後，程式才下載 [CPython 3.12.10](https://www.nuget.org/packages/python/3.12.10)、[PyTorch](https://pytorch.org/)、PyPI 相依套件、[VoxCPM](https://github.com/OpenBMB/VoxCPM/tree/616d3d3e630a9c96c2853250eef91b0f39dcd5fa) 及 [VoxCPM 1.5 基礎模型](https://huggingface.co/openbmb/VoxCPM1.5/tree/21c5944939d8750786d45603a313ba4e382313a8)。相關授權與使用條件請參閱各來源及下載檔附帶的授權說明。公開下載檔不附個人錄音或音色權重。
