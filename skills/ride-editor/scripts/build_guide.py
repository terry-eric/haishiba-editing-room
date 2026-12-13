"""Render the public guide and package its public instructions and subtitle preset."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

import markdown


def main():
    skill = Path(__file__).resolve().parents[1]
    frontend = skill.parents[1] / "frontend"
    refs = tuple("references/"+name+".md" for name in ("editing","color","gif","movement","delivery","platform","recovery"))
    sections = []
    for anchor, relative in zip(("workflow", "color", "gif", "movement", "delivery", "platform", "recovery"), refs):
        content = (skill / relative).read_text(encoding="utf-8")
        content = content.replace("](../assets/subtitle-white-shadow.json)", "](ride-editor-skill.zip)")
        sections.append(f'<article id="{anchor}">{markdown.markdown(content)}</article>')
    template = """<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>剪輯指南｜Ride Editor</title><style>
:root{color-scheme:dark;font:16px/1.75 "Microsoft JhengHei",system-ui,sans-serif;background:#141818;color:#e7e9e4}
body{max-width:48rem;margin:auto;padding:2rem clamp(1.1rem,5vw,3rem) 5rem}
nav{display:flex;gap:1.5rem;flex-wrap:wrap;border-bottom:1px solid #424943;padding-bottom:1rem}
a{color:#bbd7ab}h1{font-size:1.65rem;line-height:1.4}h2{font-size:1.15rem;margin-top:2rem;color:#d9e6d4}
article+article{margin-top:3rem;border-top:1px solid #424943;padding-top:1rem}code{font-size:.9em;overflow-wrap:anywhere}
</style></head><body><nav aria-label="剪輯指南"><a href="#workflow">剪輯操作</a><a href="#color">調色與對照</a><a href="#gif">GIF 製作與混剪</a><a href="/gif-guide.html">圖解</a><a href="#movement">角色與動作</a><a href="#delivery">交付檢查</a><a href="#platform">平台</a><a href="#recovery">排障</a><a href="ride-editor-skill.zip" download>下載 Codex skill</a></nav>
"""
    (frontend / "editing-guide.html").write_text(template + "\n".join(sections) + "\n</body></html>\n", encoding="utf-8")
    with ZipFile(frontend / "ride-editor-skill.zip", "w", compression=ZIP_DEFLATED) as archive:
        for relative in ("SKILL.md", *refs, "assets/subtitle-white-shadow.json"):
            archive.writestr("ride-editor/" + relative, (skill / relative).read_bytes())


if __name__ == "__main__":
    main()
