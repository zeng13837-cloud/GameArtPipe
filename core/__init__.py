"""
GameArtPipe · 通用处理引擎
==============================================================================
配置驱动。严禁把任何具体游戏的尺寸、命名前缀、配色写死在本目录。
所有游戏特有参数一律从 profiles/<game>.json 读取。
==============================================================================
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILES_DIR = ROOT / "profiles"
WORKSPACE = ROOT / "workspace"
SHARED_ASSETS = ROOT / "shared_assets"


# ---------------------------------------------------------------------------
# Profile 载入
# ---------------------------------------------------------------------------
def list_profiles() -> list[str]:
    """返回所有可用 profile 名（不含 .json 后缀）。"""
    if not PROFILES_DIR.exists():
        return []
    return sorted(p.stem for p in PROFILES_DIR.glob("*.json"))


def load_profile(name: str) -> dict:
    """载入指定 profile。找不到时抛出带可用列表的异常，便于 UI 直接提示。"""
    path = PROFILES_DIR / f"{name}.json"
    if not path.exists():
        raise FileNotFoundError(
            f"profile '{name}' 不存在。可用：{', '.join(list_profiles())}"
        )
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def preset_of(profile: dict, preset_name: str) -> dict:
    """按名取导出预设；缺失时抛出可读错误。"""
    presets = profile.get("presets", {})
    if preset_name not in presets:
        raise KeyError(
            f"preset '{preset_name}' 不存在。可用：{', '.join(sorted(presets))}"
        )
    return presets[preset_name]


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    """'#RRGGBB' -> (r, g, b)。支持 3 位缩写。"""
    c = color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        raise ValueError(f"非法颜色值：{color}")
    return tuple(int(c[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def ensure_workspace() -> None:
    for sub in ("raw", "preview", "dist"):
        (WORKSPACE / sub).mkdir(parents=True, exist_ok=True)


def asset_path(*parts: str) -> Path:
    """shared_assets 下的资源路径。"""
    return SHARED_ASSETS.joinpath(*parts)


# ---------------------------------------------------------------------------
# 依赖可用性探测（全部惰性，缺依赖不阻塞启动）
# ---------------------------------------------------------------------------
def has_module(module: str) -> bool:
    try:
        __import__(module)
        return True
    except Exception:
        return False


def dependency_status() -> dict[str, bool]:
    """返回重依赖的可用性，供 UI 显示"需要安装"提示。"""
    return {
        "rembg": has_module("rembg"),
        "realesrgan": has_module("realesrgan_ncnn_vulkan"),
        "cv2": has_module("cv2"),
        "skimage": has_module("skimage"),
        "pyoxipng": has_module("pyoxipng"),
        "rectpack": has_module("rectpack"),
    }
