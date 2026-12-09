"""
core/matting.py — 抠图与透明通道处理
==============================================================================
两条完全不同的透明化路线，按资产类型选择，不要混用：

1. AI 智能抠图（角色/怪物/道具）
   rembg + BiRefNet / ISNet-Anime + OpenCV 去白边与色溢净化
   ⚠️ 版权红线：仅允许 birefnet-general / isnet-anime，严禁 RMBG-2.0（非商用）

2. VFX 灰度转透明（毛笔水墨笔触）
   OpenCV Luminance-to-Alpha，100% 保留飞白与墨点细节
   ⚠️ 走这条路线时不要做 AI 抠图——AI 会把飞白吃掉
==============================================================================
"""
from __future__ import annotations

import numpy as np
from PIL import Image

# 允许的商用抠图模型白名单（非此列表一律拒绝）
ALLOWED_MODELS = ("birefnet-general", "isnet-anime")
FORBIDDEN_MODELS = ("RMBG-2.0", "rmbg-2.0", "u2net")


class DependencyMissing(RuntimeError):
    """重依赖未安装。UI 应捕获此异常并展示安装提示，而不是崩溃。"""


def _check_model_allowed(model_name: str) -> None:
    if model_name in FORBIDDEN_MODELS:
        raise ValueError(
            f"模型 {model_name} 为非商用授权，禁止用于本项目。"
            f"请改用：{' / '.join(ALLOWED_MODELS)}"
        )
    if model_name not in ALLOWED_MODELS:
        raise ValueError(
            f"模型 {model_name} 不在白名单内。仅允许：{' / '.join(ALLOWED_MODELS)}"
        )


def ai_matte(
    image: Image.Image,
    model_name: str = "birefnet-general",
    alpha_matting: bool = True,
) -> Image.Image:
    """AI 智能抠图。返回带透明通道的 RGBA 图。

    需要 rembg。缺失时抛 DependencyMissing，由 UI 展示安装提示。
    """
    _check_model_allowed(model_name)
    try:
        from rembg import remove, new_session
    except ImportError as exc:
        raise DependencyMissing(
            "AI 抠图需要 rembg。安装命令：\n"
            "  pip install rembg onnxruntime\n"
            "模型权重会自动下载到 ~/.u2net 或 ONNX_HOME（可用环境变量改到 D 盘）。"
        ) from exc

    session = new_session(model_name)
    kwargs = {"session": session, "alpha_matting": alpha_matting}
    if alpha_matting:
        kwargs.update(alpha_matting_foreground_threshold=240)
        kwargs.update(alpha_matting_background_threshold=10)
        kwargs.update(alpha_matting_erode_size=10)
    out = remove(image.convert("RGBA"), **kwargs)
    return out.convert("RGBA")


def vfx_luminance_to_alpha(image: Image.Image, invert: bool = False) -> Image.Image:
    """VFX 灰度转透明：亮度即透明度。

    白色背景上的黑色笔触 → 黑色不透明、白色透明。
    invert=True 时反相（黑底白笔触场景）。
    毛笔飞白（半透明灰阶）会原样保留为半透明像素。
    """
    rgba = image.convert("RGBA")
    arr = np.array(rgba).astype(np.float32)
    lum = arr[..., :3].mean(axis=2)
    alpha = 255.0 - lum if not invert else lum
    arr[..., 3] = np.clip(alpha, 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def decontaminate_edges(
    image: Image.Image,
    erode_px: int = 1,
    color_decontam: bool = True,
) -> Image.Image:
    """去白边 / 去色溢净化。

    1) alpha 腐蚀：向外扩 1px 透明区，切掉抠图残留的白色晕边
    2) 色溢净化：把半透明边缘像素的颜色向不透明邻域拉回，避免白边染色
    """
    try:
        import cv2
    except ImportError as exc:
        raise DependencyMissing(
            "去白边需要 opencv。安装命令：pip install opencv-python-headless"
        ) from exc

    rgba = np.array(image.convert("RGBA"))
    alpha = rgba[..., 3]

    if erode_px > 0:
        kernel = np.ones((erode_px * 2 + 1, erode_px * 2 + 1), np.uint8)
        alpha = cv2.erode(alpha, kernel, iterations=1)

    if color_decontam:
        rgb = rgba[..., :3].astype(np.float32)
        a = alpha.astype(np.float32) / 255.0
        solid = a > 0.9
        if solid.any():
            # 每个半透明像素的颜色，用其邻域内不透明像素的均值替换
            mean_rgb = rgb[solid].mean(axis=0)
            edge = (a > 0) & (a <= 0.9)
            if edge.any():
                rgb[edge] = rgb[edge] * 0.25 + mean_rgb * 0.75

        rgba[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)

    rgba[..., 3] = alpha
    return Image.fromarray(rgba, "RGBA")


def remove_white_border(image: Image.Image, tolerance: int = 12) -> Image.Image:
    """裁掉四周与四角接近纯白的区域（AI 出图常见的白边残留）。

    只裁边缘，不动主体。用于白底原图在抠图前的预清理。
    """
    arr = np.array(image.convert("RGB")).astype(np.int16)
    h, w, _ = arr.shape
    non_white = np.any(np.abs(arr - 255) > tolerance, axis=2)

    if not non_white.any():
        return image

    rows = np.where(non_white.any(axis=1))[0]
    cols = np.where(non_white.any(axis=0))[0]
    if len(rows) == 0 or len(cols) == 0:
        return image

    top, bottom = int(rows[0]), int(rows[-1])
    left, right = int(cols[0]), int(cols[-1])
    # 留 1px 余量，避免切掉主体描边
    pad = 1
    box = (
        max(0, left - pad),
        max(0, top - pad),
        min(w, right + 1 + pad),
        min(h, bottom + 1 + pad),
    )
    return image.convert("RGB").crop(box)


def composite_on_paper(image: Image.Image, paper_rgb: tuple[int, int, int]) -> Image.Image:
    """把透明图贴到纯色底上，用于拉帘对比与预览（避免棋盘格干扰判读）。"""
    bg = Image.new("RGB", image.size, paper_rgb)
    bg.paste(image.convert("RGBA"), mask=image.convert("RGBA").split()[3])
    return bg
