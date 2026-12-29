# 储氢数据工作台（Hydrogen Data Workbench）

面向储氢材料研究的 PySide6 工作台。2.0 源码集成 XPS 自动分峰与 XRD Rietveld 精修。已有 Release 可能早于源码版本。

## 科学分析安装

Python 3.10+，建议使用独立 Python 3.12 环境。在仓库根目录执行：

```sh
python -m pip install .
hydrogen-workbench
```

普通安装已包括 XPS、Matplotlib 和 XRD 解析。`pip install ".[xps]"` 可显式选择光谱依赖，
`.[xrd]` 增加 PyCifRW，`.[all]` 包含两组；均不安装 GSAS-II。开发环境使用 `pip install -e ".[dev]"`。
Linux 如缺中文字体请安装 Noto Sans CJK。Windows 以外不支持 Origin COM 和 EXE 自动更新。

### XPS 自动分峰

选择同一样品的 VGD（可带同名 XML）、Excel、CSV、TXT、XY 或文件夹。核对谱区、强度单位（文本默认 CPS）、
基线与荷电校正。C 1s 自动校正默认 284.8 eV；已校正数据应选不校正。切勿将多个样品混在同一目录。
选择新的样品目录名后开始拟合。输出峰表、`*_Origin_含基线闭合填充.csv` 与 `*_xps_result.json`。
保持成对文件名不变，从“打开结果”选 JSON 即可重画。模型选择含 BIC 和弱峰显著性筛选；
RSF 表面原子比为估算值。检查基线微调警告和低于 2σ 的组分。Excel 与 Origin 单独导出。

### XRD 与外部 GSAS-II

XY/XYE、CSV、TXT、支持的 Rigaku RAW 和 RASX 可本地预览，其他 RAW 和 FXYE 交给后端读取。
核对波长、步长、2θ 范围、计数及权重。勾选物相，点结构文件可替换 CIF。
内置 Cu Kα1/2 只是未标定模板，无标样默认跳过尺寸/微应变。唯象量不能当作绝对尺寸。
使用标样时须核对证书和晶格常数。输出工程、阶段记录、曲线、Bragg 峰位和 JSON；无后端也可重画。
量的类别为 refined 精修、derived 导出、phenomenological 唯象、fixed 固定。质量分数未包含非晶相。

精修或标定需要用户另装 [GSAS-II 脚本环境](https://gsas-ii.readthedocs.io/en/latest/packages.html)。
已有环境请确保该 Python 可导入 PyYAML、PyCifRW 和 GSASIIscriptable。在全局配置 → XRD 后端选择该环境的
Python 和可选的 GSAS-II 目录，点击检测。按 GSASII_PATH、当前后端解释器可导入的 GSASII、用户配置目录依次探测。
目录可指向 GSASII 或其父目录。只有受信任的本地解释器和程序目录才能使用。

Windows 推荐安装 64 位 Python 3.12 和 Git for Windows。下载 Release 附件 setup_gsas.py 后，在下载目录运行
`py -3.12 setup_gsas.py`；使用源码时运行 `py -3.12 tools/setup_gsas.py`。安装程序会下载官方源和匹配的二进制组件，
不覆盖已有目录；可用 `--dest 新目录` 更换安装位置。默认安装到用户主目录
下新建的 .hdw-gsas，按其输出配置路径。平台和 Python 版本需有匹配的二进制；不匹配时请按官方说明另配环境。
临时工作目录可设置 MGXRD_TMPDIR；最终结果在所选目录内发布，不覆盖已有样品目录。GSAS 工程仅在本地使用，分享前检查内部文件路径。

内置结构来自 [Crystallography Open Database](https://www.crystallography.net/cod/)，按 CC0 提供。
详见 [来源与致谢](THIRD_PARTY_NOTICES.md)。注意 COD 1008288 是氘化物，不能不经核对作为普通氢化物定量。

从 [GitHub Releases](https://github.com/Alantedx/hydrogen-data-workbench/releases/latest) 下载 HYDROGEN_EXE.exe，放入用户可写目录。v1.1.0 起可点击“环境检测”右侧的“检查更新”。确认后下载稳定版、核对 GitHub SHA-256 并重启。旧版保留为 .exe.bak。安装目录不可写时请手动下载。

## 功能

- **原始数据解析**（`parser.py` / `import_profiles.py`）：Sieverts 型仪器 TXT 格式解析，支持导入格式配置（列顺序、表头关键词、单位、时间格式），可在 GUI 中新建数据格式
- **预处理与过滤**（`preprocess.py` / `data_filter.py`）：时间范围、温度筛选等
- **H₂ 含量计算**（`formula_engine.py`）：LP/HP 压差 → H₂ 含量（wt%）计算
- **动力学分析**：
  - 活化能（`activation_energy.py` / `kissinger.py`）：Kissinger 法
  - 等温动力学（`isothermal_kinetics.py`）
- **PCT 与 Van't Hoff**（`pct_vanthoff.py`）：PCT 曲线与 Van't Hoff 热力学分析
- **循环性能**（`cycle_performance.py`）：吸放氢循环性能评估
- **输出**：
  - Excel 导出（`excel_writer.py`）：带中文表头与多工作表
  - Origin 自动绘图（`origin_plotter.py`）：经 win32com 驱动 Origin 生成图
- **工作区与运行记录**（`workspace.py` / `run_storage.py`）：记录流程、时间、状态及输出路径

## 环境要求

- Python 3.10+；依赖见 requirements.txt，pywin32 仅 Windows。
- 吸放氢和 TPD 完整拟合及 Origin 绘图需要本机安装 Origin，导出前请保存当前 Origin 项目。

## 安装与运行

```bash
pip install -r requirements.txt
python qt_workbench.py
```

## 测试

```bash
pip install -r requirements-dev.txt
pytest tests/
```

默认科学测试使用合成数据，不要求 Origin 或 GSAS-II。后端环境可执行 `python -m pytest tests/science/test_gsas.py` 验证真实双相精修及回退。CI 在 Windows、macOS、Linux 使用 `pytest -m "not origin"`。

> 注：`tests/` 中依赖的实验数据 fixture（`.xlsx`/`.opju`/`.png`）为实验室数据，未包含在本仓库中。

## 打包为 EXE

```bash
pyinstaller qt_hydrogen_exe.spec   # 产出 dist/
# 可选：NSIS 安装包
makensis installer.nsi
```

## 项目结构

| 模块 | 说明 |
| ---- | ---- |
| `qt_workbench.py` | GUI 主程序 |
| `parser.py` / `import_profiles.py` | 数据解析与导入格式配置 |
| `preprocess.py` / `data_filter.py` | 预处理与过滤 |
| `formula_engine.py` | 含量计算公式引擎 |
| `activation_energy.py` / `kissinger.py` | 活化能（Kissinger） |
| `isothermal_kinetics.py` | 等温动力学 |
| `pct_vanthoff.py` | PCT / Van't Hoff |
| `cycle_performance.py` | 循环性能 |
| `excel_writer.py` / `origin_plotter.py` | Excel / Origin 输出 |
| `workspace.py` / `run_storage.py` | 工作区与运行归档 |
| `worker.py` | 后台工作线程 |
| `config.py` | 全局配置 |
