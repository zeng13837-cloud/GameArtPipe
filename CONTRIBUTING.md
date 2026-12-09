# 贡献指南

感谢参与。这个项目的目标很单纯：**让一个人也能跑出工业级的 2D 游戏美术管线**。

---

## 提交前必跑

```bash
.venv/Scripts/python.exe smoke_test.py
```

37 项冒烟测试必须全绿。改 `core/` 下任何模块都要跑。

---

## 代码约定

### 1. 严禁把游戏特有数值写死在代码里

这是本项目最重要的架构约束。所有尺寸、命名前缀、色板、锚点留白都必须来自 `profiles/*.json`。

```python
# ❌ 错误
canvas = Image.new("RGBA", (512, 512))

# ✅ 正确
preset = preset_of(profile, "T1_char")
canvas = Image.new("RGBA", tuple(preset["size"]))
```

新增一个游戏 = 新增一份 profile JSON，**不改一行 core 代码**。

### 2. 重依赖必须延迟导入 + 优雅降级

`rembg`、`realesrgan` 这类重依赖只能在函数内部 import，缺失时抛 `DependencyMissing`
（携带安装命令），不能抛裸 `ImportError`，更不能让整个页面启动失败。

```python
def ai_matte(image, model_name="birefnet-general"):
    try:
        from rembg import remove, new_session
    except ImportError as exc:
        raise DependencyMissing("安装命令：pip install rembg onnxruntime") from exc
```

### 3. 版权红线不可绕过

AI 抠图模型走白名单机制，非白名单一律拒绝。**不要为了让功能跑通而放宽白名单。**

---

## 目录职责

| 目录 | 放什么 | 谁能改 |
|---|---|---|
| `core/` | 通用处理引擎 | 所有人 |
| `profiles/` | 配置档案 | 所有人（但真实项目配置不入库） |
| `app.py` | Streamlit 界面 | 所有人 |
| `shared_assets/` | 跨项目公共素材 | 所有人 |
| `workspace/` | 日常干活区 | 不入库 |

---

## 提交信息

用中文或英文均可，格式参考：

```
feat: 新增九宫格拉伸测试器
fix: 修正 rectpack 图集坐标翻转
docs: 补充 LAB 色彩迁移说明
```

---

## 报告问题

请附上：操作系统、Python 版本、报错堆栈、以及 `smoke_test.py` 的输出。
