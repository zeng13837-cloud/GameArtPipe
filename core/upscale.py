"""
core/upscale.py — 卡通超分锐化
==============================================================================
realesrgan-ncnn-vulkan + RealESRGAN_x4plus_anime_6B
BSD-3 许可，可商用；核显/CPU 几秒跑完，无需高配独显。

注意：像素资源禁用本模块——像素必须最近邻整数倍缩放，
走超分会糊掉像素边缘。是否允许由 profile.style_lock.nearest_neighbor 决定。
==============================================================================
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from .matting import DependencyMissing


def realesrgan_binary() -> str:
    """定位 realesrgan-ncnn-vulkan 可执行文件。

    查找顺序：环境变量 GAMEARTPIPE_REALESRGAN → PATH → 常见安装位置。
    """
    env = os.environ.get("GAMEARTPIPE_REALESRGAN")
    if env and Path(env).exists():
        return env

    found = shutil.which("realesrgan-ncnn-vulkan")
    if found:
        return found

    for candidate in (
        Path("C:/tools/realesrgan/realesrgan-ncnn-vulkan.exe"),
        Path("D:/tools/realesrgan/realesrgan-ncnn-vulkan.exe"),
    ):
        if candidate.exists():
            return str(candidate)

    raise DependencyMissing(
        "动漫超分需要 realesrgan-ncnn-vulkan（BSD-3，可商用）。\n"
        "下载地址：github.com/xinntao/Real-ESRGAN/releases\n"
        "下载后设置环境变量 GAMEARTPIPE_REALESRGAN 指向 exe 路径，"
        "或把 exe 放进 C:/tools/realesrgan/。"
    )


def upscale(
    image: Image.Image,
    scale: int = 2,
    model: str = "RealESRGAN_x4plus_anime_6B",
    tile: int = 0,
) -> Image.Image:
    """动漫超分。scale 会被钳制到模型实际支持的倍率。

    anime_6B 模型原生 4x；请求 2x 时先 4x 再降采样，线条保持锐利。
    """
    if scale not in (2, 4):
        scale = 4 if scale >= 4 else 2

    exe = realesrgan_binary()
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        src = tmpdir / "in.png"
        dst = tmpdir / "out.png"
        image.convert("RGBA").save(src)

        cmd = [
            exe,
            "-i", str(src),
            "-o", str(dst),
            "-m", model,
            "-s", "4",
            "-f", "png",
        ]
        if tile > 0:
            cmd += ["-t", str(tile)]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0 or not dst.exists():
            raise RuntimeError(
                f"realesrgan 执行失败（退出码 {result.returncode}）：\n{result.stderr[-800:]}"
            )

        out = Image.open(dst).convert("RGBA")

    if scale == 2:
        out = out.resize(
            (image.width * 2, image.height * 2), Image.LANCZOS
        )
    return out


def nearest_upscale(image: Image.Image, scale: int) -> Image.Image:
    """最近邻整数倍缩放——像素资源的正确缩放方式。"""
    return image.convert("RGBA").resize(
        (image.width * scale, image.height * scale), Image.NEAREST
    )
