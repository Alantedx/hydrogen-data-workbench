# PCT/Van't Hoff 类别设计

日期：2026-08-01

## 目标

为 HYDROGEN_EXE 增加"PCT/Van't Hoff"类别，对标课题组另一套"储氢数据工作台"的 PCT 工作流：从样品文件夹自动识别温度子文件夹与 REH（吸氢）/ DEH（放氢）压力台阶文件，逐温度计算容量曲线、给出平台平衡压力 Peq 建议，由用户逐项确认 Peq 后进行 Van't Hoff 拟合（ΔH、ΔS），并输出单个 Excel。

本类别不进行 Boltzmann 拟合，不创建或控制 Origin。

## 已确认规则

- 文件夹命名：样品根文件夹名包含唯一 `质量mg`（例如 `PCT示例样品-150mg`）时自动识别样品质量；无唯一质量时允许用户在导出前手动填写主界面质量框。
- 布局兼容两种形式：
  - 温度优先：`样品/<温度>/REH/01_xxx.txt` 与 `样品/<温度>/DEH/01_xxx.txt`；
  - 方向优先：`样品/REH/<温度>/01_xxx.txt` 与 `样品/DEH/<温度>/01_xxx.txt`。
- 方向文件夹名兼容：REH/ABS/吸氢/再氢化为吸氢；DEH/FQ/放氢/脱氢为放氢。
- 温度文件夹名匹配数字，例如 `280℃`、`280C`、`280`。
- 同一温度/方向的多个台阶 TXT 按文件名字母顺序拼接为一个连续压力序列。
- 每个 TXT 选择达到 `min_rows` 且数据行数最多的数据块。
- 容量计算沿用现有气体定律公式：
  - 吸氢（REH）用 `HP_bar` 压降与 `SMALL_RESERVOIR_ML`（75.1 mL）；
  - 放氢（DEH）用 `LP_bar` 升压与 `DEAD_VOLUME_ML`（13.1 mL）；
  - 累计容量 = Σ(20000 × ΔP × V / (8.314 × (Reactor_C+273.15) × 质量))，逐台阶累计。
- Peq 建议：取压力序列后半段最长稳定平台区间的均值作为建议值，平台半宽为区间标准差；Peq 必须由用户在对话框逐项确认（软件只给建议）。
- Van't Hoff：对同一方向、至少 2 个温度的有效 Peq 拟合 `ln(Peq) = slope×1000/T + intercept`，ΔH = −slope×R（kJ/mol），ΔS = intercept×R（J/mol/K）；点数不足时不计算该方向拟合并在摘要中警告。

## 架构

新增 `pct_vanthoff.py`，将 PCT 扫描、容量计算、Peq 建议、Van't Hoff 拟合和 Excel 写入与 GUI 隔离。

主要数据结构：
- `PCTStepFile`：单个台阶 TXT 与选中 `DataBlock`；
- `PCTSource`：一个温度/方向的分组（文件列表、拼接后的 DataFrame、压力列、储罐体积、`capacity_wt_percent(mass_mg)`、`suggest_peq()`）；
- `PCTScanResult`：所有来源、自动识别的质量、温度列表、命名错误、缺失方向与不可用原因；
- `PeqRow`：用户确认的温度/方向/Peq/平台半宽；
- `VanTHoffFit`：方向、斜率、截距、ΔH、ΔS、R²、拟合点；
- `PCTResult`：输出路径、来源、Peq 行、拟合与警告。

主要函数边界：
- `scan_pct_folder(folder, encoding, min_rows)`：扫描、解析、拼接、返回 `PCTScanResult`；
- `run_pct_vanthoff(scan, peq_rows, output_path, mass_mg)`：校验质量与 Peq，拟合 Van't Hoff，写 Excel；
- `write_pct_vanthoff_excel(...)`：固定输出"每个温度/方向一个容量 sheet + Peq 与 Van't Hoff 汇总 sheet"。

`config.py` 注册 `PCT/Van't Hoff` 类别（`source="folder"`），并新增设备体积常量 `SMALL_RESERVOIR_ML`、`LARGE_RESERVOIR_ML`、`GAS_CONSTANT_J_MOL_K`。

`main.py` 只负责类别切换、文件夹选择、后台扫描、Peq 确认对话框、启动后台任务与显示结果，全部沿用 `cycle_performance` 的 Worker/令牌模式。

## 扫描与排序

扫描用户所选文件夹的直接子目录：
- 子目录名可识别为方向（REH/DEH 等）时按"方向优先"解释，其下级目录为温度；
- 否则按"温度优先"解释，其下级目录中可识别为方向的子目录提供台阶文件。

温度解析失败或方向子目录无 TXT 时写入 `naming_errors` / `missing_directions`。命名错误阻止导出；没有任何可用来源时提示并禁止导出。

同一温度/方向的台阶文件按文件名升序拼接；`Time_min` 排序保证时间顺序稳定。

## Peq 与质量流程

- 文件夹选择只触发后台扫描；扫描完成回到主线程后进入 READY 状态，预览列出每组温度/方向、文件数与建议 Peq。
- 用户点击"导出 Excel"后弹出 Peq 确认对话框：逐项显示建议值，用户核对/修改；任何一项不是正数则阻止确认。
- 主界面质量框作为质量覆盖值；为空或非法时回退到文件夹名识别值。
- 用户取消任一对话框时本次导出整体取消，不产生不完整工作簿。

## Excel 布局

工作簿包含：
- 每个温度/方向一个 sheet，命名为 `<温度>C_REH` / `<温度>C_DEH`（例 `300C_REH`），列为 `时间(min)`、`容量(wt%)`、`压力(bar)`；
- `Peq与Van't Hoff` 汇总 sheet：Peq 表（温度、方向、Peq(bar)、平台半宽）+ 拟合表（方向、斜率、截距、ΔH、ΔS、R²、点数）。

使用 openpyxl 写入，保存时沿用现有权限错误提示策略。sheet 名固定且不含 Excel 非法字符。

## 验证

- `tests/test_pct_vanthoff.py` 覆盖：类别注册、温度优先/方向优先扫描、质量识别、容量累计、平台 Peq 建议、Van't Hoff 热力学一致性与最少点数约束、Excel 输出结构、非法质量拒绝。
- 全量回归 `pytest -q` 必须保持全绿。
- 用"储氢数据工作台"安装目录自带的 PCT 示例数据（`resources/examples/pct/PCT示例样品-150mg`）做冒烟验证。
