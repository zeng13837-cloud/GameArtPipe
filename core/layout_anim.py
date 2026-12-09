"""
core/layout_anim.py — 裁切、锚点对齐、剪影验收、GIF 动效预览
==============================================================================
这一组功能是"防返工"的关键：
- 剪影墙：15% 纯黑剪影，1 秒认不出是谁就重画轮廓，别堆碎花细节
- 脚底锚点对齐：差分切换时脚底不抖，角色不会"浮起来"或"陷进去"
- GIF 动效预览：切动作时基线是否稳定，肉眼直接看，不用脑补
==============================================================================
"""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import hex_to_rgb


def trim_transparent(image: Image.Image, padding: int = 0) -> Image.Image:
    """裁掉透明边，保留主体。padding 为额外留白像素。"""
    rgba = image.convert("RGBA")
    arr = np.array(rgba)
    alpha = arr[..., 3]
    ys, xs = np.where(alpha > 0)
    if len(ys) == 0:
        return rgba
    top, bottom = int(ys.min()), int(ys.max())
    left, right = int(xs.min()), int(xs.max())
    top = max(0, top - padding)
    left = max(0, left - padding)
    bottom = min(rgba.height, bottom + 1 + padding)
    right = min(rgba.width, right + 1 + padding)
    return rgba.crop((left, top, right, bottom))


def align_bottom_center(
    image: Image.Image,
    canvas_size: tuple[int, int],
    bottom_pad: int = 0,
    anchor: str = "bottom_center",
) -> Image.Image:
    """按锚点把图放进目标画布。

    bottom_center：脚底居中，距底边 bottom_pad 像素（角色/怪物专用）。
    center：整体居中（卡框/图标/VFX 专用）。
    """
    cw, ch = canvas_size
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    src = image.convert("RGBA")

    if anchor == "bottom_center":
        x = (cw - src.width) // 2
        y = ch - bottom_pad - src.height
        # 源图比画布还大时按底部对齐裁切，保证脚底基线正确
        if src.height > ch - bottom_pad:
            src = src.crop((0, src.height - (ch - bottom_pad), src.width, src.height))
            y = bottom_pad
    elif anchor == "center":
        x = (cw - src.width) // 2
        y = (ch - src.height) // 2
    elif anchor == "top_center":
        x = (cw - src.width) // 2
        y = 0
    else:
        x, y = 0, 0

    canvas.paste(src, (x, y), src)
    return canvas


def silhouette(
    image: Image.Image,
    scale: float = 0.15,
    fill: str = "#000000",
    padding: int = 2,
) -> Image.Image:
    """生成纯黑剪影（按 scale 缩放）。用于剪影辨识度测试。"""
    rgba = image.convert("RGBA")
    alpha = rgba.split()[3]
    solid = Image.new("RGBA", rgba.size, (*hex_to_rgb(fill), 255))
    solid.putalpha(alpha)

    w = max(1, int(rgba.width * scale))
    h = max(1, int(rgba.height * scale))
    small = solid.resize((w, h), Image.LANCZOS)

    out = Image.new("RGBA", (w + padding * 2, h + padding * 2), (255, 255, 255, 0))
    out.paste(small, (padding, padding), small)
    return out


