# 工作台化 UI 与新增科学工作流设计（2026-08-01）

## 目标

把上一轮 PCT/Van't Hoff 的学习成果扩展成完整的一轮：补齐"储氢数据工作台"手册中剩余的科学工作流（Kissinger 活化能、等温 JMAK-Arrhenius / Sharp-Jones），新增工程支撑层（运行批次 + metadata.json 审计、JSON 导入格式配置、.hdw 工作区归档），并把单栏 Tkinter 界面升级为三栏工作台（顶部工具条 + 左侧数据树 + 中间工作流 + 右侧结果区），支持浅色/深色主题。

## 新增模块

### kissinger.py

- `fit_kissinger(points)`：输入 `(β, Tp)` 列表，拟合 `ln(β/Tp²) = slope×1000/Tp + intercept`；Ea = −slope×R（kJ/mol），指前因子 A = exp(intercept)×Ea/R。至少 3 组、β 不重复，否则 `KissingerError`。
- `write_kissinger_excel(fit, path)`：输出拟合数据 + 汇总 sheet。

### isothermal_kinetics.py

- `fit_jmak(times, alphas, temperature_c, alpha_range)`：`ln(-ln(1-α)) = n·ln(t) + n·ln(k)`，默认 α 窗口 0.1–0.9。
- `fit_arrhenius(results)`：`ln(k) = ln(A) − Ea/(R·T)`，x = 1000/T。
- `judge_sharp_jones` / `judge_sharp_jones_batch`：15 个 g(α) 模型（A2–A4、R2/R3、D1–D4、F1–F3、P2–P4）按 `g(α) vs t` 线性度 R² 判定；各温度最优模型一致（或用户强制指定共同模型）时才计算 Ea。
- `write_kinetics_excel(...)`：JMAK / Arrhenius / Sharp-Jones 三个 sheet。

### run_storage.py

- `create_run(workspace, workflow, sources, params)`：建立 `runs/<时间戳>/raw|processed|preview|origin`，把源文件复制进 `raw/`，原子写入 `metadata.json`（schema_version、时间戳、流程、状态、源文件 SHA-256、参数、输出记录）。
- `update_run_status`、`record_output`、`list_runs`、`read_run`：均以原子 JSON 写回。

### import_profiles.py

- 对齐工作台 `import_profiles` 设计：JSON 声明分隔符、表头关键字、时间格式、5 列下标映射（time/room_temp_c/lp_pressure/hp_pressure/reactor_temp_c）与单位。
- `load_profile` / `save_profile` / `list_profiles` / `validate_profile` / `profile_to_column_map`。
- `parser.parse_txt(..., profile=None)`：可选列映射，默认保持原位置解析，向后兼容。

### workspace.py

- `create_workspace` / `open_workspace`：`workspace.json`（身份 + lineage）+ `conditions.json`（体系→样品→项目→条件树）+ `runs/`。
- `export_workspace_archive`：打包 `.hdw`（ZIP + manifest.json + 逐文件 SHA-256）。
- `inspect_archive`：导入前校验。
- `import_workspace_archive(mode)`：三种模式——`takeover` 保留身份、`continue` 旧目录备份后替换、`independent` 生成新身份并记录 lineage。

## GUI 布局

```
┌────────────────────────── 顶部工具条 ──────────────────────────┐
│ 标题 | 工作区 | 全局配置 | 环境检测 | 浅色/深色 | 工作区名称      │
├──────────┬──────────────────────────┬─────────────────────────┤
│ 数据树    │ 中间工作流区               │ 右侧结果区              │
│ +体系/样品│ 输入文件行（TXT/多TXT/循环/ │ Notebook:              │
│ /项目/条件│  PCT/Excel + 质量/编码/格式 │  结果摘要 / 运行记录 /   │
│ 搜索/重命名│ 参数行（工作流/时间/温度/阈值）│  输出位置              │
│ /删除     │ 数据块预览 + 勾选           │                        │
│          │ 输出行 + 导出按钮           │                        │
└──────────┴──────────────────────────┴─────────────────────────┘
                       状态栏
```

- 自定义 ttk 浅色/深色主题（无第三方依赖，保持 exe 精简）。
- 左侧数据树持久化到工作区 `conditions.json`；新增/重命名/删除/搜索节点。
- 右侧运行记录来自 `run_storage.list_runs`；导出完成后自动记录批次并显示摘要。
- 全局配置：设备参数（只读提示）、TXT 格式管理（新建/编辑/删除 JSON，供解析器选用）。
- 环境检测：Python / Origin / 配置目录 / 工作区状态。
- 新增两个工作流类别：
  - `Kissinger活化能`：多选 TPD/DSC TXT → 逐文件填写 β、Tp（β 不重复、至少 3 组）→ 拟合 + Excel；
  - `等温动力学`：选择 Excel（每 sheet 一个温度，两列：时间/容量）→ 填写温度 → JMAK + Arrhenius + Sharp-Jones → Excel。

## 验证

- 新增测试：`test_kissinger.py`（5）、`test_isothermal_kinetics.py`（8）、`test_run_storage.py`（5）、`test_import_profiles.py`（7）、`test_workspace.py`（9），合计新增 34 个用例。
- 全量 `pytest -q`：225 passed（上一轮 190）。
- 真实 UI 冒烟：构建窗口、主题切换、工作区设置/条件树、新类别切换、格式下拉均通过。
- 端到端冒烟：Kissinger Excel、等温动力学 Excel（3 个 sheet）、运行批次 metadata（状态 completed）均成功。
- exe 是否重新打包：否（本次未重新打包）。
