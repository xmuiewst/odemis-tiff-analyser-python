# odemis-tiff-analyser-python

读取、浏览、分析并回写 **ODEMIS / Delmic SPARC** 阴极发光（CL）光谱 TIFF 的桌面工具。

> **普通用户请用安装版**：[odemis-tiff-analyser-install](https://github.com/xmuiewst/odemis-tiff-analyser-install) —— 双击即可安装，无需配置 Python。
>
> **本仓库**面向需要阅读源码、二次开发或嵌入自有流程的开发者。

A desktop tool for reading, exploring, analysing and writing back ODEMIS / Delmic SPARC cathodoluminescence spectral TIFF files.

> **End users: use the installer** — [odemis-tiff-analyser-install](https://github.com/xmuiewst/odemis-tiff-analyser-install), double-click and go, no Python setup.
>
> **This repository** is for reading the source, extending it, or embedding it in a pipeline.

[中文文档](#中文文档) · [English](#english)

**版本 1.0** · PyQt6 深色界面 · MIT

![界面预览](gui-preview.png)

*主图显示 Peak Wavelength（可见光真彩），ROI 图显示 FWHM，右上光谱处于拟合模式*

---

<a id="中文文档"></a>
## 中文文档

### 1. 这是什么

ODEMIS 把一次 CL 采集写成多页 OME-TIFF：一张合成预览图、一张 SEM 巡视图、一张并发图，然后每个波长 bin 一页。**波长轴不在普通 TIFF 标签里**，而在第 0 页 `ImageDescription` 的 OME-XML 中，以每个 `Channel` 一个 `EmissionWavelength` 的形式存放。

本工具做的事情：

1. 解析该结构并还原波长轴（含非均匀 bin 间距）
2. 逐像素映射分析（7 种映射 + 3 种半高宽算法）
3. 光谱多峰拟合、平滑、去噪
4. 温度 / 电压依赖拟合
5. 导出图片、数据、报告，以及能被 ODEMIS 重新打开的 OME-TIFF

### 2. 环境配置

项目自带 `environment.yml`：

```bash
conda env create -f environment.yml
conda activate odemis-py
python app.py
```

不想用 conda 也可以：

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

**六个依赖**：

| 包 | 用途 |
| --- | --- |
| numpy | 数组运算、线性代数 |
| scipy | Savitzky-Golay 滤波、曲线拟合 |
| matplotlib | 光谱图与出版级图 |
| tifffile | 多页 TIFF 读写 |
| imagecodecs | **必需**：ODEMIS 的 TIFF 用 LZW 压缩，缺它无法解码 |
| PyQt6 | 界面 |

Python 3.11 及以上。

> **两个坑**：漏装 `imagecodecs` 会报 `requires the 'imagecodecs' package`；conda 的 MKL 版 numpy 在部分机器上 `np.linalg` 会崩溃，所以本项目用 conda 建空环境 + pip 装包（pip 的 wheel 自带 BLAS）。

Windows 也可直接双击 `run.bat`。

### 3. 界面布局

沿用参考采集程序的深色主题（`#0f141b` 背景、`#2e7dff` 主色、圆角控件、Segoe UI / 微软雅黑）。

```
┌──────────────────────┬──────────────────────┬──────────────────┐
│ ① 主图               │ ② 像素光谱            │ ⑤ 右侧控制面板    │
│   ↑点这里选像素        │   ↑点这里切换拟合模式   │                  │
│ [7个映射按钮][FWHM ▼] │                      │  Display Mode ▼  │
│ [Color ▼][Import][Exp]│ [Export ▼]           │  Smoothing ▼     │
├──────────────────────┼──────────────────────┼──────────────────┤
│ ③ ROI 图             │ ④ ROI 光谱            │  Denoise ▼       │
│ [7个映射按钮][FWHM ▼] │                      │  Min/Max WL ════ │
│ [Color ▼][Exp ▼]     │ [Export ▼]           │  [Select ROI]    │
└──────────────────────┴──────────────────────┴──────────────────┘
⑥ 状态栏：当前操作、警告、处理统计
```

### 4. 七种映射按钮

主图和 ROI 图下方各有一套，四组状态（两个映射、两个色图）完全独立。

| 按钮 | 算什么 | 单位 | 典型用途 |
| --- | --- | --- | --- |
| `Intensity` | 滑块波段内的光谱积分 | counts | 常规 CL 强度分布 |
| `Peak WL` | 每个像素峰值所在波长 | nm | 看发光峰位空间漂移 |
| `Peak Int` | 每个像素最大计数（全谱） | counts | 发光强弱，不受波段影响 |
| `Centroid` | 加权平均波长 `Σ(λ·I)/ΣI` | nm | 峰宽或有肩时比 Peak WL 稳 |
| `Ratio` | 两段波段强度之比 | 无量纲 | 成分 / 应变的空间梯度 |
| `Integ` | **全波段**积分 | counts | 与 Intensity 的区别只在积分范围 |
| `R2` | 单峰高斯拟合优度 0–1 | — | **判断其它映射是否可信** |

**容易混的两对**：

- `Intensity` vs `Integ`：前者只算滑块区间，后者永远算全部波长
- `Peak WL` vs `Centroid`：前者只认最高点（噪声会跳变），后者用整条谱的重心。双峰谱（380 与 505 nm、强度 1:2）时 Peak WL 给 505 nm，Centroid 给约 463 nm

`Ratio` 默认把滑块区间**对半分**：设 400–600 则算 `sum(400–500) / sum(500–600)`，值 >1 表示短波侧强。

### 5. FWHM 三种算法

| 算法 | 怎么算 | 速度 | 何时用 |
| --- | --- | --- | --- |
| Half-max | 找半高两侧交叉位置 | 0.2 ms/像素 | **首选**，不假设线型 |
| Gaussian | 逐像素高斯拟合 | 2.2 ms/像素 | 需要严格宽度 |
| Lorentzian | 逐像素洛伦兹拟合 | 2.2 ms/像素 | 洛伦兹线型 |

三种都**自动剔除物理上不成立的拟合**：宽度超过光谱窗口一半、或 R² < 0.4 的像素判为无效（图上显示 0）。

实测（6kV 数据，窗口 431 nm，上限 215.8 nm）：

| 映射 | 最大 FWHM |
| --- | --- |
| Half-max | 63.1 nm |
| Gaussian | 60.9 nm |
| Lorentzian | 107.5 nm |

全部远低于上限，过滤生效。

### 6. 颜色轴

| 选项 | 用途 |
| --- | --- |
| `Visible (380-780)` | **仅配 `Peak WL` 有意义**，物理真彩 |
| Parula / Turbo / Jet / HSV / Gray / Hot / Bone | 任意映射通用 |

可见光模式超范围像素不会被静默压平：低于 380 nm 走 **UV 端色带**（黑→品红），高于 780 nm 走 **IR 端色带**（暗红→棕），端带内颜色仍随波长渐变。

实测映射：

```
300 nm -> RGB (0, 0, 0)        黑（UV 端带起点）
380 nm -> RGB (255, 0, 255)    品红
450 nm -> RGB (0, 51, 255)     蓝
520 nm -> RGB (36, 255, 0)     绿
600 nm -> RGB (255, 176, 0)    橙
700 nm -> RGB (255, 0, 0)      红
900 nm -> RGB (204, 25, 38)    棕（IR 端带）
```

### 7. 光谱拟合（点击切换模式）

**在光谱图上点一次 = 开启，再点一次 = 关闭。** 开启后**自动跟随像素**：换像素、换 ROI 都会重新拟合。

| 操作 | 结果 |
| --- | --- |
| 点光谱图（第 1 次） | 开启，拟合当前谱 |
| 点主图换像素 | 自动拟合新像素的谱 |
| 点光谱图（第 2 次） | 关闭，恢复原始谱线与标题 |

拟合时显示：原谱实线、拟合曲线虚线、各分量点线、每峰标注中心波长与 FWHM、中心位置垂直虚线、标题显示分量数与 R²。相邻峰自动错开高度避免标签重叠。

峰数由 **BIC 准则**自动选择，并剔除**间距小于光谱窗口 2.5% 的冗余峰**（避免把单峰拆成两个）。

实测（6kV 数据）：

| 像素 | 结果 |
| --- | --- |
| (30, 25) | 2 峰，R²=0.9887，380.8 nm (FWHM 18.2) + 498.6 nm (FWHM 55.8) |
| (1, 1) | 2 峰，R²=0.9963，516.9 nm (FWHM 31.7) + 544.7 nm (FWHM 37.7) |
| (40, 40) | 2 峰，R²=0.9881，381.2 nm (FWHM 18.3) + 504.7 nm (FWHM 49.7) |

### 8. 平滑与降噪

**平滑（Smoothing）** 作用于两处：**光谱曲线的显示**，以及 **FWHM 与 R2 的逐像素拟合**。它**不改变** `Intensity`、`Peak WL`、`Centroid` 等统计量，所以在这些映射图上看不出变化是正常的——切到 `FWHM` 才能看到差异。

实测（相邻点差异之和，越小越平滑）：

```
None   : 5184
9 pt   : 2277
```

**降噪（Denoise）** 作用于整个**工作副本**，之后的光谱、映射、拟合都用降噪后的数据；原始数据保留，可随时切回 Off。完成时状态栏给出量化反馈：

```
PCA 4 comp (99.82% var): mean 9.70 counts, max 1618, 92.8% samples altered
```

**处理后可对比**：开启平滑或降噪时，光谱图额外叠加灰色点线显示未处理曲线（图例 `Raw (before processing)`），处理后曲线标为 `Processed`，标题后缀标出 `| smoothed N pt` 与 `| denoised`。

### 8.1 交互反馈

| 操作 | 界面反馈 |
| --- | --- |
| 主图点像素 | 红色方框标出该像素，右上显示其光谱 |
| ROI 图点像素 | ROI 图上同样出现红色方框（局部坐标），光谱切换到该像素 |
| 框 ROI 第一点 | 青色圆圈标出，状态栏提示点对角 |
| 框 ROI 第二点 | 黄色虚线框，ROI 图与 ROI 光谱同步更新 |
| 线扫第一点 | 青色圆圈标出；主图与 ROI 图同步显示（ROI 图上取点自动换算成全图坐标）|
| 线扫第二点 | 两张图同时画出扫描路径（青色线段 + 两个端点），随后弹出结果窗口：强度曲线、峰值/质心漂移、光谱瀑布图 |
| ROI 平均 | 弹出结果窗口：均值曲线 + min-max 带 + 多峰拟合标注 |

主图的坐标是全图坐标，ROI 图的坐标是 ROI 局部坐标，两者自动换算。两个图的选择互不影响：在主图点像素只改主图光谱，在 ROI 图点像素只改 ROI 光谱。
**ROI 光谱的两种模式**：框好 ROI 后默认显示平均值（标题 `ROI Average Spectrum`）；在 ROI 图上点任意像素，切换为该像素的光谱（标题 `ROI pixel [r, c]`），再框选一次即恢复平均。


### 8.2 色标条

每张映射图右侧带竖色标，上下标注当前映射的最小值和最大值（1.2k / 12.3M 这类紧凑写法），随色图和映射实时更新。

真彩模式（`Peak WL` + `Visible`）不显示色标，因为波长到颜色的对应是固定的，标尺没有意义。

下拉框始终反映实际使用的色图：`Visible` 只对 `Peak WL` 成立，用在其它的映射上会自动回退为 `Gray` 并把下拉一并切过去，不会出现「选了没反应」。



### 8.3 长任务进度

逐像素拟合很慢：75×75 的高斯 FWHM 约 13 秒，洛伦兹相当，half-max 只要 0.3 秒。

选 `Gaussian` 或 `Lorentzian` 时弹出进度对话框：

- 每行更新一次，显示 `已处理/总行数`
- 实时给出「已用 / 预计剩余」秒数，跑几行后估算就稳定了
- 提供`Cancel`按钮，取消后保持原图不变
- 覆盖所有逐像素映射：三种 FWHM 以及 `R2`（高斯拟合优度，全图同样约 13 秒）
- `Intensity`、`Peak WL`、`Centroid` 这类整体运算瞬间完成，不会弹窗
### 9. 趋势拟合面板

右侧 `Analysis` 选 `Trend / fit panel` → `Open`。

```
① 主窗口框好一个 ROI
② 在面板里填 Excitation 值（温度 K 或电压 V）
③ 点 [Add current ROI] 记录一个点
④ 换 ROI 或换文件，重复 ③
⑤ 攒够 4 个点后选拟合类型 → [Fit]
```

| 拟合 | 公式 | 横轴 | 纵轴 |
| --- | --- | --- | --- |
| Varshni | `E(T) = E0 - αT²/(T+β)` | 温度 K | 峰值能量 eV |
| Arrhenius | `I(T) = I0 / (1 + C·e^(-Ea/kT))` | 温度 K | **峰值强度** |
| Linear | `y = ax + b` | 任意 | 峰值能量 eV |
| Quadratic | `y = ax² + bx + c` | 任意 | 峰值能量 eV |
| Power law | `y = a·x^b` | 任意 | 峰值能量 eV |

**参数怎么读**：`E0` 是外推到 0 K 的带隙（GaN 约 3.47 eV）；`α` 是温度系数（1e-4 ~ 1e-3 eV/K）；`β` 与德拜温度相关（200–1000 K）；`Ea` 是**激活能**（几十 meV 多为浅缺陷，几百 meV 涉及深能级）；`R²` 低于 0.9 基本说明模型不适用。

**四个必须注意**：

1. Varshni / Arrhenius 是**温度定律**，填电压算出的数没有物理含义——电压实验请用 Linear / Quadratic / Power
2. 温度必须填**开尔文**
3. 至少 4 个点才能拟合 3 参数模型
4. 所有点的峰值提取应来自同一套判据

### 10. 两种 TIFF 导出

| 选项 | 产物 |
| --- | --- |
| `-- Export --` | 占位项，执行后自动回到这里 |
| `Image or data...` | PNG / MAT / CSV 等 |
| `ODEMIS OME-TIFF...` | **完整四图像，ODEMIS 可打开** |
| `Cropped TIFF...` | 仅 ROI 的裁剪立方体，轻量 |

| | ODEMIS OME-TIFF | Cropped TIFF |
| --- | --- | --- |
| 页结构 | 4 图像（预览 + 巡视图 + 并发图 + 光谱） | 只有光谱页 |
| ODEMIS 兼容 | **是** | 否 |
| 保留 SEM 图层 | 是 | 否 |

写出的 OME-TIFF 与源文件同构：4 个 TIFF 序列、`SubFileType`、LZW 压缩、每通道 `EmissionWavelength`、`TiffData` 的 `FirstC` 映射、`Plane`、`Channel` 内的 `Filter` 与 `DetectorSettings`，以及原样的 `ExtraSettings` 采集参数。

导出下拉执行后自动回到占位项，所以**可以连续重复导出同一格式**。

实测（6kV，31×31 ROI）：

```
Cropped : 1024 页, 1.67 MB, 重新导入后数据完全一致
ODEMIS  : 1027 页, 7.59 MB, 4 个 Image, 1024 个 EmissionWavelength
```

### 11. 特殊数据

**角分辨（AR）**：页名为 `Angle-resolved` 的文件自动识别。这类文件**没有波长标定**（`Spectrograph/@wavelength` 为 `0.0`），软件用**通道序号**（1…N）作轴并明确标注，绝不编造 400–800 nm。峰值图改名 **Peak Channel**，用非波长色图。

**无页名文件**：TIFF 若没有 `PageName` 标签，读取器会把所有页当作光谱栈处理（兼容简化导出的文件）。

### 12. 结果可信度自检

1. **看 `R2` 映射**：暗处说明单峰模型不适用，那里 FWHM 不可信
2. **对照 `SEM Survey`**：右侧 Display Mode 切过去，确认 CL 亮区与样品结构对得上

**FWHM 图上的 0 不一定是没信号，也可能是拟合失败。**

### 13. 常见坑

1. 漏装 `imagecodecs` 会报 `requires the 'imagecodecs' package`；装到 2026.11 系列则报 `could not import name 'lzw_decode'`，执行 `pip install "imagecodecs<=2026.3.6"` 回退
2. conda 的 MKL 版 numpy 在部分机器上 `np.linalg` 崩溃——本项目用 conda 建环境 + pip 装包规避
3. ROI 和线扫都在主图上点，不是点光谱图
4. 点映射按钮前必须先框 ROI
5. 改波长滑块只有 `Intensity` / `Ratio` 会重算
6. PCA 去噪改变定量值，比较前切回 Off
7. AR 的通道号不是波长
8. 平滑只在 `FWHM` 上看得出来

### 14. 无界面调用

```python
from core.reader import read_odemis_tiff
from core.mappings import compute_mapping
from core.processing import apply_denoise
from core.writer import write_cropped_tiff

data = read_odemis_tiff('scan.ome.tiff')
data.spectral_cube          # (rows, cols, bands), uint16
data.wavelengths            # 每通道波长轴，与文件存储一致
data.pixel_size_um          # 来自 PhysicalSizeX

values, info = compute_mapping(data, 'fwhm_gauss', (400, 600))
cube, label, explained = apply_denoise(data.spectral_cube, 'pca4')
write_cropped_tiff('roi.tif', data.spectral_cube[10:40, 10:40], data.wavelengths)
```


### 15. 参数速查

界面上所有可调项，以及它们真正影响什么。

| 参数 | 位置 | 取值范围 | 含义 | 默认 |
| --- | --- | --- | --- | --- |
| Min / Max WL | 右侧双滑块 | 数据实际波长范围 | `Intensity` 与 `Ratio` 的积分区间；其它映射不受影响 | 全波段 |
| 映射模式 | 图下方 7 个按钮 | 7 种 | 见第 4 节 | `Intensity` |
| FWHM 算法 | 图下方下拉 | `Half-max` / `Gaussian` / `Lorentzian` | 见第 5 节 | `Half-max` |
| 颜色轴 | 图下方下拉 | 8 种 | 见第 6 节 | `Parula` |
| 显示模式 | 右侧下拉 | CL band / SEM Survey / SEM Concurrent / Composited / 对应 | 主图显示哪一层 | CL band |
| 平滑窗口 | 右侧 Smoothing | Off / 3 / 5 / 9 / 15 / 25 pt | Hann 窗长度，作用于**显示曲线**与 **FWHM、R2 的逐像素拟合** | Off |
| 降噪方式 | 右侧 Denoise | Off / SG 5 / SG 9 / PCA 2–6 | 作用于整个工作副本 | Off |
| 趋势拟合类型 | 趋势面板 | Varshni / Arrhenius / Linear / Quadratic / Power | 见第 9 节 | Varshni |

**以下是代码里的固定阈值**（改需要动源码）：

| 常量 | 值 | 位置 | 含义 |
| --- | --- | --- | --- |
| `MIN_RSQUARE` | 0.4 | `core/fitting.py` | 单峰拟合 R² 低于此值判为无效，图上显示 0 |
| `MAX_WIDTH_FRACTION` | 0.5 | `core/fitting.py` | 拟合宽度超过光谱窗口的此比例即判为无效，防止把噪声拟合成宽包 |
| 多峰上限 | 4 | `core/fitting.py` | BIC 搜索的最大峰数 |
| 峰间距下限 | 窗口 2.5% | `core/fitting.py` | 间距小于此值的两个峰判为冗余，合并 |
| UV / IR 端带 | 380 / 780 nm | `core/colormaps.py` | 可见光色图的边界，内外使用不同色带 |

**三个常被忽略的取值影响**：

1. **平滑窗口越大，窄峰被压得越狠**。光谱只有 1024 点、跨度约 430 nm，25 pt 相当于 10 nm 的窗，足以把 380 nm 那个半高宽 18 nm 的峰削掉一半。看包络趋势用 15–25 pt，量峰位和峰宽请用 3–9 pt。
2. **PCA 分量越少越平滑，但可能吃掉真实弱峰**。4 分量通常保留 99.8% 方差，是安全起点；2 分量适合信噪比极差的数据，但会让双峰结构塌成一个。
3. **波段滑块只对两个映射生效**。`Intensity` 和 `Ratio` 会跟着变，其余五个永远用全波段。所以拖滑块时看到其它图不动是正常的。
### 16. 许可

MIT，见 [LICENSE](LICENSE)。

---
<a id="english"></a>
## English

### What this is

It reads the multi-page OME-TIFF stack, recovers the wavelength axis from the per-channel `EmissionWavelength` entries in the page-0 OME-XML, and turns it into per-pixel maps, fitted spectra and ODEMIS-compatible exports.

### Setup

```bash
conda env create -f environment.yml
conda activate odemis-py
python app.py
```

Or with plain pip:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Python 3.11 or newer. Six packages: numpy, scipy, matplotlib, tifffile, **imagecodecs** (ODEMIS TIFFs use LZW compression, without it decoding fails), and PyQt6.

On Windows you can also double-click `run.bat`.

### Interface

The dark theme mirrors the reference acquisition application: `#0f141b` background, `#2e7dff` accent, rounded controls, Segoe UI / Microsoft YaHei UI.

```
┌──────────────────────┬──────────────────────┬──────────────────┐
│ (1) main map         │ (2) point spectrum   │ (5) controls     │
│   click = pick pixel │  click = toggle fit  │                  │
│ [7 map buttons]      │                      │  Display Mode v  │
│ [FWHM v]             │ [Export v]           │  Smoothing v     │
├──────────────────────┼──────────────────────┼──────────────────┤
│ (3) ROI map          │ (4) ROI spectrum     │  Denoise v       │
│ [7 map buttons]      │                      │  Min/Max WL ===  │
│ [FWHM v]             │ [Export v]           │  [Select ROI]    │
└──────────────────────┴──────────────────────┴──────────────────┘
(6) status bar: current action, warnings, processing statistics
```

### The seven mapping buttons

Both maps carry an identical set, and all four states (two mappings, two colormaps) are independent.

| Button | What it computes | Unit | Typical use |
| --- | --- | --- | --- |
| `Intensity` | Spectral integral inside the slider band | counts | Conventional CL intensity map |
| `Peak WL` | Wavelength of the maximum | nm | Spectral shift across the sample |
| `Peak Int` | Maximum count over the full spectrum | counts | Brightness, independent of the band |
| `Centroid` | Weighted mean wavelength `sum(l*I)/sum(I)` | nm | More stable than Peak WL on broad or skewed peaks |
| `Ratio` | Ratio of two band integrals | dimensionless | Composition or strain gradients |
| `Integ` | Integral over the **whole** spectrum | counts | Unlike Intensity, ignores the slider |
| `R2` | Single-Gaussian goodness of fit, 0-1 | - | **Tells you whether the other maps are trustworthy** |

Two pairs that are easy to confuse:

- `Intensity` vs `Integ`: the first integrates the slider band, the second always integrates every wavelength.
- `Peak WL` vs `Centroid`: the first takes the single highest point and jumps with noise; the second uses the centre of gravity of the whole spectrum. On a two-peak spectrum at 380 and 505 nm with a 1:2 ratio, Peak WL reports 505 nm while Centroid reports about 463 nm.

`Ratio` splits the slider band in half by default: with 400-600 it computes `sum(400-500) / sum(500-600)`.

### The three FWHM algorithms

| Algorithm | Method | Speed | When |
| --- | --- | --- | --- |
| Half-max | Half-maximum crossings | 0.2 ms/px | **Default**, assumes no line shape |
| Gaussian | Per-pixel Gaussian fit | 2.2 ms/px | When a strict width is needed |
| Lorentzian | Per-pixel Lorentzian fit | 2.2 ms/px | For Lorentzian lines |

All three reject physically impossible fits: a width above half the spectral window, or R2 below 0.4, is reported as invalid and drawn as zero.

Measured on the 6 kV dataset (431 nm window, 215.8 nm limit):

| Mapping | Worst FWHM |
| --- | --- |
| Half-max | 63.1 nm |
| Gaussian | 60.9 nm |
| Lorentzian | 107.5 nm |

All well below the limit, so the rejection works.

### Colormaps

| Option | Purpose |
| --- | --- |
| `Visible (380-780)` | **Only meaningful with `Peak WL`.** Physically based colour |
| Parula / Turbo / Jet / HSV / Gray / Hot / Bone | Any mapping |

Out-of-range pixels are not silently flattened: below 380 nm uses a **UV end band** (black to magenta), above 780 nm an **IR end band** (dark red to brown), with colour still ramping inside each band.

```
300 nm -> RGB (0, 0, 0)        black, UV band start
380 nm -> RGB (255, 0, 255)    magenta
450 nm -> RGB (0, 51, 255)     blue
520 nm -> RGB (36, 255, 0)     green
600 nm -> RGB (255, 176, 0)    orange
700 nm -> RGB (255, 0, 0)      red
900 nm -> RGB (204, 25, 38)    brown, IR band
```

### Spectrum fitting (click to toggle)

**Click a spectrum once to start, click again to stop.** Once enabled it **follows the pixel automatically**: changing the pixel or the ROI refits.

| Action | Result |
| --- | --- |
| First click on a spectrum | Mode on, fits the current spectrum |
| Click a new pixel on the main map | Refits to the new spectrum |
| Second click on the spectrum | Mode off, restores the raw curve and title |

While fitting the plot shows the measured curve, the model as a dashed line, each component dotted, every peak annotated with centre wavelength and FWHM, a vertical guide at each centre, and a title with the component count and R2. Near-coincident peaks are staggered across three label heights.

The peak count is chosen by **BIC**, and peaks closer than 2.5 % of the spectral window are rejected so one feature is never split in two.

Measured on the 6 kV dataset:

| Pixel | Result |
| --- | --- |
| (30, 25) | 2 peaks, R2 0.9887, 380.8 nm (FWHM 18.2) + 498.6 nm (FWHM 55.8) |
| (1, 1) | 2 peaks, R2 0.9963, 516.9 nm (FWHM 31.7) + 544.7 nm (FWHM 37.7) |
| (40, 40) | 2 peaks, R2 0.9881, 381.2 nm (FWHM 18.3) + 504.7 nm (FWHM 49.7) |

### Smoothing and denoising

**Smoothing** applies to two places only: the **displayed spectrum**, and the per-pixel **FWHM and R2 fits**. It does **not** change `Intensity`, `Peak WL`, `Centroid` or `Integ`, so seeing no difference on those maps is expected - switch to `FWHM` to see it.

```
total variation of the spectrum   None: 5184   9 pt: 2277
```

**Denoise** applies to the whole **working copy**, so spectra, every mapping and every fit afterwards use the denoised data; the imported data is kept and switching to Off restores it. On completion the status bar reports the size of the change:

```
PCA 4 comp (99.82% var): mean 9.70 counts, max 1618, 92.8% samples altered
```

**Comparing before and after**: while processing is active the spectrum plot also draws the untouched curve as a grey dotted line labelled `Raw (before processing)`, with the processed curve labelled `Processed`, and the title gains `| smoothed N pt` or `| denoised`.

### Trend and dependence fits

Right column `Analysis` -> `Trend / fit panel` -> `Open`.

```
1. Define an ROI on the main window
2. Enter the excitation value (temperature in K, or voltage in V)
3. [Add current ROI] records one point
4. Change the ROI or the file and repeat 3
5. With at least 4 points, choose a model and press [Fit]
```

| Model | Equation | X axis | Y axis |
| --- | --- | --- | --- |
| Varshni | `E(T) = E0 - alpha*T^2/(T+beta)` | temperature K | peak energy eV |
| Arrhenius | `I(T) = I0 / (1 + C*exp(-Ea/kT))` | temperature K | **peak intensity** |
| Linear | `y = ax + b` | any | peak energy eV |
| Quadratic | `y = ax^2 + bx + c` | any | peak energy eV |
| Power law | `y = a*x^b` | any | peak energy eV |

`E0` is the gap extrapolated to 0 K (GaN about 3.47 eV); `alpha` the temperature coefficient (1e-4 to 1e-3 eV/K); `beta` relates to the Debye temperature (200-1000 K); `Ea` is the **activation energy** (tens of meV points to shallow defects, hundreds to deep levels); an `R2` below 0.9 means the model does not apply.

**Four things to watch**:

1. Varshni and Arrhenius are **temperature laws**. Feeding an acceleration voltage produces a number with no physical meaning; use Linear, Quadratic or Power law for voltage series.
2. Temperature must be in **kelvin**.
3. Three-parameter models need at least four points.
4. Every point should use the same peak-extraction criterion.

### The two TIFF exports

| Option | Output |
| --- | --- |
| `-- Export --` | Placeholder, restored after each action |
| `Image or data...` | PNG / MAT / CSV |
| `ODEMIS OME-TIFF...` | **Full four-image layout that ODEMIS can open** |
| `Cropped TIFF...` | ROI cube only, lightweight |

| | ODEMIS OME-TIFF | Cropped TIFF |
| --- | --- | --- |
| Pages | 4 images (preview + survey + concurrent + spectrum) | Spectral pages only |
| ODEMIS compatible | **yes** | no |
| Keeps SEM layers | yes | no |

The ODEMIS export reproduces the source layout: four TIFF series, `SubFileType` on the preview page, LZW compression, one `EmissionWavelength` per channel, `FirstC` mapping in `TiffData`, `Plane` entries, `Filter` and `DetectorSettings` inside each channel, and the original `ExtraSettings` acquisition parameters.

The dropdown resets to the placeholder after each action, so **the same format can be exported repeatedly**.

```
Cropped : 1024 pages, 1.67 MB, re-imports with identical pixel data
ODEMIS  : 1027 pages, 7.59 MB, 4 Image elements, 1024 EmissionWavelength
```

### Special data

**Angle-resolved (AR)**: files whose pages are named `Angle-resolved` are recognised automatically. They carry **no wavelength calibration** (`Spectrograph/@wavelength` is `0.0`), so the app uses the **spectral channel index** (1..N) and labels it explicitly rather than inventing a 400-800 nm range. Peak maps become **Peak Channel** with a non-wavelength colormap.

**Files without page names**: if a TIFF has no `PageName` tag, the reader treats every page as a spectral slice, which keeps simply-written exports readable.

### Sanity-checking a result

1. **Look at the `R2` map**: dark regions mean the single-peak model does not apply, so FWHM there is not trustworthy.
2. **Overlay `SEM Survey`**: confirm that the CL bright regions line up with the sample structure.

**A zero on an FWHM map therefore does not necessarily mean no signal; it can also mean a failed fit.**

### Common pitfalls

1. Missing `imagecodecs` raises `requires the 'imagecodecs' package`. The 2026.11 series removed `lzw_decode` and fails with `could not import name 'lzw_decode'`; requirements.txt caps it at `<=2026.3.6`.
2. The conda MKL build of numpy crashes inside `np.linalg` on some machines, which is why this project creates the conda env and then installs the wheels with pip.
3. ROI selection and line scan start from the main map, never from a spectrum plot.
4. A mapping button needs an existing ROI.
5. Changing the band only recomputes `Intensity` and `Ratio`.
6. PCA denoising changes quantitative values; switch it off before comparing.
7. The AR channel index is not a wavelength.
8. Smoothing only shows up on `FWHM`.

### Headless use

```python
from core.reader import read_odemis_tiff
from core.mappings import compute_mapping
from core.processing import apply_denoise
from core.writer import write_cropped_tiff

data = read_odemis_tiff('scan.ome.tiff')
data.spectral_cube          # (rows, cols, bands), uint16
data.wavelengths            # per-channel axis, exactly as stored
data.pixel_size_um          # from PhysicalSizeX

values, info = compute_mapping(data, 'fwhm_gauss', (400, 600))
cube, label, explained = apply_denoise(data.spectral_cube, 'pca4')
write_cropped_tiff('roi.tif', data.spectral_cube[10:40, 10:40], data.wavelengths)
```

### Notes

- Per-pixel fitting costs about 2.2 ms, so a Gaussian FWHM map over 75x75 takes roughly 12 s. Half-max takes 1.2 s; use it for a quick look.
- Fitting is pure numpy (closed-form linear solve plus coordinate descent) rather than a scipy optimiser, which keeps it fast and avoids the native crashes seen with the conda MKL build of numpy.
- Angle-resolved files carry no wavelength calibration, so the channel index is used and labelled as such. No wavelength axis is ever invented.


### Parameter reference

Every control in the interface and what it actually changes.

| Parameter | Location | Range | Meaning | Default |
| --- | --- | --- | --- | --- |
| Min / Max WL | Right-hand sliders | The wavelengths present in the file | Integration window for `Intensity` and `Ratio`; the other mappings ignore it | Full range |
| Mapping | Seven buttons under each map | Seven modes | See the mapping table | `Intensity` |
| FWHM algorithm | Dropdown under each map | `Half-max` / `Gaussian` / `Lorentzian` | See the FWHM table | `Half-max` |
| Colour axis | Dropdown under each map | Eight palettes | See the colormap table | `Parula` |
| Display mode | Right column | CL band / SEM Survey / SEM Concurrent / Composited | Which layer the main map shows | CL band |
| Smoothing | Right column | Off / 3 / 5 / 9 / 15 / 25 pt | Hann window length, applied to the **drawn curve** and to the per-pixel **FWHM and R2 fits** | Off |
| Denoise | Right column | Off / SG 5 / SG 9 / PCA 2-6 | Applied to the whole working copy | Off |
| Trend model | Trend panel | Varshni / Arrhenius / Linear / Quadratic / Power | See the trend table | Varshni |

**Fixed thresholds in the source** (changing them means editing code):

| Constant | Value | File | Meaning |
| --- | --- | --- | --- |
| `MIN_RSQUARE` | 0.4 | `core/fitting.py` | A single-peak fit below this R2 is reported as invalid and drawn as zero |
| `MAX_WIDTH_FRACTION` | 0.5 | `core/fitting.py` | A fitted width above this fraction of the spectral window is rejected, so noise cannot pass as a broad band |
| Peak ceiling | 4 | `core/fitting.py` | Upper bound searched by BIC |
| Peak separation | 2.5 % of window | `core/fitting.py` | Peaks closer than this are treated as one feature |
| UV / IR bands | 380 / 780 nm | `core/colormaps.py` | Boundaries of the visible ramp; outside them the end bands apply |

**Three settings that are easy to misjudge**:

1. **A wider smoothing window flattens narrow peaks.** The spectrum holds 1024 points across roughly 430 nm, so 25 pt spans about 10 nm, enough to halve the 380 nm feature that is only 18 nm wide. Use 15-25 pt to read an envelope, 3-9 pt when peak position or width matters.
2. **Fewer PCA components means smoother but can swallow real weak peaks.** Four components usually retain 99.8 % of the variance and is a safe starting point; two suits very noisy data but can collapse a two-peak structure into one.
3. **The band sliders only affect two mappings.** `Intensity` and `Ratio` follow them; the other five always use the full spectrum, so those maps not moving is expected.
### License

MIT, see [LICENSE](LICENSE).