"""把 PyInstaller 产物目录扫成 WiX 片段（替代已从 WiX v5 移除的 heat）。

用法：
    python installer/harvest.py            # 读 dist\\MarkRec，写 installer\\AppFiles.wxs

输出结构：
    <DirectoryRef Id="INSTALLFOLDER"> 递归的 <Directory> 树
    <ComponentGroup Id="AppFiles">    每个文件一个 Component（Directory 属性直接指向目录 Id，Guid="*"）

Id 用「路径 -> 短哈希」生成，增量构建时稳定，且不超 WiX 的 72 字符上限。
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "dist" / "MarkRec"
OUT = ROOT / "installer" / "AppFiles.wxs"


def short_id(prefix: str, key: str) -> str:
    digest = hashlib.sha1(key.replace("\\", "/").lower().encode("utf-8")).hexdigest()[:12]
    return f"{prefix}{digest}"


def main() -> int:
    if not (SRC / "MarkRec.exe").exists():
        print(f"[harvest] 找不到 {SRC / 'MarkRec.exe'}，先跑 PyInstaller", file=sys.stderr)
        return 1

    tree: list[str] = []
    components: list[str] = []
    dir_ids: dict[Path, str] = {SRC: "INSTALLFOLDER"}

    def walk(folder: Path, indent: int) -> None:
        pad = "  " * indent
        for d in sorted(p for p in folder.iterdir() if p.is_dir()):
            rel = d.relative_to(SRC).as_posix()
            dir_id = short_id("dir", rel)
            dir_ids[d] = dir_id
            tree.append(f"{pad}<Directory Id={quoteattr(dir_id)} Name={quoteattr(d.name)}>")
            walk(d, indent + 1)
            tree.append(f"{pad}</Directory>")

        for f in sorted(p for p in folder.iterdir() if p.is_file()):
            rel = f.relative_to(SRC).as_posix()
            # 路径相对仓库根：wix build 按当前工作目录解析 Source，脚本里已 Set-Location 到根目录
            source = f"dist/MarkRec/{rel}"
            components.append(
                f'      <Component Id="{short_id("cmp", rel)}" '
                f'Directory="{dir_ids[folder]}" Guid="*">\n'
                f'        <File Id="{short_id("fil", rel)}" '
                f"Source={quoteattr(str(source))} KeyPath=\"yes\" />\n"
                f"      </Component>"
            )

    walk(SRC, 4)

    parts = [
        '<?xml version="1.0" encoding="utf-8"?>',
        "<!-- 由 installer/harvest.py 自动生成：不要手改，也不要提交到版本库 -->",
        '<Wix xmlns="http://wixtoolset.org/schemas/v4/wxs">',
        "  <Fragment>",
        '    <DirectoryRef Id="INSTALLFOLDER">',
        *tree,
        "    </DirectoryRef>",
        '    <ComponentGroup Id="AppFiles">',
        *components,
        "    </ComponentGroup>",
        "  </Fragment>",
        "</Wix>",
        "",
    ]
    OUT.write_text("\n".join(parts), encoding="utf-8")

    print(f"[harvest] {len(components)} 个文件 -> {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
