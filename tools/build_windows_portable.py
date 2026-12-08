"""Package a Git revision with verified Windows x64 runtime archives."""

import argparse
import hashlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
PYTHON_INPUT = "python-3.13.17-embed-amd64.zip"
TK_INPUT = "python-3.13.17-tcltk-amd64.msi"
TCL_LICENSE = "tcl-8.6.15-license.terms"
ZLIB_LICENSE = "zlib-1.3.1-LICENSE"
FFMPEG_INPUT = "ffmpeg-8.1.3_x64-windows-shared-gpl-261201.zip"
WHEELS = {
    "av-17.0.1-cp311-abi3-win_amd64.whl": "9af524e8632a54032e361d6b88895bd3e7c6212ca560de60f5ccc525323c764c",
    "numpy-2.5.5-cp313-cp313-win_amd64.whl": "e0608d1585557b68dcb6a70a41654f7536567960afad79d91752d2863b242b68",
    "pillow-10.4.0-cp313-cp313-win_amd64.whl": "030abdbe43ee02e0de642aee345efa443740aa4d828bfe8e2eb11922ea6a21ea",
}
CHECKSUMS = {
    PYTHON_INPUT: "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38",
    TK_INPUT: "ae3e5f9dd998b36d14655cd3444d0af906c1849c60aee40994eeb1e460a3cabf",
    TCL_LICENSE: "c0a69a2bfd757361ec7e6143973b103c90409316b49e9c88db26ad6388e79f16",
    ZLIB_LICENSE: "845efc77857d485d91fb3e0b884aaa929368c717ae8186b66fe1ed2495753243",
    FFMPEG_INPUT: "9c7a3fe0ddbcc939e274bc83dcbbe61fc1057f828b9520206a18e5ee5cc9762a",
    **WHEELS,
}


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def add_file_dialogs(inputs, scratch, python):
    layout = scratch / "tcltk"
    subprocess.run(
        [
            "msiexec.exe", "/a", str(inputs / TK_INPUT),
            "/quiet", "/norestart", f"TARGETDIR={layout}",
        ],
        check=True,
    )
    for filename in ("_tkinter.pyd", "tcl86t.dll", "tk86t.dll", "zlib1.dll"):
        shutil.copy2(layout / "DLLs" / filename, python / filename)
    shutil.copytree(layout / "Lib" / "tkinter", python / "Lib" / "site-packages" / "tkinter")
    for directory in ("tcl8", "tcl8.6", "tk8.6", "dde1.4", "reg1.3"):
        shutil.copytree(layout / "tcl" / directory, python / "tcl" / directory)
    shutil.copy2(inputs / TCL_LICENSE, python / "tcl" / "tcl8.6" / "license.terms")
    shutil.copy2(inputs / ZLIB_LICENSE, python / ZLIB_LICENSE)


def build(version, revision, inputs, output):
    for filename, expected in CHECKSUMS.items():
        if sha256(inputs / filename) != expected:
            raise ValueError(f"Checksum mismatch for {filename}")

    output.mkdir(parents=True, exist_ok=True)
    name = f"HaishibaEditingRoom-{version}"
    target = output / f"{name}-windows-x64-portable.zip"
    if target.exists():
        raise FileExistsError(target)

    with tempfile.TemporaryDirectory(dir=output) as scratch_dir:
        scratch = Path(scratch_dir)
        project = scratch / name
        source_zip = scratch / "source.zip"
        subprocess.run(
            ["git", "archive", "--format=zip", f"--output={source_zip}", revision],
            check=True,
            cwd=ROOT,
        )
        with ZipFile(source_zip) as source:
            source.extractall(project)

        python = project / "runtime" / "python"
        with ZipFile(inputs / PYTHON_INPUT) as source:
            source.extractall(python)
        (python / "python313._pth").write_text(
            "python313.zip\n.\n..\\..\nLib\\site-packages\n", encoding="ascii",
        )
        for wheel in WHEELS:
            with ZipFile(inputs / wheel) as source:
                source.extractall(python / "Lib" / "site-packages")
        add_file_dialogs(inputs, scratch, python)

        ffmpeg = project / "runtime" / "ffmpeg"
        with ZipFile(inputs / FFMPEG_INPUT) as source:
            files = [
                item for item in source.namelist()
                if (item.startswith("bin/") and item != "bin/ffplay.exe")
                or item in ("LICENSE.txt", "share/ffmpeg/copyright", "share/ffmpeg/sbom.spdx.json")
                or item.endswith(".ffpreset")
            ]
            source.extractall(ffmpeg, files)

        archive = scratch / target.name
        with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=6) as package:
            for file in sorted(project.rglob("*")):
                if file.is_file():
                    package.write(file, file.relative_to(scratch))
        shutil.move(archive, target)

    (output / "SHA256SUMS.txt").write_text(
        f"{sha256(target)}  {target.name}\n", encoding="ascii",
    )
    print(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--revision", default="HEAD")
    args = parser.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        parser.error("version must be in X.Y.Z form")
    build(args.version, args.revision, args.inputs.resolve(), args.output.resolve())


if __name__ == "__main__":
    main()