def build_silhouette_wall(
    images: list[tuple[str, Image.Image]],
    scale: float = 0.15,
    columns: int = 6,
    label: bool = True,
) -> Image.Image:
    """生成剪影验收墙：所有角色纯黑剪影拼成一张图。

    images 为 [(文件名, 图), ...]。一行放不下则换行。
    """
    if not images:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0))

    cells: list[Image.Image] = []
    for _name, img in images:
        cells.append(silhouette(img, scale=scale))

    cell_w = max(c.width for c in cells)
    cell_h = max(c.height for c in cells)
    label_h = 16 if label else 0
    cols = max(1, columns)
    rows = (len(cells) + cols - 1) // cols

    wall = Image.new("RGB", (cols * (cell_w + 12) + 12, rows * (cell_h + label_h + 12) + 12), (250, 250, 250))
    draw = ImageDraw.Draw(wall)

    for idx, (name, _img) in enumerate(images):
        r, c = divmod(idx, cols)
        x = 12 + c * (cell_w + 12)
        y = 12 + r * (cell_h + label_h + 12)

        cell = cells[idx]
        wall.paste(cell.convert("RGB"), (x + (cell_w - cell.width) // 2, y), cell)
        if label:
            short = name.split("/")[-1][:18]
            draw.text((x + 2, y + cell_h + 2), short, fill=(40, 40, 40))

    return wall


def build_diff_gif(
    frames: list[tuple[str, Image.Image]],
    fps: int = 4,
    canvas_size: tuple[int, int] | None = None,
    simulate_squash: bool = False,
) -> bytes:
    """合成透明底序列帧 GIF，用于检查差分切换时脚底是否抖动。

    canvas_size 给定时所有帧会先对齐到同一画布（脚底锚点一致），
    这样 GIF 里的跳动就是真实的脚底抖动，而不是缩放差异。
    simulate_squash=True 时叠加挤压拉伸呼吸效果，模拟程序侧弹性动效。
    """
    if not frames:
        raise ValueError("frames 为空，无法合成 GIF")

    prepared = []
    for _name, img in frames:
        frame = img.convert("RGBA")
        if canvas_size:
            from . import ROOT  # noqa: F401  (保持导入路径一致)
        prepared.append(frame)

    if canvas_size:
        cw, ch = canvas_size
        aligned = []
        for frame in prepared:
            canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            x = (cw - frame.width) // 2
            y = ch - frame.height
            canvas.paste(frame, (x, y), frame)
            aligned.append(canvas)
        prepared = aligned

    if simulate_squash:
        prepared = [_squash_breath(f, i, len(prepared)) for i, f in enumerate(prepared)]

    buf = io.BytesIO()
    prepared[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=prepared[1:],
        duration=int(1000 / max(1, fps)),
        loop=0,
        disposal=2,
        transparency=0,
    )
    return buf.getvalue()


def _squash_breath(frame: Image.Image, index: int, total: int) -> Image.Image:
    """模拟挤压拉伸呼吸：纵向按 sin 曲线缩放，底部基线锚定不动。"""
    import math

    if total <= 1:
        return frame
    phase = index / total * 2 * math.pi
    # 缩放幅度 ±3%
    sy = 1.0 + 0.03 * math.sin(phase)
    sx = 1.0 / math.sqrt(sy)
    w, h = frame.size
    nw, nh = max(1, int(w * sx)), max(1, int(h * sy))

    scaled = frame.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    # 底部锚定：底部保持不动，只往上顶
    canvas.paste(scaled, ((w - nw) // 2, h - nh), scaled)
    return canvas


def check_foot_stability(
    frames: list[tuple[str, Image.Image]],
) -> list[dict]:
    """检测各帧脚底基线是否一致。

    返回每帧的底部可见像素 y 坐标与最低点。若各帧最低点差异超过阈值，
    说明切换差分时角色会抖动，必须重出或重新对齐。
    """
    results = []
    for name, img in frames:
        arr = np.array(img.convert("RGBA"))
        alpha = arr[..., 3]
        ys, _xs = np.where(alpha > 8)
        lowest = int(ys.max()) if len(ys) else -1
        results.append({"name": name, "lowest_y": lowest, "has_content": lowest >= 0})

    if results:
        lows = [r["lowest_y"] for r in results if r["has_content"]]
        spread = (max(lows) - min(lows)) if len(lows) > 1 else 0
        for r in results:
            r["baseline_spread"] = spread
    return results


def contact_sheet(
    images: list[tuple[str, Image.Image]],
    columns: int = 5,
    thumb: int = 180,
    bg: tuple[int, int, int] = (244, 239, 230),
) -> Image.Image:
    """生成资产总览接触表（带文件名），用于批量验收。"""
    if not images:
        return Image.new("RGB", (1, 1), bg)

    rows = (len(images) + columns - 1) // columns
    cell = thumb + 20
    sheet = Image.new("RGB", (columns * cell + 12, rows * (cell + 18) + 12), bg)
    draw = ImageDraw.Draw(sheet)

    for idx, (name, img) in enumerate(images):
        r, c = divmod(idx, columns)
        x = 12 + c * cell
        y = 12 + r * (cell + 18)

        rgba = img.convert("RGBA")
        scale = min(thumb / rgba.width, thumb / rgba.height, 1.0)
        nw, nh = max(1, int(rgba.width * scale)), max(1, int(rgba.height * scale))
        small = rgba.resize((nw, nh), Image.LANCZOS)
        sheet.paste(small.convert("RGB"), (x + (thumb - nw) // 2, y + (thumb - nh) // 2), small)

        draw.rectangle([x, y, x + thumb, y + thumb], outline=(215, 210, 200))
        draw.text((x + 2, y + thumb + 3), name.split("/")[-1][:22], fill=(60, 55, 50))

    return sheet
