"""Install public LUTs and their original notices into the editor's local LUT directory."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

from lut_support import MAX_BYTES, PRESET_DIR, load_cube
from public_luts import DAEDAL_RELEASE, STRIPED_REPO, manifest, striped_source


def download(url):
    request = Request(url, headers={'User-Agent': 'haishiba-editing-room'})
    with urlopen(request, timeout=45) as response:
        content = response.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError(f'下載超過大小上限：{url}')
    return content


def write_asset(directory, name, content):
    path = directory / name
    if path.is_symlink() or not path.resolve().is_relative_to(PRESET_DIR.resolve()):
        raise ValueError(f'LUT 安裝路徑無效：{path}')
    if path.is_file():
        if path.read_bytes() != content:
            raise ValueError(f'本機已有不同內容的檔案：{path}')
        return False

    directory.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=directory, suffix=path.suffix, delete=False) as output:
        temp = Path(output.name)
    try:
        temp.write_bytes(content)
        if path.suffix == '.cube':
            load_cube(str(temp))
        try:
            os.link(temp, path)
        except FileExistsError:
            if path.is_file() and not path.is_symlink() and path.read_bytes() == content:
                return False
            raise
    finally:
        temp.unlink()
    return True


def install():
    config = manifest()
    added = 0
    total = 0
    for pack in config['daedal']:
        archive_name = pack['asset']
        content = download(f'{DAEDAL_RELEASE}/{archive_name}')
        if sha256(content).hexdigest() != pack['sha256']:
            raise ValueError(f'DAEDAL ZIP 校驗失敗：{archive_name}')
        prefix = Path(archive_name).stem.replace('_', ' ')
        directory = PRESET_DIR / pack['directory']
        with ZipFile(BytesIO(content)) as archive:
            write_asset(directory, 'LICENSE.txt', archive.read(f'{prefix}/LICENSE.txt'))
            for item in pack['presets']:
                name = item['file']
                added += write_asset(directory, name, archive.read(f'{prefix}/LUTs/{name}'))
                total += 1

    pack = config['striped_purple']
    directory = PRESET_DIR / pack['directory']
    raw = f'https://raw.githubusercontent.com/{STRIPED_REPO}'
    write_asset(directory, 'LICENSE', download(f"{raw}/{pack['revision']}/LICENSE"))
    for item in pack['presets']:
        added += write_asset(directory, item['file'], download(f'{raw}/{striped_source(pack, item)}'))
        total += 1
    return added, total


if __name__ == '__main__':
    try:
        added, total = install()
    except (OSError, ValueError, BadZipFile, KeyError) as exc:
        raise SystemExit(f'公開 LUT 安裝未完成：{exc}') from exc
    print(f'公開 LUT 共 {total} 款，本次新增 {added} 款。')
