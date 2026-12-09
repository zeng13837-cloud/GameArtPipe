# GameArtPipe · 本地 2D 游戏美术后处理工作台

跨项目复用的轻量美术流水线。把 AI 出图（Gemini / Seed / MiniMax / WorkBuddy ImageGen）产出的原始图，
统一处理成可直接交付程序的规范资产。

---

## 快速启动

```bash
# 1. 建虚拟环境
python -m venv .venv

# 2. 装依赖（Windows 示例）
.venv/Scripts/python.exe -m pip install -r requirements.txt

# 3. 启动
.venv/Scripts/python.exe -m streamlit run app.py
```

浏览器打开 http://localhost:8501

首次使用请先选好顶部的**配置档案**（profile），全部预设、色板、留白比例随之切换。

---

## 配置档案（profiles/）

配置驱动是本平台的核心约束：**代码里不写死任何游戏特有数值**，换游戏只需新增一份 JSON。

仓库内提供的是**虚构示例**，用于演示配置写法：

| 文件 | 用途 | 设计画布 | 运行时画布 |
|---|---|---|---|
| `template.json` | 空白模板，复制后改名即用 | — | — |
| `demo_wuxia.json` | 示例：水墨风卡牌战斗 | 1080×1920 | 390×844 |
| `demo_pixel.json` | 示例：像素风地牢 | 390×844 | 390×844 |

> 真实项目的 profile 含具体规格数据，已通过 `.gitignore` 排除在仓库之外。
> 本地照常使用，克隆仓库后按 `template.json` 新建自己的配置即可。

每个 profile 包含：

- `screen` — `design`（出图基准）与 `runtime`（程序渲染画布）**分开声明**
- `zones` — 竖屏布局分区（顶栏/舞台/交互带/手牌），背景生成与真机沙盒共用同一份
- `background` — 背景实景区的上下留白比例
- `tokens` — 色板令牌
- `presets` — 导出预设（尺寸/锚点/脚底留白/导出目录/命名前缀）
- `style_lock` — 描边色与粗细、剪影缩放比、GIF 帧率

### ⚠️ 画布基准一致性

`app.py` 的 **Tab 3 真机沙盒** 会自动比对 `screen.design` 与 `screen.runtime` 的宽高比。
两者不一致时（比例差 > 0.02）直接报红，并算出底部缺口像素数。

举例：`demo_wuxia.json` 的设计画布是 1080×1920（9:16），运行时是 390×844（9:19.5）。
设计图按宽度等比缩放后只有 693 高，比屏幕短 151px，底部会露空——需要按运行时比例重出，
或改为固定 9:16 + 运行时上下延展。`demo_pixel.json` 两者一致，无此问题。

> 这是配置驱动带来的关键能力：**画布基准从"文档里的假设"变成"代码里可校验的事实"**。

---

## 四个标签页

### Tab 1 · 角色与精灵工坊

批量拖入白底原图 → 处理 → 剪影验收 → GIF 动效预览。

处理开关：

| 开关 | 说明 |
|---|---|
| AI 智能抠图 | rembg + BiRefNet / ISNet-Anime + OpenCV 去白边色溢净化 |
| VFX 灰度转透明 | Luminance-to-Alpha，保留毛笔飞白，**与 AI 抠图互斥** |
| 动漫超分 | realesrgan-ncnn-vulkan 2x/4x |
| 统一浓墨描边 | 按 profile 的 `ink_outline_color` / `ink_outline_px` 补外轮廓 |
| 裁透明边 + 锚点对齐 | 按预设尺寸与脚底 `bottom_pad` 对齐 |

内置验收：

- **左右拉帘对比** —— `streamlit-image-comparison`，拖动查看抠图前后细节；组件缺失时自动降级为并排对比
- **差分图勾选** —— 多选框勾选 `_idle` / `_atk` / `_hit`，按勾选顺序合成 GIF
- **15% 纯黑剪影墙** —— 1 秒认不出是谁就重画轮廓
- **透明底序列帧 GIF** —— 带"模拟挤压拉伸呼吸"开关，检查切动作时脚底是否抖动
- **脚底基线检测** —— 各帧最低点差异 > 2px 直接报红

### Tab 2 · 场景与卡面统一

