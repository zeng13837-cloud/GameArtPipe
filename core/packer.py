"""
core/packer.py — 命名校验、压缩、图集与交付打包
==============================================================================
交付前最后一道闸门：
1. 按 profile.presets[*].prefixes 校验文件名，不合规的标红提醒
2. pyoxipng 无损压缩（可选同步导出 WebP）
3. 两种导出模式：
   a) 规范目录结构 + 自动编写 交付清单.txt + 打成 .zip
   b) rectpack 合成 Sprite Sheet 大图集 + 导出 JSON/Lua 坐标表
==============================================================================
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from PIL import Image

from . import hex_to_rgb


def validate_names(
    filenames: list[str],
    prefixes: list[str],
) -> list[dict]:
    """校验文件名是否符合命名前缀规范。返回每个文件的校验结果。"""
    results = []
    for fn in filenames:
        ok = any(fn.startswith(p) for p in prefixes)
        results.append({"name": fn, "ok": ok, "matched": [p for p in prefixes if fn.startswith(p)]})
    return results


def optimize_png(
    path: Path,
    level: int = 4,
    webp: bool = False,
) -> dict:
    """pyoxipng 无损压缩，可选同步导出 WebP。返回处理结果。"""
    result: dict = {"path": str(path), "webp": None, "before": path.stat().st_size, "after": path.stat().st_size}

    try:
        import pyoxipng

        pyoxipng.optimize_png(str(path), level=level, strip=True)
        result["after"] = path.stat().st_size
    except ImportError:
        result["error"] = "pyoxipng 未安装，跳过无损压缩（pip install pyoxipng）"

    if webp:
        try:
            img = Image.open(path)
            webp_path = path.with_suffix(".webp")
            img.save(webp_path, "WEBP", quality=90, method=6)
            result["webp"] = str(webp_path)
        except Exception as exc:  # noqa: BLE001
            result["webp_error"] = str(exc)

    if result["before"] > 0:
        saved = result["before"] - result["after"]
        result["saved_ratio"] = f"{saved / result['before'] * 100:.1f}%"
    return result


def write_manifest(
    entries: list[dict],
    out_path: Path,
    project_name: str,
    profile_name: str,
) -> Path:
    """编写 交付清单.txt。"""
    lines = [
        "=" * 60,
        f"《{project_name}》美术资产交付清单",
        "=" * 60,
        f"生成时间：{__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"配置档案：{profile_name}.json",
        f"资产总数：{len(entries)}",
        "",
        "-" * 60,
        "资产明细",
        "-" * 60,
    ]

    for e in entries:
        size_kb = e.get("size", 0) / 1024
        lines.append(f"  {e['path']:<44} {size_kb:>8.1f} KB")
        if e.get("preset"):
            lines.append(f"      预设：{e['preset']}  尺寸：{e.get('size_px', '-')}")

    lines += ["", "-" * 60, "验收要点", "-" * 60]
    lines += [
        "  [ ] 全部文件已按配置的命名前缀校验通过",
        "  [ ] 角色/怪物脚底锚点已对齐（切差分不抖动）",
        "  [ ] 15% 纯黑剪影 1 秒可辨认",
        "  [ ] 真机 9:16 沙盒无 UI 遮挡",
        "  [ ] PNG-24 透明通道已确认",
    ]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def pack_zip(
    entries: list[dict],
    out_zip: Path,
    project_name: str,
    profile_name: str,
    manifest_name: str = "交付清单.txt",
) -> Path:
    """把资产打成规范目录结构的 Zip，并附交付清单。"""
    out_zip.parent.mkdir(parents=True, exist_ok=True)

    manifest_lines = [f"《{project_name}》美术资产交付清单", f"配置：{profile_name}.json", ""]
    for e in entries:
        manifest_lines.append(f"{e['path']}\t{e.get('size', 0)} bytes")

    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for e in entries:
            src = Path(e["source"])
            if src.exists():
                zf.write(src, arcname=e["path"])
        zf.writestr(manifest_name, "\n".join(manifest_lines))

    return out_zip


def build_spritesheet(
    images: list[tuple[str, Image.Image]],
    max_size: int = 2048,
    padding: int = 2,
    export_lua: bool = True,
    lua_name: str = "SpriteSheet",
) -> tuple[Image.Image | None, dict, str | None]:
    """用 rectpack 合成 Sprite Sheet 大图集，并导出坐标表。

    返回 (图集, 坐标字典, Lua 坐标源码或 None)。
    图集超过 max_size 时返回 None（需要减小素材或调大上限）。

    注意：rectpack 0.2.x 的 pack() 不接受 padding 参数，
    间距通过 add_rect 时把矩形放大 padding 来实现。
    """
    try:
        from rectpack import newPacker, MaxRectsBssf
    except ImportError:
        raise ImportError(
            "图集合成需要 rectpack。安装命令：pip install rectpack"
        )

    packer = newPacker(pack_algo=MaxRectsBssf, rotation=False)
    for name, img in images:
        rgba = img.convert("RGBA")
        # 放大矩形以留出间距，最后贴图时只取左上角 w×h 部分
        packer.add_rect(rgba.width + padding, rgba.height + padding, rid=name)

    # 离线模式必须先声明画布尺寸，否则 pack() 会静默返回空。
    # 先按素材总面积估一个画布，再让 packer 自己找最优排布。
    est_w = int((sum(i.width for _, i in images) + padding * len(images)) ** 0.5) + padding
    est_h = int((sum(i.height for _, i in images) + padding * len(images)) ** 0.5) + padding
    est_w = max(est_w, max((i.width for _, i in images), default=1) + padding)
    est_h = max(est_h, max((i.height for _, i in images), default=1) + padding)

    # 画布放大到 max_size，由 packer 在其中寻找最优排布
    packer.add_bin(max_size, max_size, count=1)

    packer.pack()
    if not packer:
        return None, {}, None

    # rect_list() 返回 6 元组 (x, y, bin_x, w, h, rid)。
    # 注意：迭代 packer 得到的是 bin 容器而非矩形，必须用 rect_list()。
    rects = packer.rect_list()
    if not rects:
        return None, {}, None

    min_x = min(r[0] for r in rects)
    min_y = min(r[1] for r in rects)
    max_x = max(r[0] + r[3] for r in rects)
    max_y = max(r[1] + r[4] for r in rects)
    total_w = max_x - min_x
    total_h = max_y - min_y

    if total_w > max_size or total_h > max_size:
        return None, {
            "error": f"图集尺寸 {total_w}×{total_h} 超过上限 {max_size}，请减小素材或调大上限",
            "total_w": total_w,
            "total_h": total_h,
        }, None

    sheet = Image.new("RGBA", (total_w, total_h), (0, 0, 0, 0))
    coords: dict[str, dict] = {}
    src_map = dict(images)

    for x, y, _bx, w, h, rid in rects:
        # rectpack 坐标原点在左下，需翻转为左上；w/h 含 padding，贴图时去掉
        img_w = max(1, w - padding)
        img_h = max(1, h - padding)
        top = total_h - (y - min_y) - h

        src = src_map[rid].convert("RGBA")
        sheet.paste(src, (x - min_x, top), src)
        coords[rid] = {"x": x - min_x, "y": top, "w": img_w, "h": img_h}

    lua_src = None
    if export_lua:
        lines = [
            "-- Sprite Sheet 坐标表（由 GameArtPipe 自动生成）",
            f"local {lua_name} = {{",
        ]
        for rid, c in sorted(coords.items()):
            lines.append(
                f'    ["{rid}"] = {{ x = {c["x"]}, y = {c["y"]}, w = {c["w"]}, h = {c["h"]} }},'
            )
        lines.append("}")
        lines.append(f"return {lua_name}")
        lua_src = "\n".join(lines)

    return sheet, coords, lua_src


def export_webp(src: Path, dst: Path, quality: int = 90) -> Path:
    """同步导出 WebP（可选）。"""
    img = Image.open(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    img.save(dst, "WEBP", quality=quality, method=6)
    return dst


def paper_background(size: tuple[int, int], paper_rgb: str = "#F4EFE6") -> Image.Image:
    """纯宣纸底图，用于预览与占位。"""
    return Image.new("RGB", size, hex_to_rgb(paper_rgb))
