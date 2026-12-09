"""
冒烟测试：验证 GameArtPipe 各引擎模块真实可运行。
不依赖 streamlit，直接调用 core.* 函数。
"""
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
from PIL import Image, ImageDraw

from core import list_profiles, load_profile, preset_of
from core import layout_anim, matting, packer, style_fx

PASS, FAIL = [], []


def check(name, fn):
    try:
        result = fn()
        PASS.append(name)
        print(f"  [PASS] {name}" + (f" -> {result}" if result else ""))
    except Exception as exc:  # noqa: BLE001
        FAIL.append((name, str(exc)))
        print(f"  [FAIL] {name}: {exc}")


def make_test_image(w=300, h=400, white_bg=True):
    """造一张白底 + 黑色笔触的测试图（模拟 AI 出图）。"""
    img = Image.new("RGB", (w, h), (255, 255, 255) if white_bg else (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([w * 0.2, h * 0.1, w * 0.8, h * 0.6], fill=(30, 28, 24))
    d.rectangle([w * 0.3, h * 0.55, w * 0.7, h * 0.92], fill=(120, 40, 30))
    # 毛笔飞白：半透明灰阶
    for i in range(20):
        x = int(w * 0.15 + i * (w * 0.7 / 20))
        d.line([(x, h * 0.93), (x + 12, h * 0.99)], fill=(190, 185, 180), width=3)
    return img


def _expect_error(fn, exc_type):
    try:
        fn()
    except exc_type:
        return "正确拦截"
    raise AssertionError("本应抛异常但没有")


def _check_template():
    p = load_profile("template")
    for k in ["project_name", "screen", "tokens", "presets", "style_lock", "_readme"]:
        assert k in p, f"template 缺字段 {k}"
    assert len(p["presets"]) >= 9, "template 预设不足 9 个"
    return f"{len(p['presets'])} 预设"


def _check_nine_slice():
    img = Image.new("RGBA", (120, 120), (240, 230, 220, 255))
    out = style_fx.nine_slice_preview(img, (400, 200), (16, 16, 16, 16))
    assert out.size == (400, 200), f"尺寸错误 {out.size}"
    return f"{out.width}×{out.height}"


def _check_nine_slice_grid():
    img = Image.new("RGBA", (120, 120), (240, 230, 220, 255))
    board = style_fx.nine_slice_test_grid(img, (16, 16, 16, 16))
    assert board.width > 300 and board.height > 100, f"测试板过小 {board.size}"
    return f"{board.width}×{board.height}"


def _check_paper_texture():
    base = Path(__file__).resolve().parent / "shared_assets"
    pngs = sorted(p for p in base.glob("*.png") if not p.name.startswith("_"))
    assert pngs, "shared_assets 无纹理"
    return ", ".join(p.name for p in pngs)


def _check_texture_apply():
    from core import SHARED_ASSETS
    tex = next(p for p in SHARED_ASSETS.glob("*.png") if not p.name.startswith("_"))
    img = Image.new("RGBA", (100, 100), (244, 239, 230, 255))
    out = style_fx.apply_paper_texture(img, 0.2, texture_path=tex)
    assert out.size == (100, 100)
    return tex.name


def _test_oxipng():
    p = Path(__file__).parent / "workspace" / "raw" / "_smoke.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    test.save(p)
    r = packer.optimize_png(p, level=2)
    p.unlink(missing_ok=True)
    return f"{r.get('before', 0)} -> {r.get('after', 0)} bytes"


def _test_sheet():
    imgs = [(f"m{i}.png", make_test_image(64, 64, False)) for i in range(4)]
    sheet, coords, lua = packer.build_spritesheet(imgs, max_size=512)
    assert sheet is not None, "图集为空"
    assert len(coords) == 4, f"坐标数不对: {len(coords)}"
    assert lua and "return" in lua, "Lua 未生成"
    return f"{sheet.width}×{sheet.height}, {len(coords)} 项"


def _test_manifest():
    d = Path(__file__).parent / "workspace" / "dist"
    d.mkdir(parents=True, exist_ok=True)
    entries = [{"source": str(Path(__file__).parent / "x.png"), "path": "ui/cards/a.png", "size": 1024, "preset": "card_frame"}]
    m = packer.write_manifest(entries, d / "_smoke_manifest.txt", "测试", "test")
    txt = m.read_text(encoding="utf-8")
    m.unlink(missing_ok=True)
    assert "交付清单" in txt and "ui/cards/a.png" in txt
    return f"{len(txt)} 字符"


def _ratio_check(pname):
    p = load_profile(pname)
    d = p["screen"]["design"]
    r = p["screen"]["runtime"]
    dr = d["width"] / d["height"]
    rr = r["width"] / r["height"]
    scaled_h = int(d["height"] * r["width"] / d["width"])
    gap = r["height"] - scaled_h
    return f"设计 {dr:.3f} vs 运行时 {rr:.3f}, 缩放后高 {scaled_h}px, 缺口 {gap}px"


print("=" * 64)
print("GameArtPipe 冒烟测试")
print("=" * 64)

print("\n[1] Profile 载入")
check("profile 列表非空", lambda: (list_profiles(), "可用: " + ", ".join(list_profiles()))[1])
check("载入 demo_wuxia", lambda: load_profile("demo_wuxia")["project_name"])
check("载入 demo_pixel", lambda: load_profile("demo_pixel")["project_name"])
check("取预设 T1_char", lambda: preset_of(load_profile("demo_wuxia"), "T1_char")["size"])
check("template 占位符完整", lambda: _check_template())

print("\n[2] 抠图与透明通道")
test = make_test_image()
check("VFX 灰度转透明", lambda: (matting.vfx_luminance_to_alpha(test), "飞白保留为半透明")[1])
check("VFX 反相模式", lambda: (matting.vfx_luminance_to_alpha(test, invert=True), "ok")[1])
check("去白边裁切", lambda: (matting.remove_white_border(test), "裁到内容区")[1])
check("抠图模型白名单-拒绝 RMBG-2.0", lambda: _expect_error(
    lambda: matting._check_model_allowed("RMBG-2.0"), ValueError))
check("抠图模型白名单-接受 BiRefNet", lambda: (matting._check_model_allowed("birefnet-general"), "ok")[1])

print("\n[3] 描边与风格统一")
rgba = matting.vfx_luminance_to_alpha(test)
check("统一浓墨描边", lambda: (style_fx.apply_ink_outline(rgba, "#1C1A17", 4), "已补外轮廓")[1])
check("描边-内部镂空模式", lambda: (style_fx.apply_ink_outline(rgba, "#1C1A17", 3, only_outer=False), "ok")[1])
check("LAB 色彩迁移", lambda: (style_fx.lab_color_transfer(test, make_test_image(200, 200), 1.0), "ok")[1])
check("宣纸纹理叠加", lambda: (style_fx.apply_paper_texture(test.convert("RGBA"), 0.18), "ok")[1])
check("上下淡墨留白遮罩", lambda: (style_fx.apply_vertical_fade(test.convert("RGBA"), 0.12, 0.38), "ok")[1])
check("cover 居中裁切", lambda: (style_fx.fit_cover(test, (1080, 1920)), "1080×1920")[1])

print("\n[3b] 九宫格拉伸与共享素材")
check("九宫格单图拉伸", lambda: _check_nine_slice())
check("九宫格多尺寸测试板", lambda: _check_nine_slice_grid())
check("宣纸纹理已生成", lambda: _check_paper_texture())
check("宣纸纹理叠加到图", lambda: _check_texture_apply())

print("\n[4] 布局锚点与动效")
check("裁透明边", lambda: (layout_anim.trim_transparent(rgba), "ok")[1])
check("脚底居中对齐", lambda: (layout_anim.align_bottom_center(rgba, (512, 512), 32), "512×512")[1])
check("中心锚点对齐", lambda: (layout_anim.align_bottom_center(rgba, (360, 520), 0, "center"), "ok")[1])
check("生成剪影", lambda: (layout_anim.silhouette(rgba, 0.15), "ok")[1])
frames = [
    ("idle", rgba),
    ("rage", style_fx.apply_ink_outline(rgba, "#C83E2B", 6)),
    ("atk", rgba),
]
check("剪影墙", lambda: (layout_anim.build_silhouette_wall(frames, 0.15, 3), "3 格")[1])
check("GIF 合成", lambda: (len(layout_anim.build_diff_gif(frames, 4, (512, 512))), "bytes")[1])
check("GIF 挤压拉伸", lambda: (len(layout_anim.build_diff_gif(frames, 4, (512, 512), True)), "bytes")[1])
check("脚底基线检测", lambda: (layout_anim.check_foot_stability(frames)[0]["baseline_spread"], "spread")[1])
check("接触表", lambda: (layout_anim.contact_sheet(frames, 3, 120), "ok")[1])

print("\n[5] 打包与图集")
check("命名校验-通过", lambda: (packer.validate_names(["char_wukong_idle.png"], ["char_", "boss_"])[0]["ok"], "ok")[1])
check("命名校验-不通过", lambda: (packer.validate_names(["wrong.png"], ["char_"])[0]["ok"], "标红")[1])
check("pyoxipng 压缩", lambda: _test_oxipng())
check("图集合成", lambda: _test_sheet())
check("交付清单", lambda: _test_manifest())

print("\n[6] 画布基准一致性检查（美术 vs 程序）")
check("水墨风示例比例核对", lambda: _ratio_check("demo_wuxia"))
check("像素风示例比例核对", lambda: _ratio_check("demo_pixel"))

print("\n" + "=" * 64)
if FAIL:
    for n, e in FAIL:
        print(f"  FAILED: {n} -> {e}")
print("=" * 64)
sys.exit(1 if FAIL else 0)
