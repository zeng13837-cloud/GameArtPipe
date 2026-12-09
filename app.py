"""
GameArtPipe — 本地 2D 游戏美术后处理工作台
==============================================================================
Python + Streamlit，配置驱动。跨项目复用：换游戏只需新增 profiles/<game>.json。

启动：
    .venv\\Scripts\\python.exe -m streamlit run app.py

设计约束：
- 顶部全局栏下拉切换 profile
- 重依赖（rembg / realesrgan）全部惰性导入，缺失时页面照常启动
- 任何游戏特有数值一律来自 profile，代码里不写死
- Tab1 集成左右拉帘对比 + 差分图勾选 + GIF 动效
- Tab3 分别选择背景/主角/敌人/卡牌 + 九宫格 9-slice 测试器
==============================================================================
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import streamlit as st
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import (  # noqa: E402
    ROOT,
    SHARED_ASSETS,
    WORKSPACE,
    dependency_status,
    list_profiles,
    load_profile,
    preset_of,
)
from core import layout_anim, matting, packer, style_fx  # noqa: E402
from core.matting import DependencyMissing  # noqa: E402

st.set_page_config(
    page_title="GameArtPipe · 美术流水线",
    page_icon="🎨",
    layout="wide",
    initial_sidebar_state="collapsed",
)


# ---------------------------------------------------------------------------
# 全局状态与顶部全局栏
# ---------------------------------------------------------------------------
def init_state() -> None:
    if "profile_name" not in st.session_state:
        profiles = list_profiles()
        st.session_state.profile_name = profiles[0] if profiles else None


def render_topbar() -> dict | None:
    """顶部全局栏：下拉切换 profiles/*.json（v2.1 §六 的明确要求）。"""
    profiles = list_profiles()
    if not profiles:
        st.error("profiles/ 目录下没有配置文件")
        return None

    current = st.session_state.profile_name
    if current not in profiles:
        current = profiles[0]

    c1, c2, c3 = st.columns([2, 1, 1])
    with c1:
        name = st.selectbox(
            "配置档案",
            profiles,
            index=profiles.index(current),
            format_func=lambda p: load_profile(p).get("project_name", p),
            label_visibility="collapsed",
            help="切换后全部预设、色板、布局分区随之切换",
        )
    st.session_state.profile_name = name
    profile = load_profile(name)

    with c2:
        design = profile.get("screen", {}).get("design", {})
        st.caption(f"画布 {design.get('width', '?')}×{design.get('height', '?')}")
    with c3:
        status = dependency_status()
        missing = [k for k, v in status.items() if not v and k in ("rembg", "realesrgan")]
        if missing:
            st.caption(f"⚠️ 可选依赖未装：{', '.join(missing)}（基础功能不受影响）")
        else:
            st.caption("✅ 全部依赖就绪")

    st.divider()
    return profile


def show_dep_error(exc: Exception) -> None:
    st.warning(str(exc))


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGBA").save(buf, format="PNG")
    return buf.getvalue()


def _rgb(hex_color: str) -> tuple[int, int, int]:
    c = hex_color.lstrip("#")
    return tuple(int(c[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# 左右拉帘对比（优雅降级：缺组件时用两列并排）
# ---------------------------------------------------------------------------
def render_comparison(before: Image.Image, after: Image.Image, caption: str = "") -> None:
    """v2.1 §六 要求集成 streamlit-image-comparison 左右拉帘。"""
    try:
        from streamlit_image_comparison import image_comparison

        image_comparison(
            img1=before.convert("RGB"),
            img2=after.convert("RGB"),
            label1="原图",
            label2="处理后",
            starting_position=50,
            width=560,
        )
        if caption:
            st.caption(caption)
    except ImportError:
        st.caption("⚠️ 未安装 streamlit-image-comparison，暂用并排对比（pip install streamlit-image-comparison）")
        c1, c2 = st.columns(2)
        with c1:
            st.image(before, caption="原图", width="stretch")
        with c2:
            st.image(after, caption="处理后", width="stretch")


# ---------------------------------------------------------------------------
# Tab 1 · 角色与精灵工坊
# ---------------------------------------------------------------------------
def tab_sprites(profile: dict) -> None:
    st.header("Tab 1 · 角色与精灵工坊")
    st.caption("批量拖拽白底原图 → 抠图 / 超分 / 描边 / 锚点对齐 → 拉帘对比 → 剪影验收 → GIF 动效预览")

    presets = profile.get("presets", {})
    preset_names = list(presets.keys())
    c1, c2, c3 = st.columns([2, 1, 1])

    with c1:
        preset_name = st.selectbox("目标预设", preset_names)
    preset = presets[preset_name]

    with c2:
        model_name = st.selectbox(
            "抠图模型",
            list(matting.ALLOWED_MODELS),
            help="仅允许商用授权模型。RMBG-2.0 为非商用，已在代码层硬拦截。",
        )
    with c3:
        target_w, target_h = preset.get("size", (512, 512))
        st.metric("目标尺寸", f"{target_w}×{target_h}")

    uploaded = st.file_uploader(
        "拖入白底原图（可多选）",
        type=["png", "jpg", "jpeg", "webp"],
        accept_multiple_files=True,
        key="sprite_upload",
    )

    st.markdown("**处理开关**")
    o1, o2, o3, o4, o5 = st.columns(5)
    with o1:
        use_ai_matte = st.checkbox("AI 智能抠图", value=True)
    with o2:
        use_vfx_luma = st.checkbox("VFX 灰度转透明", value=False, help="毛笔笔触专用，保留飞白；不要与 AI 抠图同开")
    with o3:
        use_upscale = st.checkbox("动漫超分", value=False)
    with o4:
        use_outline = st.checkbox("统一浓墨描边", value=True)
    with o5:
        use_align = st.checkbox("裁透明边 + 锚点对齐", value=True)

    if use_ai_matte and use_vfx_luma:
        st.warning("AI 抠图与 VFX 灰度转透明请勿同时开启——AI 会把毛笔飞白吃掉。已按 VFX 优先处理。")
        use_ai_matte = False

    up_scale = st.slider("超分倍率", 2, 4, 2, step=2)
    outline_px = st.slider("描边粗细（px）", 0, 10, profile.get("style_lock", {}).get("ink_outline_px", 4))
    outline_color = st.color_picker(
        "描边色", profile.get("style_lock", {}).get("ink_outline_color", "#1C1A17")
    )

    if not uploaded:
        st.info("拖入原图开始。上传的文件不会离开本机。")
        return

    processed: list[tuple[str, Image.Image]] = []
    errors: list[str] = []

    for f in uploaded:
        try:
            img = Image.open(io.BytesIO(f.getvalue())).convert("RGB")
            name = f.name

            if use_vfx_luma:
                img = matting.vfx_luminance_to_alpha(img)
            elif use_ai_matte:
                img = matting.ai_matte(img, model_name=model_name)
                img = matting.decontaminate_edges(img)

            if use_upscale and not profile.get("style_lock", {}).get("nearest_neighbor"):
                try:
                    from core import upscale as up

                    img = up.upscale(img, scale=up_scale)
                except (DependencyMissing, ImportError) as exc:
                    errors.append(f"{name}：超分跳过 —— {exc}")

            if use_outline and outline_px > 0:
                img = style_fx.apply_ink_outline(
                    img, color=outline_color, width=outline_px, only_outer=True
                )

            if use_align:
                img = layout_anim.trim_transparent(img)
                img = layout_anim.align_bottom_center(
                    img,
                    (target_w, target_h),
                    bottom_pad=preset.get("bottom_pad", 0),
                    anchor=preset.get("anchor", "bottom_center"),
                )

            processed.append((name, img))
        except DependencyMissing as exc:
            errors.append(f"{f.name}：{exc}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{f.name}：处理失败 {exc}")

    for e in errors:
        st.error(e)

    if not processed:
        return

    st.divider()

    # ---- 左右拉帘对比（v2.1 §六 明确要求）----
    st.subheader("拉帘对比（拖动查看抠图细节）")
    compare_idx = st.selectbox(
        "选择要对比的资产",
        range(len(processed)),
        format_func=lambda i: processed[i][0],
        key="compare_idx",
    )
    before_img = Image.open(io.BytesIO(uploaded[compare_idx].getvalue())).convert("RGB")
    after_img = processed[compare_idx][1]
    render_comparison(before_img, after_img)

    # ---- 处理结果网格 ----
    st.subheader("处理结果预览")
    cols = st.columns(min(len(processed), 5))
    for i, (name, img) in enumerate(processed):
        with cols[i % len(cols)]:
            st.image(img.convert("RGB"), caption=name.split("/")[-1], width="stretch")
            st.download_button(
                "下载",
                data=_png_bytes(img),
                file_name=Path(name).stem + ".png",
                mime="image/png",
                key=f"dl_{i}_{name}",
            )

    # ---- 剪影验收墙 ----
    st.subheader("剪影验收墙（15% 纯黑 · 1 秒认不出就重画轮廓）")
    scale = profile.get("style_lock", {}).get("silhouette_scale", 0.15)
    wall = layout_anim.build_silhouette_wall(processed, scale=scale, columns=min(6, len(processed)))
    st.image(wall, caption="剪影验收墙", width="stretch")

    # ---- 差分图勾选 + GIF（v2.1 §六 要求"勾选多张差分图"）----
    st.subheader("差分动效预览（勾选多张差分图合成 GIF）")
    names = [n for n, _ in processed]
    selected = st.multiselect(
        "勾选要合成 GIF 的差分图（如 _idle / _atk / _hit）",
        options=names,
        default=names if len(names) <= 4 else names[:4],
        help="按勾选顺序播放。脚底基线不一致时会报红。",
    )
    if len(selected) >= 2:
        fps = profile.get("style_lock", {}).get("gif_fps", 4)
        squash = st.checkbox("模拟挤压拉伸呼吸动效", value=True)
        frame_map = dict(processed)
        frames = [(n, frame_map[n]) for n in selected]

        gif = layout_anim.build_diff_gif(
            frames, fps=fps, canvas_size=(target_w, target_h), simulate_squash=squash
        )
        st.image(gif, caption="序列帧 GIF（检查脚底是否抖动）", width="stretch")

        stability = layout_anim.check_foot_stability(frames)
        spread = stability[0].get("baseline_spread", 0) if stability else 0
        if spread > 2:
            st.error(f"脚底基线不一致，相差 {spread}px —— 切换差分时角色会抖动，需重新锚点对齐。")
        else:
            st.success("脚底基线一致，差分切换不抖动。")
    elif len(selected) == 1:
        st.info("至少勾选 2 张差分图才能合成 GIF。")


# ---------------------------------------------------------------------------
# Tab 2 · 场景与卡面统一
# ---------------------------------------------------------------------------
def tab_scene(profile: dict) -> None:
    st.header("Tab 2 · 场景与卡面统一")
    st.caption("LAB 色彩迁移 + 宣纸纹理叠加 + 上下留白渐隐 + 智能裁切")

    presets = profile.get("presets", {})
    bg_presets = [k for k, v in presets.items() if v.get("size", (0, 0))[1] >= 1000] or list(presets)

    c1, c2 = st.columns(2)
    with c1:
        preset_name = st.selectbox("目标预设", bg_presets, key="scene_preset")
        target = presets[preset_name].get("size", (1080, 1920))
    with c2:
        st.metric("目标尺寸", f"{target[0]}×{target[1]}")

    files = st.file_uploader(
        "上传水墨背景 / 卡面插画",
        type=["png", "jpg", "jpeg", "webp"],
        accept_multiple_files=True,
        key="scene_files",
    )

    ref_file = st.file_uploader(
        "上传参考图（可选，用于 LAB 色彩迁移）",
        type=["png", "jpg", "jpeg", "webp"],
        key="scene_ref",
    )

    texture_files = (
        sorted(p for p in SHARED_ASSETS.glob("*.png") if not p.name.startswith("_"))
        if SHARED_ASSETS.exists() else []
    )
    s1, s2, s3 = st.columns(3)
    with s1:
        transfer = st.slider("色彩迁移强度", 0.0, 1.0, 1.0, 0.05)
    with s2:
        paper_opacity = st.slider("宣纸纹理强度", 0.0, 0.5, 0.18, 0.02)
    with s3:
        do_fade = st.checkbox("上下淡墨留白", value=True)

    texture_path = None
    if texture_files:
        tex_choice = st.selectbox(
            "宣纸纹理（来自 shared_assets/）",
            ["程序化生成（自动）"] + [p.name for p in texture_files],
        )
        if tex_choice != "程序化生成（自动）":
            texture_path = SHARED_ASSETS / tex_choice
            st.caption(f"使用：{texture_path}")

    bg_cfg = profile.get("background", {})
    scene_top = st.slider("顶部留白比例", 0.0, 0.4, float(bg_cfg.get("scene_top", 0.12)), 0.01)
    scene_bottom = st.slider("底部留白比例", 0.0, 0.5, float(bg_cfg.get("scene_bottom", 0.38)), 0.01)

    paper_rgb = tuple(
        int(profile.get("tokens", {}).get("paper_bg", "#F4EFE6").lstrip("#")[i : i + 2], 16)
        for i in (0, 2, 4)
    )

    if not files:
        st.info("上传背景或卡面插画开始。")
        return

    reference = Image.open(io.BytesIO(ref_file.getvalue())).convert("RGB") if ref_file else None

    for f in files:
        st.markdown(f"**{f.name}**")
        img = Image.open(io.BytesIO(f.getvalue())).convert("RGB")

        if reference is not None and transfer > 0:
            try:
                img = style_fx.lab_color_transfer(img, reference, strength=transfer)
            except ImportError as exc:
                show_dep_error(exc)

        fitted = style_fx.fit_cover(img, tuple(target))
        textured = style_fx.apply_paper_texture(fitted, opacity=paper_opacity, texture_path=texture_path)

        if do_fade:
            final = style_fx.apply_vertical_fade(
                textured, top_ratio=scene_top, bottom_ratio=scene_bottom, paper_rgb=paper_rgb
            )
        else:
            final = textured

        render_comparison(img.convert("RGB"), final, caption="拖动查看场景统一前后差异")
        st.download_button(
            "下载处理后",
            data=_png_bytes(final),
            file_name=Path(f.name).stem + ".png",
            mime="image/png",
            key=f"dl_scene_{f.name}",
        )


# ---------------------------------------------------------------------------
# Tab 3 · 真机实景沙盒
# ---------------------------------------------------------------------------
def tab_sandbox(profile: dict) -> None:
    st.header("Tab 3 · 真机实景沙盒")
    st.caption("按真实比例检查 UI 遮挡与站位 + 九宫格切图拉伸测试")

    screen = profile.get("screen", {})
    design = screen.get("design", {"width": 1080, "height": 1920})
    runtime = screen.get("runtime", {})

    c1, c2, c3 = st.columns(3)
    with c1:
        st.metric("设计画布", f"{design['width']}×{design['height']}")
    with c2:
        st.metric("运行时画布", f"{runtime.get('width', '?')}×{runtime.get('height', '?')}")
    with c3:
        st.metric("布局", screen.get("layout", "-"))

    d_ratio = design["width"] / design["height"]
    r_w, r_h = runtime.get("width", 0), runtime.get("height", 0)
    if r_w and r_h:
        r_ratio = r_w / r_h
        gap_px = int(r_h - design["height"] * (r_w / design["width"]))
        if abs(d_ratio - r_ratio) > 0.02:
            st.error(
                f"⚠️ 画布比例不一致：设计 {design['width']}×{design['height']}（{d_ratio:.3f}）"
                f" vs 运行时 {r_w}×{r_h}（{r_ratio:.3f}）。"
                f"按宽度等比缩放后设计图高 {int(design['height'] * r_w / design['width'])}px，"
                f"比屏幕短 {gap_px}px，底部会露空。"
            )
        else:
            st.success(f"画布比例一致（{d_ratio:.3f}），背景可无缝覆盖。")

    zones = profile.get("zones", {})
    if zones:
        st.subheader("布局分区（来自 profile.zones）")
        zc = st.columns(4)
        labels = [("顶栏", "top_ui"), ("舞台", "stage"), ("交互带", "interact"), ("手牌区", "hand")]
        for col, (label, key) in zip(zc, labels):
            with col:
                val = zones.get(key)
                st.metric(label, f"{val * 100:.0f}%" if isinstance(val, (int, float)) else "-")

    st.divider()
    st.subheader("素材装配（分别选择，v2.1 §六 要求）")

    c1, c2 = st.columns(2)
    with c1:
        bg_file = st.file_uploader("背景（1 张）", type=["png", "jpg", "jpeg", "webp"], key="sb_bg")
    with c2:
        hero_file = st.file_uploader("左下主角（1 张）", type=["png", "jpg", "jpeg", "webp"], key="sb_hero")
    c3, c4 = st.columns(2)
    with c3:
        enemy_file = st.file_uploader("右上敌人（1 张）", type=["png", "jpg", "jpeg", "webp"], key="sb_enemy")
    with c4:
        card_files = st.file_uploader(
            "底部卡牌（最多 5 张）", type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True, key="sb_cards",
        )

    if not any([bg_file, hero_file, enemy_file, card_files]):
        st.info("上传任意素材后可在沙盒中检查真实比例与遮挡关系。")
    else:
        bg_img = Image.open(io.BytesIO(bg_file.getvalue())).convert("RGBA") if bg_file else None
        hero_img = Image.open(io.BytesIO(hero_file.getvalue())).convert("RGBA") if hero_file else None
        enemy_img = Image.open(io.BytesIO(enemy_file.getvalue())).convert("RGBA") if enemy_file else None
        cards = [Image.open(io.BytesIO(f.getvalue())).convert("RGBA") for f in (card_files or [])[:5]]

        presets = profile.get("presets", {})
        char_key = next((k for k, v in presets.items() if "T1_char" in k or "char" in k), None)

        canvas = _render_sandbox(profile, bg_img, hero_img, enemy_img, cards, char_key=char_key)
        st.image(canvas, width=400, caption="真机沙盒 9:16 斜对角布局")
        st.download_button(
            "下载沙盒截图", data=_png_bytes(canvas),
            file_name="sandbox_preview.png", mime="image/png",
        )

    # ---- 九宫格 9-slice 拉伸测试器（v2.1 §六 明确要求）----
    st.divider()
    st.subheader("九宫格（9-slice）拉伸测试器")
    st.caption("上传按钮 / 弹窗 / 卡框切图，设置四边保留像素，检查拉伸后是否变形")

    slice_file = st.file_uploader(
        "上传九宫格切图", type=["png", "jpg", "jpeg", "webp"], key="slice_file"
    )
    if slice_file:
        slice_img = Image.open(io.BytesIO(slice_file.getvalue())).convert("RGBA")
        st.caption(f"源图尺寸：{slice_img.width}×{slice_img.height}")

        b1, b2, b3, b4 = st.columns(4)
        with b1:
            sl = st.number_input("左保留 px", 0, slice_img.width // 2, min(16, slice_img.width // 2), key="sl")
        with b2:
            st_top = st.number_input("上保留 px", 0, slice_img.height // 2, min(16, slice_img.height // 2), key="st")
        with b3:
            sr = st.number_input("右保留 px", 0, slice_img.width // 2, min(16, slice_img.width // 2), key="sr")
        with b4:
            sb = st.number_input("下保留 px", 0, slice_img.height // 2, min(16, slice_img.height // 2), key="sb")

        try:
            board = style_fx.nine_slice_test_grid(slice_img, (sl, st_top, sr, sb))
            st.image(board, caption="九宫格拉伸测试板（多尺寸对照）", width="stretch")
            preview = style_fx.nine_slice_preview(slice_img, (400, 200), (sl, st_top, sr, sb))
            st.download_button(
                "下载 400×200 拉伸结果", data=_png_bytes(preview),
                file_name="nine_slice_400x200.png", mime="image/png",
            )
        except ValueError as exc:
            st.error(str(exc))


def _render_sandbox(
    profile: dict,
    bg: Image.Image | None,
    hero: Image.Image | None,
    enemy: Image.Image | None,
    cards: list[Image.Image],
    char_key: str | None = None,
):
    """绘制沙盒：真实比例的背景 + 斜对角站位 + 底部手牌。"""
    from PIL import ImageDraw

    design = profile.get("screen", {}).get("design", {"width": 1080, "height": 1920})
    W, H = design["width"], design["height"]
    canvas = Image.new("RGBA", (W, H), (244, 239, 230, 255))

    if bg is not None:
        fitted = style_fx.fit_cover(bg.convert("RGB"), (W, H)).convert("RGBA")
        canvas = Image.alpha_composite(canvas, fitted)

    draw = ImageDraw.Draw(canvas)
    zones = profile.get("zones", {})
    tokens = profile.get("tokens", {})

    def tok(name: str, default: str) -> str:
        v = tokens.get(name, default)
        return v if isinstance(v, str) else default

    top_h = int(H * zones.get("top_ui", 0.10))
    draw.rectangle([0, 0, W, top_h], fill=(*_rgb(tok("ink_dark", "#1C1A17")), 200))
    draw.text((16, top_h // 2 - 6), "顶栏 · 章节 / 盘缠 / 识破生隙 / 装备 / 设置", fill=(244, 239, 230))

    hand_h = int(H * zones.get("hand", 0.36))
    hand_y = H - hand_h
    draw.rectangle([0, hand_y, W, H], fill=(*_rgb(tok("paper_bg", "#F4EFE6")), 235))
    draw.line([(0, hand_y), (W, hand_y)], fill=(*_rgb(tok("ink_dark", "#1C1A17")), 255), width=3)

    inter_h = int(H * zones.get("interact", 0.08))
    inter_y = hand_y - inter_h
    draw.rectangle([0, inter_y, W, hand_y], fill=(*_rgb(tok("paper_bg", "#F4EFE6")), 210))
    draw.text(
        (16, inter_y + inter_h // 2 - 6),
        "交互带 · 能量 | 抽/弃牌 | 结束回合",
        fill=(*_rgb(tok("ink_dark", "#1C1A17")), 255),
    )

    presets = profile.get("presets", {})
    char_preset = presets.get(char_key or "", {})
    csize = tuple(char_preset.get("size", (512, 512)))
    cpad = char_preset.get("bottom_pad", 32)

    if hero is not None:
        h = hero.copy()
        scale = min(csize[0] / h.width, csize[1] / h.height)
        h = h.resize((max(1, int(h.width * scale)), max(1, int(h.height * scale))), Image.LANCZOS)
        canvas.alpha_composite(h, (int(W * 0.04), inter_y - h.height - cpad))

    if enemy is not None:
        e = enemy.copy()
        scale = min(csize[0] / e.width, csize[1] / e.height)
        e = e.resize((max(1, int(e.width * scale)), max(1, int(e.height * scale))), Image.LANCZOS)
        canvas.alpha_composite(e, (int(W * 0.58), int(H * 0.14)))

    draw.rectangle([40, int(H * 0.13), 40 + 260, int(H * 0.13) + 34], fill=(*_rgb(tok("atk_red", "#C83E2B")), 230))
    draw.text((50, int(H * 0.13) + 9), "敌人血 / 盾 / 意图", fill=(255, 255, 255))

    if cards:
        cw, ch = 360, 520
        total = len(cards)
        pitch = min(cw + 18, int((W - 80) / max(1, total)))
        start = (W - (pitch * (total - 1) + cw)) // 2
        for i, card in enumerate(cards):
            x = start + i * pitch
            c = card.copy()
            sc = min(cw / c.width, ch / c.height)
            c = c.resize((max(1, int(c.width * sc)), max(1, int(c.height * sc))), Image.LANCZOS)
            canvas.alpha_composite(c, (x, hand_y + (ch - c.height) // 2 + 40))
            draw.rectangle(
                [x, hand_y + 40, x + c.width, hand_y + 40 + c.height],
                outline=(*_rgb(tok("ink_dark", "#1C1A17")), 255), width=3,
            )

    return canvas


# ---------------------------------------------------------------------------
# Tab 4 · 工程导出与打图集
# ---------------------------------------------------------------------------
def tab_export(profile: dict) -> None:
    st.header("Tab 4 · 工程导出与打图集")
    st.caption("命名校验 → 无损压缩 → 规范目录 Zip / Sprite Sheet 图集")

    presets = profile.get("presets", {})
    preset_names = list(presets.keys())
    preset_name = st.selectbox("按预设导出", preset_names, key="export_preset")
    preset = presets[preset_name]

    files = st.file_uploader(
        "上传要打包的成品资产", type=["png", "jpg", "jpeg", "webp"],
        accept_multiple_files=True, key="export_files",
    )

    if not files:
        st.info("上传成品资产后即可校验命名并打包。")
        return

    st.subheader("命名校验")
    prefixes = preset.get("prefixes", [])
    names = [f.name for f in files]
    results = packer.validate_names(names, prefixes)

    bad = [r for r in results if not r["ok"]]
    if bad:
        st.error(f"{len(bad)} 个文件不符合命名前缀规范（需以 {' / '.join(prefixes)} 开头）：")
        for r in bad:
            st.text(f"· {r['name']}")
    else:
        st.success(f"全部 {len(results)} 个文件命名校验通过。")

    st.subheader("压缩设置")
    c1, c2 = st.columns(2)
    with c1:
        level = st.slider("pyoxipng 压缩级别", 0, 6, 4)
    with c2:
        make_webp = st.checkbox("同步导出 WebP", value=False)

    if st.button("执行导出", type="primary"):
        dist = WORKSPACE / "dist"
        dist.mkdir(parents=True, exist_ok=True)
        entries = []

        for f in files:
            src = WORKSPACE / "raw" / f.name
            src.parent.mkdir(parents=True, exist_ok=True)
            src.write_bytes(f.getvalue())

            packer.optimize_png(src, level=level, webp=make_webp)
            size = src.stat().st_size
            entries.append({
                "source": str(src),
                "path": f"{preset.get('export_dir', 'misc')}/{f.name}",
                "size": size,
                "preset": preset_name,
                "size_px": f"{preset.get('size', ['-'])[0]}×{preset.get('size', ['-'])[1]}",
            })

        manifest = packer.write_manifest(
            entries, dist / "交付清单.txt",
            profile.get("project_name", "未命名"), st.session_state.profile_name,
        )
        zip_path = packer.pack_zip(
            entries, dist / f"{profile.get('project_name', 'art')}_Batch_{preset_name}.zip",
            profile.get("project_name", "未命名"), st.session_state.profile_name,
        )

        st.success(f"已生成交付包：{zip_path.name}")
        st.download_button("下载 Zip", data=zip_path.read_bytes(), file_name=zip_path.name, mime="application/zip")
        st.download_button(
            "下载交付清单", data=manifest.read_bytes(),
            file_name="交付清单.txt", mime="text/plain",
        )

    st.divider()
    st.subheader("Sprite Sheet 图集")
    st.caption("把同一批小图合成大图集 + JSON/Lua 坐标表")
    max_size = st.slider("图集最大边长", 1024, 4096, 2048, 256)

    if st.button("合成图集"):
        imgs = [(f.name, Image.open(io.BytesIO(f.getvalue())).convert("RGBA")) for f in files]
        try:
            sheet, coords, lua = packer.build_spritesheet(imgs, max_size=max_size)
        except ImportError as exc:
            show_dep_error(exc)
            return

        if sheet is None:
            st.error(coords.get("error", "图集合成失败"))
            return

        st.image(sheet, width="stretch")
        st.download_button("下载图集 PNG", data=_png_bytes(sheet), file_name="spritesheet.png", mime="image/png")
        st.code(json.dumps(coords, ensure_ascii=False, indent=2), language="json")
        if lua:
            st.code(lua, language="lua")
            st.download_button("下载 Lua 坐标表", data=lua.encode("utf-8"), file_name="SpriteSheet.lua", mime="text/plain")


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def main() -> None:
    init_state()
    profile = render_topbar()
    if profile is None:
        return

    tab1, tab2, tab3, tab4 = st.tabs(
        ["🎭 角色与精灵", "🖼 场景与卡面", "📱 真机沙盒", "📦 工程导出"]
    )
    with tab1:
        tab_sprites(profile)
    with tab2:
        tab_scene(profile)
    with tab3:
        tab_sandbox(profile)
    with tab4:
        tab_export(profile)

    with st.sidebar:
        st.caption(f"工作区：{ROOT}")
        st.caption(f"共享素材：{SHARED_ASSETS}")
        st.caption("重依赖（rembg / realesrgan）为可选，缺失时基础功能照常运行")


if __name__ == "__main__":
    main()
