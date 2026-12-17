# 储氢数据工作台（Hydrogen Data Workbench）

面向镁基储氢材料研究的 Sieverts 型仪器数据处理与分析工具（Windows 桌面应用，PySide6）。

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

- Windows + Python 3.10+
- 依赖：`numpy`、`pandas`、`openpyxl`、`pywin32`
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

默认测试套件使用合成数据和 mock，不要求本机安装 Origin。需要运行真实 Origin COM 集成测试时，使用 `@pytest.mark.origin` 标记并显式执行；CI 默认使用 `pytest -m "not origin"`。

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
