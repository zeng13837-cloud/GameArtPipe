"""
core/style_fx.py — 风格与色彩锁定
==============================================================================
职责：
1. LAB 色彩空间迁移 —— 把不同模型（Gemini / Seed / MiniMax）出的图拉齐到同一色温
2. 统一浓墨描边 —— 给透明角色补画统一粗细的浓墨外轮廓
3. 宣纸底纹 / 上下淡墨留白遮罩 —— 背景风格统一

这三个动作是全项目风格一致性的关键闸门：单张图好看不算过，
一批图放在一起必须像同一个世界的同一个笔触。
==============================================================================
"""
from __future__ import annotations

import glob
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from . import hex_to_rgb


def _find_paper_texture() -> Path | None:
    """在 shared_assets 里找宣纸纹理。"""
    base = Path(__file__).resolve().parent.parent / "shared_assets"
    for pattern in ("*paper*.png", "*xuanzhi*.png", "*宣纸*.png", "*texture*.png"):
        hits = glob.glob(str(base / pattern))
        if hits:
            return Path(hits[0])
    return None


def lab_color_transfer(
    source: Image.Image,
    reference: Image.Image,
    strength: float = 1.0,
) -> Image.Image:
    """LAB 色彩空间迁移：把 source 的色调拉到 reference 的分布上。

    strength=1.0 完全迁移，0.0 保持原样。
    用 scikit-image 的 match_histograms（需同通道数）。
    """
    try:
        from skimage.color import rgb2lab, lab2rgb
        from skimage.exposure import match_histograms
    except ImportError as exc:
        raise ImportError(
            "LAB 色彩迁移需要 scikit-image。安装命令：pip install scikit-image"
        ) from exc

    strength = max(0.0, min(1.0, strength))
    if strength == 0:
        return source

    src = source.convert("RGB")
    ref = reference.convert("RGB")

    # 有透明通道时只迁移 RGB，alpha 单独保留
    has_alpha = source.mode == "RGBA"
    alpha = source.split()[3] if has_alpha else None

    src_lab = rgb2lab(np.array(src))
    ref_lab = rgb2lab(np.array(ref))
    matched = match_histograms(src_lab, ref_lab, channel_axis=2)

    out = (lab2rgb(matched) * 255).astype(np.uint8)
    result = Image.fromarray(out, "RGB")
    if has_alpha and alpha is not None:
        result = result.convert("RGBA")
        result.putalpha(alpha)
    return result


def apply_ink_outline(
    image: Image.Image,
    color: str = "#1C1A17",
    width: int = 4,
    only_outer: bool = True,
) -> Image.Image:
    """给透明角色统一补画浓墨外轮廓。

    做法：对 alpha 做膨胀 → 用轮廓色填充 → 把原图盖回去。
    only_outer=True 时只画外扩的一圈（真正的外轮廓），
    False 时把内部所有透明空洞也描上（用于镂空服饰）。
    """
    try:
        import cv2
    except ImportError as exc:
        raise ImportError(
            "统一描边需要 opencv。安装命令：pip install opencv-python-headless"
        ) from exc

    rgba = image.convert("RGBA")
    arr = np.array(rgba)
    alpha = arr[..., 3]

    # 主体外轮廓：alpha 膨胀 width 像素再减去原 alpha
    kernel = np.ones((width * 2 + 1, width * 2 + 1), np.uint8)
    dilated = cv2.dilate(alpha, kernel, iterations=1)

    if only_outer:
        outline_mask = dilated.astype(np.int16) - alpha.astype(np.int16)
        outline_mask = np.clip(outline_mask, 0, 255).astype(np.uint8)
    else:
        # 内部空洞：闭运算后与原 alpha 的差
        closed = cv2.morphologyEx(alpha, cv2.MORPH_CLOSE, kernel)
        outline_mask = closed.astype(np.int16) - alpha.astype(np.int16)
        outline_mask = np.clip(outline_mask, 0, 255).astype(np.uint8)

    r, g, b = hex_to_rgb(color)
    arr[..., 0] = np.where(outline_mask > 0, r, arr[..., 0])
    arr[..., 1] = np.where(outline_mask > 0, g, arr[..., 1])
    arr[..., 2] = np.where(outline_mask > 0, b, arr[..., 2])
    arr[..., 3] = np.maximum(arr[..., 3], outline_mask)

    return Image.fromarray(arr, "RGBA")


def apply_paper_texture(
    image: Image.Image,
    opacity: float = 0.18,
    texture_path: Path | None = None,
) -> Image.Image:
    """叠加宣纸纹理层，统一背景与卡面的底纹质感。"""
    tex_path = texture_path or _find_paper_texture()
    if tex_path is None or not tex_path.exists():
        # 没有纹理资源时用程序生成的细噪点近似，不阻塞流程
        return _apply_paper_noise(image, opacity)

    texture = Image.open(tex_path).convert("RGBA")
    base = image.convert("RGBA")

    if texture.size != base.size:
        texture = texture.resize(base.size, Image.LANCZOS)

    tex = texture.copy()
    alpha = tex.split()[3]
    tex.putalpha(alpha.point(lambda v: int(v * opacity)))

    return Image.alpha_composite(base, tex)