- LAB 色彩空间迁移（上传参考图，滑杆调强度）
- 宣纸纹理叠加（缺纹理资源时自动降级为程序生成纤维噪点）
- 上下淡墨留白渐隐遮罩
- cover 居中智能裁切到目标比例

### Tab 3 · 真机实景沙盒

按真实比例检查 UI 遮挡与站位，不靠脑补。

- 画布比例自动校验（见上）
- 布局分区来自 profile，背景生成与沙盒共用同一份比例，不会各写一套
- **分别上传**背景 / 主角 / 敌人 / 卡牌（最多 5 张），不是按文件名顺序猜
- 绘制：背景 + 斜对角站位（主角左下 / 敌人右上）+ 顶栏 + 交互带 + 手牌区 + 敌人血条
- **九宫格（9-slice）拉伸测试器** —— 设置四边保留像素，生成 6 种尺寸对照板，检查按钮/弹窗/卡框切图是否变形
- 可下载沙盒截图

### Tab 4 · 工程导出与打图集

- 按 `presets[*].prefixes` 校验文件名，不合规的**逐条列出**（红色）
- pyoxipng 无损压缩，可选同步导出 WebP
- 两种导出模式：
  - **规范目录 Zip** + 自动编写 `交付清单.txt`（含验收要点清单）
  - **Sprite Sheet 大图集** + JSON / Lua 坐标表

---

## 目录结构

```text
GameArtPipe/
├── app.py                      # Streamlit 主入口（4 标签页）
├── requirements.txt            # 依赖清单（基础必装 / 高阶可选分开）
├── smoke_test.py               # 37 项冒烟测试，改完引擎必跑
├── core/                       # 通用处理引擎（换游戏无需改代码）
│   ├── matting.py              # 抠图 / VFX 灰度转透明 / 去白边
│   ├── upscale.py              # 动漫超分 / 最近邻缩放
│   ├── style_fx.py             # LAB 迁移 / 浓墨描边 / 宣纸纹理 / 留白遮罩 / 九宫格
│   ├── layout_anim.py          # 锚点对齐 / 剪影墙 / GIF / 接触表
│   └── packer.py               # 命名校验 / 压缩 / 图集 / 交付打包
├── profiles/                   # 跨项目复用层：一份游戏一份 JSON
│   ├── template.json           #   空白模板
│   ├── demo_wuxia.json         #   示例：水墨风
│   └── demo_pixel.json         #   示例：像素风
├── shared_assets/              # 跨项目公共素材
│   ├── xuanzhi_paper.png       #   宣纸纹理（程序化生成，可商用）
│   └── _xuanzhi_paper_mask.png #   灰度遮罩（下划线开头，UI 不列入选项）
└── workspace/                  # 日常干活区（.gitignore 忽略）
    ├── raw/                    # AI 原图输入
    ├── preview/                # 剪影墙、GIF 预览
    └── dist/                   # 最终标准交付压缩包
```

> 真实项目的 profile 落在 `profiles/` 下但被 `.gitignore` 排除，仓库里只保留模板与示例。

---

## 依赖

**基础必装**（缺了页面无法启动）：

```
streamlit  pillow  numpy  opencv-python-headless  scipy  scikit-image  pyoxipng  rectpack
```

**高阶可选**（缺失时页面照常启动，仅对应功能给出安装提示）：

| 依赖 | 用途 | 安装 |
|---|---|---|
| `rembg` + `onnxruntime` | AI 智能抠图 | `pip install rembg onnxruntime` |
| `realesrgan-ncnn-vulkan` | 动漫超分 | 独立 exe，见 `core/upscale.py` |

---

## 版权红线

- AI 抠图**仅允许** `birefnet-general` / `isnet-anime`（MIT / Apache）
- **严禁** `RMBG-2.0`（非商用）——`core/matting.py` 已在代码层硬拦截，非白名单模型一律拒绝
- 字体走 SIL OFL（霞鹜文楷 / 思源宋体 / 江西拙楷），可商用

---

## 开发

```bash
.venv/Scripts/python.exe smoke_test.py     # 37 项冒烟测试
```

改完 `core/` 下任何模块都必须跑一遍。测试覆盖 profile 载入、抠图白名单拦截、
描边、LAB 迁移、锚点对齐、剪影墙、GIF 合成、基线检测、命名校验、压缩、图集、交付清单。