def _apply_paper_noise(image: Image.Image, opacity: float) -> Image.Image:
    """程序生成的宣纸纤维噪点（无纹理资源时的兜底）。"""
    base = image.convert("RGBA")
    arr = np.array(base)
    rng = np.random.default_rng(20261209)

    h, w = arr.shape[:2]
    noise = rng.normal(0, 6, (h, w)).astype(np.float32)
    # 轻微模糊成纤维感
    noise_img = Image.fromarray(((noise + 128) / 255 * 255).astype(np.uint8), "L")
    noise_img = noise_img.filter(ImageFilter.GaussianBlur(0.6))
    noise = (np.array(noise_img).astype(np.float32) - 128.0)

    rgb = arr[..., :3].astype(np.float32)
    rgb += noise[..., None] * (opacity / 0.18)
    arr[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def apply_vertical_fade(
    image: Image.Image,
    top_ratio: float = 0.12,
    bottom_ratio: float = 0.38,
    strength: float = 1.0,
    paper_rgb: tuple[int, int, int] = (244, 239, 230),
) -> Image.Image:
    """上下淡墨留白渐隐遮罩。

    把画面顶部 top_ratio、底部 bottom_ratio 的区域向宣纸底色渐隐，
    让 UI 叠上去时文字清晰、界面与场景自然融合。
    """
    base = image.convert("RGBA")
    w, h = base.size

    top_px = int(h * top_ratio)
    bottom_px = int(h * bottom_ratio)
    if top_px <= 0 and bottom_px <= 0:
        return base

    mask = Image.new("L", (w, h), 255)
    pixels = mask.load()

    for y in range(top_px):
        t = y / max(1, top_px)
        v = int(255 * (1 - (1 - t) ** 1.6 * strength))
        for x in range(w):
            pixels[x, y] = max(0, min(255, v))

    for y in range(h - bottom_px, h):
        t = (h - 1 - y) / max(1, bottom_px)
        v = int(255 * (1 - (1 - t) ** 1.6 * strength))
        for x in range(w):
            pixels[x, y] = max(0, min(255, v))

    paper = Image.new("RGBA", (w, h), (*paper_rgb, 255))
    paper.putalpha(mask)
    return Image.alpha_composite(base, paper)


def fit_cover(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """按目标比例居中裁切（cover）：短边贴合，长边居中裁掉。"""
    tw, th = size
    src = image.convert("RGB")
    sw, sh = src.size

    scale = max(tw / sw, th / sh)
    nw, nh = max(tw, int(round(sw * scale))), max(th, int(round(sh * scale)))
    src = src.resize((nw, nh), Image.LANCZOS)

    left = (nw - tw) // 2
    top = (nh - th) // 2
    return src.crop((left, top, left + tw, top + th))


def nine_slice_preview(
    image: Image.Image,
    target_size: tuple[int, int],
    border: tuple[int, int, int, int],
) -> Image.Image:
    """九宫格（9-slice）拉伸测试。

    把源图按 border = (left, top, right, bottom) 切成 9 块：
    - 四角：原尺寸不拉伸
    - 四边：单轴拉伸
    - 中央：双轴拉伸
    用于验证按钮/弹窗/卡框切图在不同尺寸下是否变形。

    border 的四个值是从源图四边往内数的像素数。
    """
    src = image.convert("RGBA")
    sw, sh = src.size
    left, top, right, bottom = border

    # 边界合法性钳制
    left = max(0, min(left, sw // 2))
    right = max(0, min(right, sw // 2))
    top = max(0, min(top, sh // 2))
    bottom = max(0, min(bottom, sh // 2))

    tw, th = target_size
    if tw < left + right or th < top + bottom:
        raise ValueError(
            f"目标尺寸 {tw}×{th} 小于九宫格边界之和 "
            f"({left + right})×({top + bottom})，无法拉伸"
        )

    # 源图九块坐标
    sx = [0, left, sw - right, sw]
    sy = [0, top, sh - bottom, sh]
    # 目标图九块坐标
    tx = [0, left, tw - right, tw]
    ty = [0, top, th - bottom, th]

    out = Image.new("RGBA", (tw, th), (0, 0, 0, 0))

    for row in range(3):
        for col in range(3):
            piece = src.crop((sx[col], sy[row], sx[col + 1], sy[row + 1]))
            pw, ph = tx[col + 1] - tx[col], ty[row + 1] - ty[row]
            # 角块保持原尺寸像素；边块与中心块拉伸
            piece = piece.resize((pw, ph), Image.LANCZOS)
            out.paste(piece, (tx[col], ty[row]), piece)

    return out


def nine_slice_test_grid(
    image: Image.Image,
    border: tuple[int, int, int, int],
    sizes: list[tuple[int, int]] | None = None,
    bg_rgb: tuple[int, int, int] = (244, 239, 230),
) -> Image.Image:
    """生成九宫格拉伸测试板：同一张切图在多种尺寸下的表现并排显示。"""
    if sizes is None:
        sizes = [(120, 60), (200, 80), (320, 120), (160, 200), (280, 280), (480, 180)]

    previews = []
    for size in sizes:
        previews.append((size, nine_slice_preview(image, size, border)))

    max_w = max(p.width for _, p in previews)
    max_h = max(p.height for _, p in previews)
    cell_w = max_w + 24
    cell_h = max_h + 34
    cols = 3
    rows = (len(previews) + cols - 1) // cols

    from PIL import ImageDraw

    board = Image.new("RGB", (cols * cell_w + 12, rows * cell_h + 12), bg_rgb)
    draw = ImageDraw.Draw(board)

    for idx, (size, preview) in enumerate(previews):
        r, c = divmod(idx, cols)
        x = 12 + c * cell_w
        y = 12 + r * cell_h
        px = x + (max_w - preview.width) // 2 + 12
        py = y + 20
        board.paste(preview.convert("RGB"), (px, py), preview)
        draw.rectangle([px, py, px + preview.width, py + preview.height], outline=(180, 175, 165))
        draw.text((x + 12, y + 4), f"{size[0]}x{size[1]}", fill=(60, 55, 50))

    return board
