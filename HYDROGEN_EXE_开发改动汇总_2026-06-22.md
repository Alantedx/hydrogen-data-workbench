# HYDROGEN_EXE 开发改动汇总

更新时间：2026-06-22

本文记录截至目前围绕 `HYDROGEN_EXE` 已完成的主要开发、修复和验证结果，供后续继续开发或交接审查使用。

## 维护约定

- 后续本项目所有代码、UI、打包、测试、Origin 格式或流程改动，都要同步追加记录到本文档。
- 文档路径固定为：`E:/AI-Work/HYDROGEN_EXE/HYDROGEN_EXE_开发改动汇总_2026-06-22.md`。
- 每次记录应尽量包含：改动目的、涉及文件、验证方式、exe 是否已重新打包。

## 1. 基础数据处理与安全约束

- 内部 `DataFrame` 列名继续保持 ASCII，例如 `Time_min`、`Temp_C`、`LP_bar`、`HP_bar`、`Reactor_C`、`H2_total_wt`。
- TXT 数据行识别使用 `HH:MM:SS` 开头的正则，避免把中文表头或其他说明行误当作数据。
- 编码支持 `utf-8-sig`、`utf-8`、`gbk` 自动检测，并要求检测到有效数据行后才接受该编码，降低误解码风险。
- 公式引擎已使用 AST 白名单计算方式，不使用裸 `eval` / `exec`。
- 日志写入用户可写目录，避免打包 exe 后因安装目录不可写导致失败。

## 2. GUI 与导出流程

- GUI 增加“选择多个 TXT 文件”按钮，可同时选择多个实验 txt。
- 输出区域增加 Excel 文件名输入框，允许用户自定义导出的 Excel 文件名。
- 单文件和多文件都共用同一套导出流程。
- 主界面的样品质量作为基准质量；吸氢/放氢的零点选择窗口里可以为当前 txt 单独输入质量。
- 对吸氢、放氢类别，即使点击“导出 Excel”，也会自动完成 Origin 拟合流程，并把拟合结果写回 Excel。
- 已移除“导出到 PPT / Send Graphs to PPT”相关按钮和代码，不再自动调用 Origin 的 SendToPPT 插件。
- 不再进行 PNG 导出。
- Origin 导出后不关闭 Origin，只释放 COM 控制权，用户可以继续在 Origin 里手动编辑或关闭。

## 3. Excel 输出

- Excel sheet 名已清洗非法字符并限制长度，避免保存失败。
- 多文件导出时，选中的数据写入同一个 Excel；不同 txt 文件写入不同 sheet，优先使用 txt 文件名命名。
- `write_to_excel` 接收 `category`，根据吸氢/放氢类别应用对应公式并输出相关列。
- 每个 sheet 的公式计算会优先使用该 txt 在零点窗口里单独输入的质量；未单独修改时使用主界面的基准质量。
- Origin 拟合参数表写入 Excel 的新增两列。
- 拟合后的 y 数据写入 Excel 的新增列：
  - 放氢：`拟合后放氢量`
  - 吸氢：`拟合后吸氢量`
- 多文件拟合结果使用 `_fit_key` 区分来源文件，避免不同 txt 的 block_index 重复时覆盖拟合结果。

## 4. 零点处理

- 放氢类别使用 `LP_bar` 选择零点：整列减去零点，负数置 0，并裁掉起始平台段后重新计算 `Time_min`。
- 吸氢类别使用 `HP_bar` 选择零点：按 `(HP_bar - zero_point) * -1` 转换，负数置 0。
- 多文件导出时，每个 txt 文件单独弹出零点选择窗口；几个文件就选择几次零点。
- 零点选择窗口同时提供质量输入框，默认值来自主界面基准质量。
- 确认后，该 txt 的 Excel 公式计算和 Origin 拟合绘图都会使用该窗口中输入的质量。
- 零点预览窗口已加大：
  - 最少显示 60 行
  - 平台后额外显示 12 行
  - 可见行数提升到 42 行

## 5. Origin 基础集成

- Origin COM 在后台工作线程中使用 `pythoncom.CoInitialize()` / `CoUninitialize()`。
- Tkinter UI 更新仍通过主线程回调完成，避免后台线程直接操作 Tk 控件。
- Origin 项目保存路径改为用户选择的输出目录。
- Origin 连接优先尝试连接正在运行的 Origin；必要时再启动 Origin。
- 导出完成后不调用 Origin 关闭命令，避免“Origin 正由另一个程序控制，目前无法关闭”的问题。

## 6. Origin 图格式

放氢、吸氢图使用统一图形格式，主要设置如下：

- X 轴标题：`Time (min)`。
- 放氢 Y 轴标题：`Dehydrogenation (wt%)`。
- 吸氢 Y 轴标题：`Hydrogenaton (wt%)`。
- 字体：Times New Roman，22 号，加粗。
- X 轴起始刻度：`-5`。
- X 轴结束刻度：使用 GUI 选择的时间范围；选择 60 min 时，X 轴最大值就是 60。
- X 轴主刻度：
  - 时间范围小于等于 60 min：增量 10
  - 时间范围大于 60 min：增量 20
- Y 轴范围：
  - 放氢：从上到下增大，最下方为当前截取数据最大值 + 0.7
  - 吸氢：从上到下减小，最上方为当前截取数据最大值 + 0.7
- 上、下、左、右轴线都显示，线宽为 3。
- 曲线线宽调整为 2 pt；Origin LabTalk 内部写入值为 `1000`。
- 左轴和下轴显示向内主/副刻度，上轴和右轴不显示主/副刻度。
- 去掉右上角图例线条示例。
- 去掉左上方图名。
- 打开数据点显示控制：
  - 每 10 个点显示 1 个点
  - 不显示跳过点导致的线条间断

## 7. Boltzmann 拟合

- 吸氢和放氢类别都会进行 Origin 自带 Boltzmann 非线性拟合。
- 拟合函数来自 Origin Basic Functions / Boltzmann：
  `y = A2 + (A1-A2)/(1 + exp((x-x0)/dx))`
- Origin 负责执行 NLFit 并返回参数。
- 程序根据 Origin 返回的参数在 Python 中计算拟合曲线 y。
- 拟合后的第一个 y 值强制为 0。
- Origin 图绘制使用拟合后的 y，而不是原始 y。
- Excel 同时输出拟合参数表和拟合后的 y 列。

## 8. 多文件一图多线

- 多个 txt 文件可以合并导出到一个 Origin 图中。
- 每个 txt 文件对应一条独立曲线，每条曲线有自己的 X/Y 数据。
- 默认符号顺序：
  1. 方块
  2. 正三角
  3. 倒三角
  4. 圆形
  5. 更多曲线使用随机符号
- 默认颜色顺序：
  1. 红
  2. 黄
  3. 蓝
  4. 绿
  5. 更多曲线使用随机颜色
- 多曲线拟合现已改为“每条曲线单独 2 列临时拟合，再写入最终干净 worksheet 统一画图”。
- 该改动修复了真实 Origin 中后续曲线拟合返回 `-1.23457e-300`、最终图只剩一条红色低值曲线的问题。

## 9. 最新问题修复

最近一次修复针对用户反馈：

> 生成的图完全不对，只有一根红色点线，并且 y 值都为 0.03 左右。

定位结果：

- 当前 Origin 工作簿实际已创建多组 X/Y 列。
- 但多曲线拟合时，后续曲线直接按第 3/4、5/6 列传给 Origin NLFit。
- 真实 Origin 在这种情况下对后续曲线返回无效拟合参数，导致回写后的 y 列为空或接近 0。
- 图层最终绑定到了这些坏掉的 y 列，因此肉眼只看到第一条低值红线。

修复方式：

- 新增 `_load_two_column_fit_input()`：每条曲线拟合前先加载为干净的 2 列 X/Y。
- 新增 `_match_row_count()`：确保拟合 y 长度与源曲线行数一致。
- 多曲线最终图只使用整理后的 fitted y 数据矩阵，不再使用中间拟合污染过的列。

## 10. 测试与打包状态

已完成验证：

- 全量测试：`105 passed`
- Origin 相关测试：`18 passed`
- 真实 Origin 烟测：
  - 两条曲线都生成有效 fitted y
  - `HYDROGENWKS_B` 最大值约 `4.887`
  - `HYDROGENWKS_D` 最大值约 `5.601`
  - 两条数据集各有 `748` 个点
- 已重新打包 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：2026-06-22 03:07:07

## 11. 主要涉及文件

- `main.py`：GUI、多文件选择、输出命名、零点收集、导出流程、拟合结果写回 Excel。
- `origin_plotter.py`：Origin COM、图格式、Boltzmann 拟合、多曲线绘图、Origin 保持打开。
- `excel_writer.py`：sheet 命名、Excel 写入、拟合参数与拟合 y 追加。
- `preprocess.py`：零点预览窗口、吸氢/放氢零点变换。
- `formula_engine.py`：安全公式引擎。
- `parser.py`：编码检测、数据块解析、ASCII 内部列名。
- `tests/test_origin.py`：Origin 图、拟合、多曲线回归测试。
- `tests/test_main_origin.py`：GUI 导出流程、吸放氢拟合、零点、多文件逻辑测试。
- `tests/test_excel.py`：Excel 输出与拟合结果写入测试。
- `tests/test_preprocess.py`：零点预览与吸氢零点计算测试。

## 12. 2026-07-01 FQ 放氢容量公式修复

问题来源：
- 用户使用桌面 `FQ-1-156mg.txt` 做放氢计算和 Origin 画图时，软件输出的最大容量约为 `3.125940038625388`，与手算文件 `FQ.xlsx` 的最大容量 `6.256173761537094` 不一致。

定位结果：
- 放氢公式中低压侧和高压侧使用的温度列写反。
- 手算表中低压侧 `H2_LP_wt` 使用反应器温度，软件原先使用样品温度。
- 手算表中高压侧 `H2_HP_wt` 使用样品温度，软件原先使用反应器温度。

修复内容：
- 修改 `config.py` 中放氢公式：
  - `H2_LP_wt` 改为使用 `Reactor_C`。
  - `H2_HP_wt` 改为使用 `Temp_C`。
- 新增 `tests/test_formula.py::TestEdgeCases::test_desorption_formula_matches_fq_manual_workbook`，用 FQ 手算行验证放氢公式，防止后续回归。

验证结果：
- 针对性回归测试：`1 passed`。
- 全量 pytest：`108 passed`。
- 用桌面 `FQ-1-156mg.xlsx` 的原始列重新计算，修正后最大容量为 `6.256173761537094`，与 `FQ.xlsx` 手算最大容量完全一致，差值为 `0`。
- 已重新打包到 `E:\AI-Work\HYDROGEN_EXE\dist_pending\HYDROGEN_EXE.exe`，文件时间 `2026-07-01 21:05:19`。
- 旧 `HYDROGEN_EXE.exe` 进程退出后，已将 `dist_pending\HYDROGEN_EXE.exe` 覆盖到正式 `dist\HYDROGEN_EXE.exe`；正式 exe 文件时间 `2026-07-01 21:05:19`。
- 覆盖完成后已删除 `dist_pending\HYDROGEN_EXE.exe` 备用文件。

## 13. 2026-07-08 新增 TPD 画图类别

需求来源：
- 新增画图类别 `TPD`。
- 只有吸氢和放氢类别显示/使用时间范围；TPD 类别将同一位置切换为截止温度选择。
- TPD 截止温度选项固定为 `400℃`、`450℃`、`500℃`。
- TPD 的容量计算来源、Excel 输出、Boltzmann 拟合和 Origin 图格式整体沿用放氢类别；区别是 x 轴改为反应器温度。

实现内容：
- 修改 `config.py`：新增 `TPD_TEMPERATURE_OPTIONS = [400, 450, 500]`，并在 `PLOT_CATEGORIES` 中新增 `TPD` 类别。
- TPD 使用放氢同款公式：`LP_bar` 计算 `H2_LP_wt`、`H2_HP_wt`、`H2_total_wt`。
- TPD 的 `x` 配置为 `Reactor_C`，`y` 仍为 `H2_total_wt`。
- 修改 `data_filter.py`：新增 `clip_max_value()`，用于按 `Reactor_C <= 截止温度` 裁剪数据。
- 修改 `main.py`：类别为 TPD 时，参数区从“时间范围”切换为“截止温度”，并显示 400/450/500℃ 三个选项。
- 导出 TPD 时不按 `Time_min` 裁剪，而是按 `Reactor_C` 截止温度裁剪；Origin x 轴上限同步使用所选截止温度。
- TPD 纳入 Boltzmann 拟合类别，Excel-only 导出时也会自动完成拟合并写回拟合参数和拟合后 y 列。
- TPD 按放氢同族处理：使用 LP 零点选择、放氢 y 轴标题 `Dehydrogenation (wt%)`、反向 y 轴、拟合后列标题 `拟合后放氢量`。
- Origin 绘图中 `Reactor_C` 显示为 `反应器温度 (℃)`。

验证结果：
- 新增/更新测试：
  - `tests/test_formula.py::TestEdgeCases::test_builtin_category_tpd_uses_desorption_formula`
  - `tests/test_main_origin.py::test_do_write_excel_tpd_uses_desorption_fit_header_and_reactor_x_axis`
  - `tests/test_main_origin.py::test_do_export_tpd_clips_by_reactor_temperature_not_time`
- TPD 定点测试：`3 passed`。
- 相关测试：`37 passed`。
- 全量 pytest：`111 passed`。
- 已重新打包正式 exe：`E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`，文件时间 `2026-07-08 08:00:51`，大小 `38,565,683` 字节。
- 打包前后确认没有运行中的 `HYDROGEN_EXE.exe` 进程占用。

## 14. 2026-07-08 TPD 零点预览轴修正

需求来源：
- TPD 类别选择零点时，预览列表第二列应显示反应器温度，而不是时间。

实现内容：
- 修改 `preprocess.py`：`ZeroPointDialog` 的第二列预览数据从固定 `time_data` 改为通用 `axis_data`，并新增 `axis_label` 参数，默认仍为 `时间(min)`，兼容吸氢/放氢。
- 修改 `main.py`：TPD 调用零点选择窗口时传入 `block.df["Reactor_C"]`，并设置 `axis_label="反应器温度(℃)"`。
- 吸氢/放氢仍传入 `Time_min`，显示 `时间(min)`，原流程不变。
- 更新 `tests/test_main_origin.py::test_do_export_tpd_clips_by_reactor_temperature_not_time`，断言 TPD 零点窗口使用 `Reactor_C` 作为预览轴。

验证结果：
- TPD 零点定点测试：`1 passed`。
- 相关测试：`15 passed`。
- 全量 pytest：`111 passed`。
- 已重新打包正式 exe：`E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`。

## 15. TPD 温度轴 150℃ 起点与补零点（2026-07-08）

- 目的：仅在 TPD 类别中，将 Origin 图 x 轴起点固定为 150℃，x 轴标题改为 `Temperature (℃)`，并保持 Times New Roman 加粗标题样式。
- 行为：当 TPD 数据源起始反应器温度高于 150℃ 时，导入 Origin 前自动从 150℃ 起按 1℃ 步长补放氢量为 0 的点，直到数据源起始温度前；补点参与后续 Boltzmann 拟合和绘图。
- 修改文件：`main.py`、`origin_plotter.py`、`tests/test_main_origin.py`、`tests/test_origin.py`。
- 验证：聚焦测试 `3 passed`；Origin/主流程相关测试 `33 passed`；全量测试 `113 passed`。
- 打包：已使用 PyInstaller 重新生成 `dist/HYDROGEN_EXE.exe`，打包前未发现正在运行的 HYDROGEN_EXE 进程。

## 16. TPD x轴温度显示间隔改为50℃（2026-07-08）

- 目的：仅针对 TPD 类别，将 Origin 图 x 轴主刻度显示间隔固定为 50℃。
- 行为：TPD 导出 Origin 图时传入独立的 `x_axis_major_step=50`；吸氢/放氢仍保持原有时间轴规则（60 min 及以下为 10，60 min 以上为 20）。
- 修改文件：`main.py`、`origin_plotter.py`、`tests/test_main_origin.py`、`tests/test_origin.py`。
- 验证：聚焦测试 `2 passed`；Origin/主流程相关测试 `33 passed`；全量测试 `113 passed`。
- 打包：已使用 PyInstaller 重新生成 `dist/HYDROGEN_EXE.exe`，打包前未发现正在运行的 HYDROGEN_EXE 进程。

## 17. TPD峰值识别改为升温段并增加零点页容量预览（2026-07-08）

- 背景：`活化2-tpd.txt` 含升温后降温段，若用完整数据全局最大容量判断峰值，会因降温段反应器温度较低导致公式容量略高，误把约 185.5℃ 处当作最大放氢量点。
- 修正：TPD 最大放氢量点改为仅在升温段识别，即从数据开始到第一次最高反应器温度之间寻找最大 `H2_total_wt`；本次目标文件抽查中最高温为 452.5℃，升温段最大放氢量点为 445.5℃。
- 行为：若升温段最大放氢量点位于所选截止温度范围内，则从该点开始及之后的 TPD y 值统一为该峰值；若升温段峰值在所选范围外，则保持原曲线不变。
- UI：吸氢、放氢、TPD 的零点选择窗口新增即时容量预览；修改零点或质量后会即时更新当前最大吸氢量/放氢量。
- 修改文件：`main.py`、`preprocess.py`、`tests/test_main_origin.py`、`tests/test_preprocess.py`。
- 验证：目标文件抽查确认升温段峰值为 445.5℃，峰值后平台化尾部 y 值一致；相关测试 `87 passed`；全量测试 `119 passed`。
- 打包：已使用 PyInstaller 重新生成 `dist/HYDROGEN_EXE.exe`。

## 18. 2026-07-08 TPD 低温段与 Boltzmann 拟合修复

问题来源：
- 用户反馈 TPD 图在 `150℃` 时已经显示约 `4.5 wt%`，与目标文件低温段实际放氢量不符。
- 复核目标文件 `活化2-tpd.txt` 后确认：原始最高温约 `452.5℃`；升温段最大放氢量点为 `445.5℃`，容量约 `4.491938926921828 wt%`；`150℃` 附近实际计算值约 `0.059 wt%`，不应被画成平台值。

定位结果：
- TPD 数据源包含升温后的降温段；按 `Reactor_C <= 截止温度` 简单筛选时，会把降温段低温高容量数据重新带回低温区，造成曲线形状错误。
- TPD 的 Boltzmann 拟合会回写拟合后的 y 列；对于低温基线段，若拟合方向或参数不稳定，会把 `150℃` 附近低值抬高到接近平台值。
- 之前只保护了“人工补出的 150℃ 零点段”，但本目标文件实际从约 `143℃` 开始采集，`150℃` 附近是原始低容量数据，不属于补点，因此还需要保护低温原始基线段。

修复内容：
- `data_filter.py`
  - 新增 `clip_heating_value_range()`。
  - TPD 截温改为只保留“首次达到最高反应器温度之前的升温段”，再按所选截止温度筛选，避免降温段低温高容量点污染低温曲线。
- `main.py`
  - TPD 导出从 `clip_max_value()` 切换为 `clip_heating_value_range()`。
  - 新增 `_tpd_zero_pad_count()`，统计高于 `150℃` 起始时人工补零点数量。
  - 新增 `_tpd_leading_source_count()`，统计 `150℃` 附近低温原始基线段，传给 Origin 绘图层用于拟合后保留原始低值。
  - 单文件和多文件 TPD 曲线都传递 `leading_fit_zero_count` / `leading_fit_source_count`。
- `origin_plotter.py`
  - `OriginCurve` 新增 `leading_fit_zero_count` 和 `leading_fit_source_count`。
  - Boltzmann 拟合后先按源行数对齐，再保留 TPD 低温基线段原始 y 值，最后强制人工补零段为 0。
  - `_calculate_boltzmann_y()` 新增 `y_values` 参考；若 Origin 返回的 Boltzmann 曲线方向与原始数据整体方向相反，自动翻转 `dx` 后重算拟合曲线。
- `hydrogen_exe.spec`
  - 排除 `torch`、`torchvision`、`transformers`、`tensorflow`、`onnxruntime`、`boto3`、`botocore`、`cv2`、`av`、`matplotlib`、`scipy`、`pytest` 等无关大型库，避免 PyInstaller 打包误分析无关依赖。

新增/更新测试：
- `tests/test_filter.py::TestClipHeatingValueRange`
  - 覆盖 TPD 截温只取升温段，不再把降温段低温高容量点带入。
- `tests/test_main_origin.py`
  - 覆盖 TPD 人工补零点数量传递。
  - 覆盖 TPD 低温原始基线段数量传递。
  - 覆盖 `_tpd_leading_source_count()` 对 `150℃` 附近低容量段的识别。
- `tests/test_origin.py`
  - 覆盖 Boltzmann 拟合后人工补零段保持为 0。
  - 覆盖 Boltzmann 拟合后 TPD 低温原始基线段保持原始低值。
  - 覆盖拟合方向与源数据相反时自动修正 `dx`。

验证结果：
- 针对性回归测试：`8 passed`。
- 全量 pytest：`127 passed`。
- 目标 TPD 文件链路抽查：
  - 原始行数：`1400`
  - 原始最高反应器温度：`452.5℃`
  - 升温段截取至 `450℃` 后行数：`507`
  - 截取温度范围：`143.2℃` 到 `450.0℃`
  - `150℃` 附近 y 值约 `0.059 wt%`
  - 升温段最大点：`445.5℃`，`4.491938926921828 wt%`
  - `leading_fit_zero_count = 0`
  - `leading_fit_source_count = 38`
- 已重新打包正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-08 12:31:26`
  - 文件大小：`62,724,428` 字节

## 19. 2026-07-09 TPD 拟合列写回 Excel 错位修复

问题来源：
- 用户反馈 `3种+10%_multi.xlsx` 第二页 `+10%Ni-128mg` 的 TPD/放氢拟合后曲线出现不合理形状：从 0 突然跳到约 0.47，随后平台再慢慢上升。

定位结果：
- TPD 画 Origin 图时，如果数据源第一条反应器温度高于 `150℃`，软件会为了图的 x 轴从 `150℃` 开始，在传入 Origin 前补入若干个放氢量为 0 的合成点。
- Origin 返回的 Boltzmann 拟合 y 值长度对应的是“补点后的画图数据”，但 Excel sheet 只有原始数据行。
- 旧逻辑把补点后的拟合 y 值完整写回 Excel，导致前几十行被合成零点占位，真实拟合值整体向后错位，表现为 Excel 中曲线突然从 0 跳到约 0.47。
- 另外，TPD 低温原始基线保留数量是在补点前计算的；传给 Origin 后如果不加偏移，会从合成补点开始保留，不能正确保护第一批真实低温数据。

修复内容：
- `main.py`
  - 新增 `_trim_fitted_y_for_excel()`，TPD 写回 Excel 前先裁掉 Origin 图专用的合成补点，再按原始数据行数截断。
  - 单文件和多文件 TPD 都记录每条曲线的补点数量与原始行数，确保每个 sheet 的“拟合后放氢量”与该 sheet 原始数据逐行对齐。
  - 向 Origin 传递 `leading_fit_source_offset`，让低温基线保护从真实数据起点开始，而不是从 `150℃` 合成补点开始。
- `origin_plotter.py`
  - `OriginCurve` 新增 `leading_fit_source_offset`。
  - `create_graph()` / 多曲线拟合流程支持基线保护偏移。
  - `_preserve_leading_fit_source_values()` 改为从 `offset` 行开始保留指定数量的源数据低温基线。
- `tests/test_main_origin.py`
  - 新增单文件 TPD 拟合 y 写回 Excel 时去除补点的回归测试。
  - 新增多文件 TPD 每条曲线按各自补点数量去除补点的回归测试。
- `tests/test_origin.py`
  - 新增 Origin 拟合后在存在 TPD 补点时仍能从真实数据起点保留低温基线的回归测试。

验证结果：
- 新增定点回归测试：`3 passed`
- Origin/主流程相关测试：`45 passed`
- 全量 pytest：`130 passed`
- 打包前确认没有运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 已用 PyInstaller 重新生成正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-09 03:54:07`
  - 文件大小：`62,723,630` 字节

## 20. 2026-07-09 三个画图模式保留 Origin 图例

需求来源：
- 用户反馈吸氢、放氢、TPD 三个画图模式最后生成的图区分每条曲线代表的数据源不方便，需要保留图例，后期可在 Origin 中手动删除。

实现内容：
- `origin_plotter.py`
  - `create_graph()` / `create_multi_curve_graph()` 新增 `show_legend` 参数，默认仍为 `False`，保持底层格式函数的兼容性。
  - `_apply_graph_format()` 新增 `show_legend` 参数；为 `True` 时执行 `legend.show = 1;`，不再执行 `legend.show = 0;` 和 `label -r legend;`。
- `main.py`
  - GUI 导出 Origin 时，吸氢、放氢、TPD 三个 Boltzmann 拟合画图类别均传入 `show_legend=True`。
  - 单文件图和多文件一图多线都应用该设置。
- `tests/test_main_origin.py`
  - 增加吸氢、放氢、TPD 三个类别都会向 Origin 传入 `show_legend=True` 的断言。
- `tests/test_origin.py`
  - 新增 `_apply_graph_format(show_legend=True)` 不删除图例且显式显示图例的回归测试。

验证结果：
- 新增/相关定点测试：`4 passed`
- Origin/主流程相关测试：`46 passed`
- 全量 pytest：`131 passed`
- 打包前确认没有运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 已用 PyInstaller 重新生成正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-09 21:21:26`
  - 文件大小：`62,724,914` 字节

## 21. 2026-07-10 Origin 图例名称改为数据源文件名

问题来源：
- 用户反馈三个画图模式保留图例后，图例中每条曲线名称仍显示为 Origin 默认的大写英文字母，不方便判断曲线对应的数据源。

修复内容：
- `origin_plotter.py`
  - 新增 `_apply_legend_labels()`，在 `show_legend=True` 时显式写入 `legend.text$`。
  - 多曲线图例使用每条 `OriginCurve.label`，即主流程传入的数据源文件名。
  - 单文件 `create_graph()` 新增 `legend_labels` 参数，允许主流程把数据源文件名传给 Origin 图例。
- `main.py`
  - 单文件导出 Origin 时，将 `_source_stem` 或样品名传入 `legend_labels`。
  - 多文件一图多线继续使用已传入的 `_source_stem` 作为每条曲线 label。
- `tests/test_origin.py`
  - 新增多曲线图例文本应包含 `file-a` / `file-b` 等源文件名的回归测试。
- `tests/test_main_origin.py`
  - 新增单文件吸氢/放氢路径会向 Origin 传入 `legend_labels=[源文件名]` 的断言。

验证结果：
- 定点测试：`2 passed`
- Origin/主流程相关测试：`47 passed`
- 全量 pytest：`132 passed`
- 打包前确认没有运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 已用 PyInstaller 重新生成正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-10 11:23:03`
  - 文件大小：`62,725,132` 字节

## 22. 2026-07-11 Origin 项目文件名百分号兼容修复

问题来源：
- 用户反馈软件生成的 `+10%Ni_Nb2O5fq_multi.opju` 用 Origin 打开时提示项目文件不存在，Origin 报错路径变成 `+10i_Nb205fq_multi.opju`。

定位结果：
- 实际目录中 `+10%Ni_Nb2O5fq_multi.opju` 已生成。
- Origin 打开项目路径时会把文件名中的 `%N` 等片段按 LabTalk 替换符号解析，导致路径被改写，进而报“项目文件不存在”。

修复内容：
- `origin_plotter.py`
  - 新增 `_origin_project_path()`，保存 `.opju` 前对 Origin 项目文件名做兼容处理。
  - 当 `.opju` 文件名包含 `%` 时，将 `%` 替换为 `pct`，例如 `+10%Ni_Nb2O5fq_multi.opju` 保存为 `+10pctNi_Nb2O5fq_multi.opju`。
  - 单曲线和多曲线 Origin 项目保存路径统一使用该函数。
- `tests/test_origin.py`
  - 新增回归测试，确认含 `%` 的输出名会保存为不含 `%` 的 Origin 安全文件名。

验证结果：
- 定点测试：`1 passed`
- Origin/主流程相关测试：`48 passed`
- 全量 pytest：`133 passed`
- 打包前确认没有运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 已用 PyInstaller 重新生成正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-11 23:35:43`
  - 文件大小：`62,724,715` 字节
## 23. 2026-07-12 吸氢/放氢短时数据拟合后补足到选定时间范围

需求来源：
- 用户要求吸氢、放氢类别在 UI 选定时间范围后，如果数据源实际时间范围小于选定范围，则拟合后按源数据时间间隔和 Boltzmann 拟合数据补足数据点。

实现内容：
- `origin_plotter.py`
  - `OriginGraphResult` 新增 `fitted_x_values` / `curve_fitted_x_values`，用于把拟合后实际绘图的 X 轴数据返回主流程。
  - `create_graph()` / `create_multi_curve_graph()` 新增 `extend_fit_to_x_axis` 参数；只有主流程显式传入时才启用，避免影响 TPD 温度轴。
  - 新增 `_extend_x_values_to_axis()`：读取源数据 X 轴正向间隔的中位数，若最后一个时间点小于 UI 选定截止时间，则按该间隔补点，并确保最后补到选定截止时间。
  - Boltzmann 拟合后若需要补点，使用 Origin 返回的 A1/A2/x0/dx 参数重新计算延长后全部 X 点的拟合 Y 值，再写回 Origin worksheet；单曲线和多曲线均使用补足后的拟合数据作图。
  - `_apply_boltzmann_fit()` 保留拟合参数表，同时返回结构化参数字典；新增 `_unpack_fit_result()` 兼容旧的两项测试 mock。
- `main.py`
  - 吸氢、放氢调用 Origin 作图时传入 `extend_fit_to_x_axis=True`；TPD 不启用。
  - `_do_origin_plot()` 保持原来的二元返回值，并把拟合后的 X 数据缓存在 `self._last_fitted_x_values`，供 Excel 回写使用，减少对既有调用点的影响。
  - `_do_write_excel()` 在存在拟合 X 数据时，把它随拟合参数和拟合 Y 一起传给 Excel writer。
- `excel_writer.py`
  - `append_fit_parameters_to_excel()` 新增可选 `fitted_x_values` / `fitted_x_header`。
  - 当存在补足后的拟合时间时，在拟合 Y 列前新增一列 `拟合时间(min)`，确保 Excel 中延长后的拟合 Y 有对应时间点。
- `tests/test_origin.py`
  - 新增单曲线短数据补足至选定时间范围的 Origin 回归测试。
  - 新增多曲线各自按自身时间间隔补足至选定时间范围的 Origin 回归测试。
- `tests/test_excel.py`
  - 新增拟合时间列写入 Excel 的回归测试。
- `tests/test_main_origin.py`
  - 新增主流程把延长后的拟合 X 数据转发给 Excel writer 的回归测试。

验证结果：
- 新增定点测试：`4 passed`
- Origin/Excel/主流程相关测试：`74 passed`
- 全量 pytest：`137 passed`
- 打包前确认未发现运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 未发现备用/backup exe 文件需要删除。
- 已用 PyInstaller 重新生成正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-12 01:20:16`
  - 文件大小：`62,728,495` 字节
## 24. 2026-07-12 零点窗口容量最大值按选定时间范围计算

需求来源：
- 用户反馈在零点窗口填入零点和样品质量后，显示的“当前最大吸氢量/放氢量”不应取完整数据最大值，而应取 UI 选定时间范围内的最大值。

实现内容：
- `preprocess.py`
  - `calculate_zero_point_capacity_preview()` 新增 `axis_data` / `axis_limit` / `axis_mode` 参数，可在计算容量预览后按轴范围过滤。
  - 对放氢使用 `axis_mode="relative_zero"`：按零点后真正进入放氢段附近的时间起点计算选定窗口，避免把选定时间外的后续大值计入“当前最大放氢量”。
  - 对吸氢使用 `axis_mode="relative_first"`：按当前数据起点后的选定时间窗口计算最大吸氢量。
  - `ZeroPointDialog` 新增专用容量预览数据源参数：`capacity_pressure_data`、`capacity_temp_data`、`capacity_reactor_data`、`capacity_axis_data`、`capacity_axis_limit`、`capacity_axis_mode`。窗口列表仍可显示截取后的预览数据，容量最大值则可按完整源数据和选定时间窗口重新计算。
- `main.py`
  - 吸氢/放氢导出时，在裁剪数据块前保存完整源 DataFrame 到 metadata，供零点窗口容量预览使用。
  - 调用 `ZeroPointDialog` 时传入 UI 选定的时间范围作为 `capacity_axis_limit`。
  - 放氢容量预览按零点后相对时间过滤；吸氢容量预览按首行后相对时间过滤。
- `tests/test_preprocess.py`
  - 新增放氢容量预览按零点后选定时间范围过滤的回归测试，确认范围外的后续大值不会进入最大值。
- `tests/test_main_origin.py`
  - 新增主流程把完整源数据和选定时间范围传入零点窗口容量预览的回归测试。

验证结果：
- 新增定点测试：`2 passed`
- 预处理/主流程/裁剪相关测试：`45 passed`
- 全量 pytest：`139 passed`
- 打包前确认未发现运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 未发现备用/backup exe 文件需要删除。
- 已用 PyInstaller 重新生成正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-12 03:51:33`
  - 文件大小：`62,728,999` 字节
## 25. 2026-07-12 跨午夜实验数据 Time_min 负数修复

问题来源：
- 用户反馈导出的 `活化3-75xq_multi.xlsx` 中 `活化3-125xq` sheet 出现负时间。
- 排查发现对应源文件 `活化3-125xq.txt` 的时间从 `22:00:18` 记录到次日 `0:37:45`，跨过午夜。

定位结果：
- 旧逻辑用 `当前 HH:MM:SS - 第一行 HH:MM:SS` 直接计算 `Time_min`。
- 当时间从 `23:59:55` 跳到 `0:00:05` 时，解析器把 `0:00:05` 当作同一天凌晨，导致 `Time_min` 变成约 `-1320 min`。
- `preprocess.apply_zero_point()` 在放氢零点裁剪后也会重新按 `Time` 计算 `Time_min`，同样存在跨午夜变负风险。

修复内容：
- `parser.py`
  - 新增 `elapsed_minutes_from_time_strings()`，按顺序解析 `HH:MM:SS`。
  - 若当前时间小于上一条时间，则自动累加一天，处理跨午夜记录。
  - `_parse_data_rows()` 改为使用该函数计算 `Time_min`。
- `preprocess.py`
  - `apply_zero_point()` 重新归零 `Time_min` 时复用 `elapsed_minutes_from_time_strings()`，避免零点裁剪后的跨午夜负时间。
- `tests/test_parser.py`
  - 新增跨午夜 TXT 解析测试：`23:59:50 -> 0:01:20` 应持续递增为正时间。
- `tests/test_preprocess.py`
  - 新增放氢零点裁剪后跨午夜重新归零测试，确认 `Time_min` 不再为负。

真实文件验证：
- 目标源文件：`C:\Users\1\Desktop\我造的史\实验记录与数据\实验室电脑拷来的\实验数据\zou\熔\zc63buy\ZC63-5H-10%Nb2O5-161mg\吸放氢\活化3-125xq.txt`
- 修复前导出 Excel 中 `活化3-125xq` sheet 第 1 列最小时间约为 `-1320.2167 min`。
- 修复后直接解析源文件：
  - 行数：`977`
  - 起始时间：`22:00:18`
  - 结束时间：`0:37:45`
  - `Time_min.min()`：`0.0`
  - `Time_min.max()`：`157.45`
  - 午夜附近 `23:59:55 -> 0:00:05` 连续递增为 `119.6167 -> 119.7833 min`。

验证结果：
- 新增定点测试：`2 passed`
- 解析/预处理/裁剪/主流程相关测试：`66 passed`
- 全量 pytest：`141 passed`
- 打包前确认未发现运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 未发现备用/backup exe 文件需要删除。
- 已用 PyInstaller 重新生成正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-12 17:18:15`
  - 文件大小：`62,729,930` 字节
## 26. 2026-07-13 新增“放氢活化能”Excel 计算与 Origin 作图类别

需求来源：
- 用户要求新增画图类别“放氢活化能”，直接选择 Excel 数据源进行计算和画图。
- 源 Excel 通常包含 2-5 个 sheet，每页两列：第一列为时间 `t(min)`，第二列为拟合后的放氢量。
- 选择 Excel 后需要读取 sheet 名，并要求用户为每一页填写对应温度。
- 计算结果不能写回源 Excel，而是在同目录另存为 `原文件名nihe.xlsx`。

实现内容：
- `activation_energy.py`
  - 新增放氢活化能专用处理模块。
  - 对每个 sheet 读取前两列数值数据，保留源数据不变，在原数据右侧空 3 列后写入 `ln(t)`、`α`、`ln(-ln(1-α))`。
  - `α = 放氢量 / 当前 sheet 放氢量最大值`。
  - 使用 `0.2 <= α <= 0.8` 的点做线性拟合，得到线性方程、残差平方和、`R^2`。
  - 计算并写入 `x = 1000/(T+273.15)`、`y = 截距/斜率`、温度。
  - 新增 `活化能汇总` sheet，汇总各页温度、x、y、斜率、截距、残差平方和和 `R^2`。
- `config.py`
  - `PLOT_CATEGORIES` 新增 `放氢活化能`，标记为 Excel 数据源类别。
- `main.py`
  - 新增 `_ACTIVATION_ENERGY_CATEGORY` 分支。
  - 画图类别切换到 `放氢活化能` 时，文件按钮切换为“选择Excel文件”，多 TXT 选择禁用，时间/温度范围控件隐藏。
  - 选择 Excel 后读取所有 sheet 名，弹出温度填写窗口，要求为每一页输入温度。
  - 预览区在该模式下显示 sheet 名和对应温度。
  - `导出 Excel` 仅生成 `nihe.xlsx`；`导出 Excel+Origin` 在生成 Excel 后继续创建同名 `.opju`。
  - 该类别不再要求输出目录、TXT 数据块或零点选择。
- `origin_plotter.py`
  - 新增 `create_activation_energy_graph()`，将每个 sheet 的 `ln(t)` / `ln(-ln(1-α))` 拟合数据导入 Origin。
  - 每页绘制散点及对应线性拟合线，并显示图例区分不同 sheet。
  - Origin 项目保存为 `原文件名nihe.opju`，导出后只释放 COM 控制，不关闭 Origin。
- `tests/test_activation_energy.py`
  - 新增活化能 Excel 写入、线性拟合、`α` 区间筛选回归测试。
- `tests/test_origin.py`
  - 新增活化能 Origin 作图数据导入和拟合线写入测试。
- `tests/test_main_origin.py`
  - 新增主流程测试：活化能导出不依赖 TXT 数据块/输出目录。
  - 新增后台导出测试：`nihe.xlsx` 生成后会把 sheet 拟合结果传给 Origin 作图。

验证结果：
- 新增/相关定点测试：`6 passed`
- 全量 pytest：`147 passed`
- 打包前确认未发现运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 未发现备用/backup exe 文件需要删除。
- 已用 PyInstaller 重新生成正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-13 04:54:30`
  - 文件大小：`62,744,030` 字节
## 27. 2026-07-13 “放氢活化能”UI 选择入口修正

问题来源：
- 用户反馈选择“放氢活化能”类别时，界面不应该再显示/选择时间范围。
- 用户要求在输入文件区域单独增加“选择Excel表格”按钮，而不是把原有 TXT 按钮临时改名。

实现内容：
- `main.py`
  - 输入文件区域新增独立按钮 `选择Excel表格`。
  - 点击 `选择Excel表格` 时自动切换画图类别到 `放氢活化能`，再打开 Excel 文件选择和各 sheet 温度填写流程。
  - `选择TXT文件` 和 `选择多个TXT文件` 恢复为只负责 TXT 数据，不再在活化能模式下代替 Excel 选择。
  - 画图类别为 `放氢活化能` 时，隐藏时间范围标签、时间范围单选按钮、TPD 截止温度单选按钮。
  - 活化能模式下禁用“选择多个TXT文件”，避免用户误把 TXT 多文件流程和 Excel 活化能流程混用。
- `tests/test_main_origin.py`
  - 新增 Excel 按钮自动切换到活化能类别的 UI 回归测试。
  - 新增活化能类别隐藏时间范围/截止温度控件的 UI 回归测试。

验证结果：
- 新增/相关定点测试：`4 passed`
- 全量 pytest：`149 passed`
- 打包前确认未发现运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 未发现备用/backup exe 文件需要删除。
- 已用 PyInstaller 重新生成正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-13 05:31:54`
  - 文件大小：`62,742,405` 字节
## 28. 2026-07-13 “放氢活化能”Origin 数据源图改为散点图

问题来源：
- 用户更正需求：活化能中 `ln(t)` 与 `ln(-ln(1-α))` 导入 Origin 后应绘制散点图，不应绘制点线图。

实现内容：
- `origin_plotter.py`
  - 新增 Origin 图类型常量：`_ORIGIN_PLOT_SCATTER = 201`、`_ORIGIN_PLOT_LINE = 200`。
  - `create_activation_energy_graph()` 中每个 sheet 的原始拟合区间点改为散点图。
  - 每个 sheet 的线性拟合结果仍以纯线图绘制。
  - 新增活化能专用样式函数，使同一 sheet 的散点和拟合线保持同色，但散点不再连线。
- `tests/test_origin.py`
  - 新增断言：活化能 Origin 图的数据绘制顺序必须为“散点、线、散点、线”，避免回退为点线图。

验证结果：
- 定点测试：`1 passed`
- 全量 pytest：`149 passed`
- 打包前确认未发现运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 未发现备用/backup exe 文件需要删除。
- 已用 PyInstaller 重新生成正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-13 05:58:21`
  - 文件大小：`62,743,851` 字节
## 29. 2026-07-13 修复“放氢活化能”Origin 图空白

问题来源：
- 用户反馈刚导出的活化能 Origin 项目打开后是空白图。

定位结果：
- Excel 计算结果和 Origin 项目文件本身均已生成，不是数据为空或文件未保存。
- 问题出在上一版为了满足“散点图”要求，直接通过 COM `DataPlots.Add(..., 201)` 创建散点、`DataPlots.Add(..., 200)` 创建线图。
- 在当前 Origin 2021 的 `DataPlots.Add` 路径下，这种直接使用纯散点/纯线 plot type 的方式不稳定，会生成看起来没有数据的空白图页。

修复内容：
- `origin_plotter.py`
  - 活化能图恢复使用已验证稳定的 Origin `202` line+symbol plot type 创建 plot。
  - 对原始拟合区间点，创建后立即设置 `set %C -w 0;`，隐藏连线，视觉上成为纯散点图。
  - 对线性拟合线，创建后立即设置 `set %C -z 0;`，隐藏符号，视觉上成为纯线图。
  - 保持同一 sheet 的散点和拟合线颜色一致。
- `tests/test_origin.py`
  - 更新活化能 Origin 回归测试：验证创建仍走稳定的 `202` plot type，同时断言散点隐藏连线、拟合线隐藏符号。

真实文件验证：
- 使用测试数据 `E:\AI-Work\HYDROGEN_EXE\tests\Nis-Ea.xlsx` 重新生成：
  - `E:\AI-Work\HYDROGEN_EXE\tests\Nis-Ea-debug-fixed.opju`
  - `E:\AI-Work\HYDROGEN_EXE\tests\Nis-Ea-debug-fixed.png`
- PNG 导出成功，文件大小 `47,782` 字节，像素检查确认非空白。

验证结果：
- 定点测试：`1 passed`
- 全量 pytest：`149 passed`
- 打包前曾发现正式 exe 正在运行，因此先构建到 `dist_pending`。
- 运行进程结束后已将 `dist_pending\HYDROGEN_EXE.exe` 覆盖到正式路径，并删除待覆盖 exe。
- 已更新正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-13 06:41:42`
  - 文件大小：`62,743,844` 字节
## 30. 2026-07-13 修复 Origin 额外空白窗口与导出后图页未激活

问题来源：
- 用户反馈导出后确实生成了有图的 `.opju`，但软件另外打开了一个完全空白的 Origin 窗口；真正画图的 Origin 页面没有停留在前台。

定位结果：
- 原连接逻辑先调用 `win32com.client.GetObject("Origin.ApplicationSI")` 尝试连接已运行 Origin。
- 在当前 Origin 2021/pywin32 环境下，这个调用会抛出“无效语法”COM 错误。
- 程序误判为没有可连接的 Origin，于是继续 `subprocess.Popen()` 新开 Origin，再 `Dispatch()`，导致额外空白窗口。

修复内容：
- `origin_plotter.py`
  - `OriginPlotter.__init__()` 改为先检查 Origin 安装路径，再优先使用 `win32com.client.Dispatch("Origin.ApplicationSI")` 连接/复用 COM 实例。
  - 只有 `Dispatch` 失败时才回退到 `subprocess.Popen()` 手动启动 Origin。
  - 新增 `_activate_origin_page()`：保存 `.opju` 后显式 `win -a <GraphName>` 并 `win -r`，确保留在前台的是刚创建的图页。
  - 单曲线、多曲线、放氢活化能三条 Origin 保存路径均调用图页激活逻辑。
- `tests/test_origin.py`
  - 新增回归测试：当 `Dispatch` 可用时，不应调用 `subprocess.Popen()`，避免额外空白 Origin。
  - 活化能图测试新增断言：保存后会激活创建的 Graph 页。

真实文件验证：
- 使用 `E:\AI-Work\HYDROGEN_EXE\tests\Nis-Ea.xlsx` 的复制件重新导出：
  - `E:\AI-Work\HYDROGEN_EXE\tests\Nis-Ea-dispatch-fixed.opju`
  - `E:\AI-Work\HYDROGEN_EXE\tests\Nis-Ea-dispatch-fixed.png`
- 导出前后 Origin 进程数均为 `1`，未新增空白 Origin 实例。
- 导出完成后当前激活页为 `Graph9`，即新生成的图页。
- PNG 从当前激活页导出成功，文件大小 `47,782` 字节。

验证结果：
- 定点测试：`2 passed`
- 全量 pytest：`150 passed`
- 打包前确认未发现运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 未发现 `dist_pending`、备用或 backup exe 残留。
- 已更新正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-13 06:54:37`
  - 文件大小：`62,743,038` 字节
## 31. 2026-07-13 修复 Origin 导出项目继承旧 Book/Graph 的问题

问题来源：
- 用户指出新生成的 Origin 项目会带着该文件之前生成的数据和曲线。
- 真实现象包括页名继续累加到 `Graph9`，而不是从 `Graph1` 开始。

定位结果：
- Origin 的 `.opju` 保存的是整个当前项目，不是只保存刚刚新增的一张图。
- 上一轮修复后程序会复用同一个 Origin COM 实例，但每次导出前没有新建空项目。
- 因此当前 Origin 项目中残留的旧 Book/Graph 会和本次导出的新图一起被保存。

修复内容：
- `origin_plotter.py`
  - 新增 `_start_fresh_origin_project()`。
  - `create_graph()`、`create_multi_curve_graph()`、`create_activation_energy_graph()` 在实际导入数据/作图前统一调用 `Origin.NewProject()`。
  - 每次导出都从干净 Origin 项目开始，保存的 `.opju` 只包含本次导出的数据和图。
- `tests/test_origin.py`
  - 活化能 Origin 作图测试新增断言：导出前必须调用 `NewProject()`。

真实文件验证：
- 使用 `E:\AI-Work\HYDROGEN_EXE\tests\Nis-Ea.xlsx` 的复制件重新导出：
  - `E:\AI-Work\HYDROGEN_EXE\tests\Nis-Ea-clean-project.opju`
  - `E:\AI-Work\HYDROGEN_EXE\tests\Nis-Ea-clean-project.png`
- 导出前后 Origin 进程数均为 `1`，没有额外空白实例。
- 导出完成后当前激活页为 `Graph1`，确认新项目从干净页开始。
- `.opju` 文件大小变为 `14,734` 字节，明显不再包含此前旧项目的大量残留页。
- PNG 从当前 `Graph1` 导出成功，文件大小 `47,782` 字节，像素检查确认非空白。

验证结果：
- 定点测试：`2 passed`
- 全量 pytest：`150 passed`
- 打包前确认未发现运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 未发现 `dist_pending`、备用或 backup exe 残留。
- 已更新正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-13 07:00:25`
  - 文件大小：`62,743,904` 字节
## 32. 2026-07-13 调整“放氢活化能”拟合线图坐标轴标题

需求来源：
- 用户要求放氢活化能中“三条拟合线”的 Origin 图坐标轴标题改为：
  - x 轴：加粗 `lnt`
  - y 轴：`ln(-ln(1-α))`

实现内容：
- `origin_plotter.py`
  - 活化能 Origin 图 x 轴标题由 `ln(t)` 改为加粗 `lnt`。
  - y 轴标题由 ASCII `ln(-ln(1-alpha))` 改为 `ln(-ln(1-α))`。
- `tests/test_origin.py`
  - 活化能 Origin 图测试新增轴标题命令断言，确认 x 轴为加粗 `lnt`，y 轴包含希腊字母 `α`。

真实文件验证：
- 使用 `E:\AI-Work\HYDROGEN_EXE\tests\Nis-Ea.xlsx` 的复制件重新导出：
  - `E:\AI-Work\HYDROGEN_EXE\tests\Nis-Ea-axis-label.opju`
  - `E:\AI-Work\HYDROGEN_EXE\tests\Nis-Ea-axis-label.png`
- 导出项目仍为干净项目，当前页为 `Graph1`。
- PNG 从当前图页导出成功，文件大小 `45,105` 字节，确认非空白。

验证结果：
- 定点测试：`1 passed`
- 全量 pytest：`150 passed`
- 打包前确认未发现运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 未发现 `dist_pending`、备用或 backup exe 残留。
- 已更新正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-13 07:21:46`
  - 文件大小：`62,744,557` 字节

## 33. 2026-07-13 调整“放氢活化能”图四边轴线与刻度样式

需求来源：
- 用户要求放氢活化能 Origin 图满足：
  - 上、下、左、右轴线都显示，粗细均为 3。
  - 下轴和左轴刻度向内。
  - 上轴和右轴不显示刻度。

实现内容：
- `origin_plotter.py`
  - 新增并调用活化能专用图格式函数 `_apply_activation_energy_graph_format()`。
  - 对活化能图发送 `layer.x.showAxes = 3`、`layer.y.showAxes = 3`，显示四边轴线。
  - 对 `layer.x`、`layer.x2`、`layer.y`、`layer.y2` 统一设置轴线粗细为 3。
  - 设置 `layer.x.ticks = 5`、`layer.y.ticks = 5`，使下轴和左轴刻度向内。
  - 设置 `layer.x2.ticks = 0`、`layer.y2.ticks = 0`，隐藏上轴和右轴刻度。
- `tests/test_origin.py`
  - 活化能 Origin 图测试新增四边轴线、轴线粗细和刻度显示状态断言。

验证结果：
- 编译检查：`python -m py_compile origin_plotter.py tests\test_origin.py` 通过。
- 定点测试：`tests/test_origin.py::TestOriginGraphCommands::test_create_activation_energy_graph_imports_points_and_fit_lines`，`1 passed`。
- 全量 pytest：`150 passed`。
- 打包前确认未发现运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 已重新生成正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-13 07:45:08`
  - 文件大小：`62,743,735` 字节
- 清理了空的 `E:\AI-Work\HYDROGEN_EXE\dist_pending` 目录；未删除旧 `build_pending` 构建缓存。

## 34. 2026-07-13 修复“放氢活化能”图 y 轴标题未加粗

问题来源：
- 用户发现放氢活化能 Origin 图中 x 轴标题已经加粗，但 y 轴标题 `ln(-ln(1-α))` 没有加粗。

原因：
- 上一版活化能图格式中，x 轴标题手写为 Origin 加粗语法 `\b(lnt)`。
- y 轴标题仍是普通字符串 `ln(-ln(1-α))`，没有经过 Origin 富文本加粗标记。

实现内容：
- `origin_plotter.py`
  - 活化能图的 x/y 轴标题统一改用 `_axis_title_markup()` 生成 Origin 标题标记。
  - y 轴标题现在会与 x 轴一样带字体和加粗标记。
- `tests/test_origin.py`
  - 活化能 Origin 图测试新增断言：x/y 两个轴标题命令都必须包含 `\b(` 加粗标记。

验证结果：
- 编译检查：`python -m py_compile origin_plotter.py tests\test_origin.py` 通过。
- 定点测试：`tests/test_origin.py::TestOriginGraphCommands::test_create_activation_energy_graph_imports_points_and_fit_lines`，`1 passed`。
- 全量 pytest：`150 passed`。
- 打包前确认未发现运行中的 `HYDROGEN_EXE.exe` 进程占用。
- 已重新生成正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-13 07:57:07`
  - 文件大小：`62,742,634` 字节

## 35. 2026-07-14 新增“循环性能”文件夹批处理类别

需求来源：
- 用户要求增加不画图的“循环性能”类别。
- 所选输入为一个文件夹，其中 `fN.txt` 表示第 N 次放氢，`xN.txt` 表示第 N 次吸氢。
- 每个文件独立选择零点和质量；循环性能使用完整数据，不选择时间范围、不拟合、不调用 Origin。
- 输出一个三页 Excel：放氢明细、吸氢明细、循环容量汇总及缺失文件列表。

设计与实现：
- 新增设计文档：
  - `docs/superpowers/specs/2026-07-14-cycle-performance-design.md`
  - 经过四轮独立规范审查后通过。
- 新增实施计划：
  - `docs/superpowers/plans/2026-07-14-cycle-performance-implementation.md`
- 新增 `cycle_performance.py`：
  - 只扫描所选文件夹顶层，大小写不敏感识别 `fN.txt`、`xN.txt`。
  - 循环编号限制为 1-10000，不允许前导零；命名错误或规范编号冲突会阻止导出。
  - 每个 TXT 自动选择达到过滤阈值且数据行数最多的数据块；并列时选择原文件中靠后的块。
  - 解析失败或没有达标数据块的文件计为缺失；选中块缺列、公式失败或零点后无有效数据会明确停止导出。
  - `fN` 复用现有放氢 LP 零点处理和“放氢”公式；`xN` 复用现有吸氢 HP 零点处理和“吸氢”公式。
  - 每个文件使用零点窗口中独立填写的质量，不进行 Boltzmann 拟合。
  - 专用 Excel writer 固定输出 `放氢`、`吸氢`、`循环汇总` 三页。
  - 明细页每次循环占 3 列：`第N次`、`时间(min)`、容量，循环之间空 1 列。
  - 汇总页输出 `循环次数`、`放氢量(wt%)`、`吸氢量(wt%)`、`缺失数据`；缺失侧容量留空，无缺失时写 `无`。
- `config.py`：
  - 在类别下拉框注册“循环性能”，输入源标记为文件夹。
- `main.py`：
  - 增加“选择循环文件夹”按钮。
  - 循环性能模式隐藏时间/温度范围，禁用 Excel+Origin 按钮，只允许导出 Excel。
  - 文件夹扫描在后台执行；扫描完成后进入 READY 状态，用户点击导出时再按循环顺序逐个选择零点和质量。
  - 增加扫描令牌，旧文件夹扫描晚返回时不会覆盖新扫描结果。
  - 离开循环性能类别会清除文件夹扫描快照，防止复用过期数据。
  - 循环导出后端不接收 Origin 标志，不进入通用 Excel、拟合或 Origin 调用链。
  - 主窗口宽度调整为 `980x640`，容纳新增输入按钮。
- `worker.py`：
  - 共享 Worker 改为线程安全队列派发。
  - 后台 `run()` 只写结果队列，不再从后台线程调用 `root.after()` 或其他 Tk API。
  - `start()` 在 GUI 主线程注册轮询，保持原有构造参数、回调签名和异常文本语义。
- 新增/更新测试：
  - `tests/test_cycle_performance.py`
  - `tests/test_worker.py`
  - `tests/test_main_origin.py`
  - 覆盖循环排序、缺失配对、非法编号、最长块选择、吸放氢公式、三页 Excel 精确布局、每文件质量、无 Origin 分流、旧扫描失效和 Tk 主线程回调。

验证结果：
- 循环/Worker/GUI 定点测试：`49 passed`。
- Python 编译检查通过：`main.py`、`cycle_performance.py`、`worker.py`、`config.py` 及相关测试文件。
- 全量 pytest：`171 passed`。
- 打包前确认没有运行中的 `HYDROGEN_EXE.exe`。
- PyInstaller 构建成功，未发现 `cycle_performance` 缺失模块警告。
- 已覆盖正式 exe：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-14 13:22:41`
  - 文件大小：`62,760,097` 字节
- `dist` 中只有正式 `HYDROGEN_EXE.exe`，未发现备用或 backup exe。
- 启动冒烟检查通过：新 exe 进程正常响应；检查后已关闭本次测试启动的进程。

## 36. 2026-07-14 循环文件名支持可选连字符

需求来源：
- 用户要求循环性能类别同时支持两种文件名格式：
  - `f1.txt` 与 `f-1.txt` 均表示第一次放氢。
  - `x1.txt` 与 `x-1.txt` 均表示第一次吸氢。
- 用户确认同一文件夹若同时存在两种格式的同类同编号文件，应视为重复冲突并阻止导出。

实现内容：
- `cycle_performance.py`
  - 循环文件识别正则由 `^([fx])(\d+)\.txt$` 扩展为 `^([fx])-?(\d+)\.txt$`。
  - 连字符不参与规范键，因此 `f1`/`f-1`、`x1`/`x-1` 分别映射到同一循环编号。
  - 两种格式同时存在时继续使用既有规范键冲突机制，列出冲突文件并阻止导出。
  - `f-01.txt`、`x-0.txt` 等前导零或零编号仍作为命名错误拒绝。
  - 缺失列表继续使用无连字符统一名称，例如 `f1.txt`、`x1.txt`。
- `main.py`
  - 循环零点窗口标题改为显示实际源文件名；选择 `f-1.txt` 时不会显示成 `f1.txt`。
- `tests/test_cycle_performance.py`
  - 新增带连字符吸放氢文件识别和排序测试。
  - 新增带/不带连字符同编号冲突测试。
  - 新增 `f-01.txt`、`x-0.txt` 非法命名测试。
- `tests/test_main_origin.py`
  - 更新循环零点窗口测试，确认显示实际文件名 `f-1.txt`、`x-1.txt`。
- 设计与实施文档：
  - 更新 `docs/superpowers/specs/2026-07-14-cycle-performance-design.md`。
  - 更新 `docs/superpowers/plans/2026-07-14-cycle-performance-implementation.md`。
  - 连字符增量规范经独立审查通过。

验证结果：
- 增量测试：`4 passed`。
- 循环性能与 GUI 定点测试：`48 passed`。
- Python 编译检查通过。
- 全量 pytest：`174 passed`。
- 正式 exe 已覆盖：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-14 13:39:58`
  - 文件大小：`62,760,631` 字节
- 覆盖前后 SHA-256 一致：`E1B971D25F1692810E116819EBF52DA3F01A732BBFF6B3156DEC59BD0F7E07A0`。
- 已删除 `dist_pending` 中的待发布副本和空目录，没有保留备用 exe。
- 正式 exe 启动冒烟检查通过，PyInstaller 父/子进程均正常响应；检查后已关闭本次测试启动的进程。

## 37. 2026-07-14 零点选择增加“返回上一数据”

需求来源：
- 用户要求在每次连续零点选择时增加返回上一数据功能，避免长周期循环中某次输错后只能从头重输。
- 适用于循环性能、多 TXT 吸氢、多 TXT 放氢和多 TXT TPD。

设计与实现：
- 新增设计文档：
  - `docs/superpowers/specs/2026-07-14-zero-point-back-navigation-design.md`
  - 经两轮独立审查通过。
- 新增实施计划：
  - `docs/superpowers/plans/2026-07-14-zero-point-back-navigation-implementation.md`
- `preprocess.py`：
  - `ZeroPointDialog` 增加“返回上一数据”按钮。
  - 第一项禁用，后续项启用。
  - 增加 `result_action`：`confirm`、`back`、`skip`。
  - 返回时不校验内容，原样保存零点和质量草稿；支持空白、非法文本和 `0` 的无损恢复。
  - 重新打开数据时优先恢复草稿，其次恢复已确认值，最后使用建议值/基准质量。
- `main.py`：
  - 新增共享 `_run_zero_point_sequence()` 状态机，支持索引回退、连续返回和草稿恢复。
  - 循环性能：返回可修改此前 `fN/xN`，skip/Escape/关闭窗口仍取消整个导出并且不创建 Worker。
  - 普通吸氢/放氢/TPD：按 TXT 数据源去重后进行零点选择；返回后同源多个数据块同步使用修正质量。
  - 普通流程 skip 保持继续下一项，并清除当前源的确认值、草稿和所有旧质量覆盖。
  - 兼容没有 `result_action` 或 `mass_value` 的旧测试替身。
  - 所有零点对话框和 `wait_window` 仍在 Tk 主线程执行，状态机成功结束后才启动后台导出 Worker。
- 测试更新：
  - `tests/test_preprocess.py`
  - `tests/test_main_origin.py`
  - 覆盖动作字段、原始文本草稿、循环回退、普通多块同源去重、返回后 skip 清理和循环取消不启动 Worker。

验证结果：
- 目标测试：`65 passed`。
- Python 编译检查通过。
- 全量 pytest：`180 passed`。
- PyInstaller 构建成功，正式 exe 已覆盖：
  - `E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`
  - 文件时间：`2026-07-14 20:11:03`
  - 文件大小：`62,761,968` 字节
- 启动冒烟检查通过，父/子进程均正常响应；检查后已关闭测试进程。

## 38. 2026-07-20 保守缩减 EXE 体积

需求来源：
- 在不改变数据处理、GUI、Excel、Origin 或拟合功能的前提下，减小单文件 `HYDROGEN_EXE.exe` 的体积，并保持可在另一台 Windows x64 电脑直接运行。

定位结果：
- 原正式 exe 为 `62,761,968` 字节（约 `59.85 MiB`）。
- PyInstaller 归档包含完整 Pillow 图像编解码组件（含 AVIF/WebP）、lxml、cryptography、pydantic、fsspec、aiohttp、Google/HTTP 客户端等不参与软件工作流的可选依赖链。
- 软件仅处理本地 TXT/XLSX 数据与 Origin COM；不使用 Excel 图片、远程文件系统、网络请求、云认证、TLS、终端富文本或数据校验框架。

实现内容：
- `hydrogen_exe.spec`
  - 保留 `pandas`、`numpy`、`openpyxl`、Tk、`pythoncom`、`pywintypes`、`win32com` 及 Origin COM 所需内容。
  - 在 `excludes` 中加入 Pillow、lxml、fsspec、aiohttp、Google、requests/urllib3、cryptography/cffi、pydantic、终端展示等未使用依赖。
  - 未启用新的 UPX 策略，保持既有打包行为。

验证结果：
- 在阻止上述候选依赖导入的环境中，核心模块加载、TXT 解析、放氢公式计算、Excel 写入和回读均通过；确认 openpyxl 的标准库回退可用。
- 全量 pytest：`180 passed`。
- 候选 exe 的递归归档检查确认：被排除的依赖不存在；`pandas`、`numpy`、`openpyxl`、`tkinter`、`pythoncom`、`pywintypes`、`win32com` 均仍在包内。
- 清除 `PYTHONHOME` 与 `PYTHONPATH` 后，候选 exe 仍能启动，PyInstaller 父/子进程正常，主窗口标题为 `HYDROGEN_EXE - 储氢实验数据处理`；测试进程随后已关闭。
- 正式 exe 已覆盖并通过 SHA-256 核验：
  - 旧 SHA-256：`8F014464543B46BB5B74EB599403DD86E0C903250D608619464172163854422E`
  - 新 SHA-256：`1C13691C9DAB3C59313B6F5E2F3802085F03E5DF73C5BAF007F29AA9CE09328A`
  - 新文件大小：`37,970,981` 字节（约 `36.21 MiB`）
  - 减少：`24,790,987` 字节，约 `39.5%`。
- EXE 不依赖目标电脑的 Python；Origin 导出功能仍要求目标电脑已安装兼容的 Origin 和 COM 组件。

发布状态：
- 正式文件：`E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe`。
- `dist_pending\HYDROGEN_EXE.exe` 中仍保留一份与正式版哈希相同的候选副本；终端安全层拒绝本次自动删除命令，未绕过该限制。

## 39. 2026-08-01 新增“PCT/Van't Hoff”类别（对标储氢数据工作台 PCT 工作流）

需求来源：
- 用户要求学习课题组“Hydrogen Data Workbench”安装目录（C:\Users\1\AppData\Local\Programs\Hydrogen Data Workbench）的用户手册与模块设计，并把学习成果用回到本工程。学习结论中 PCT / Van't Hoff 是本工程缺失且可由纯后端验证的工作流。

设计：
- 新增设计文档：docs/superpowers/specs/2026-08-01-pct-vanthoff-design.md。
- config.py 新增 SMALL_RESERVOIR_ML=75.1、LARGE_RESERVOIR_ML=872.7、GAS_CONSTANT_J_MOL_K=8.314，并注册“PCT/Van't Hoff”类别（source=folder）。
- 新增 pct_vanthoff.py：
  - scan_pct_folder()：兼容“温度优先（样品/300℃/REH/…）”与“方向优先（样品/REH/300℃/…）”两种布局；方向名兼容 REH/ABS/吸氢/再氢化、DEH/FQ/放氢/脱氢；根文件夹唯一“质量mg”自动识别样品质量。
  - 同一温度/方向的多台阶 TXT 拼接，按气体定律累计容量（REH 用 HP_bar 压降 + 75.1 mL，DEH 用 LP_bar 升压 + 13.1 mL）。
  - suggest_peq()：从压力平台给出 Peq 建议与平台半宽；Peq 必须由用户逐项确认。
  - fit_vanthoff()/run_pct_vanthoff()：同一方向至少 2 个有效 Peq 才拟合 ln(Peq)=slope*1000/T+intercept，计算 ΔH、ΔS、R²；点数不足不计算并警告。
  - write_pct_vanthoff_excel()：每个温度/方向一个容量 sheet + “Peq与Van't Hoff”汇总 sheet。
- main.py：
  - 新增“选择PCT文件夹”按钮与类别分支；后台扫描沿用 Worker + 令牌模式，防止旧扫描覆盖新结果。
  - 新增 Peq 确认对话框（逐项核对/修改建议值，非正数拒绝）；导出沿用 READY/EXPORTING 状态机。
  - PCT 类别不进行 Boltzmann 拟合、不调用 Origin。

验证：
- 新增 tests/test_pct_vanthoff.py（10 个用例）：类别注册、两种布局扫描、质量识别、容量累计、平台 Peq 建议、Van't Hoff 热力学一致性与最少点数、Excel 结构、非法质量拒绝。
- 冒烟测试：直接用“储氢数据工作台”安装目录自带 PCT 示例数据（PCT示例样品-150mg，280/300/320℃，REH/DEH）扫描并导出成功；Peq 建议与示例台阶平台一致。
- 全量 pytest：190 passed（此前 180 passed）。
- exe 是否重新打包：否（本次未重新打包）。

## 40. 2026-08-01 工作台化 UI + 补齐科学工作流与工程支撑层（对标储氢数据工作台）

需求来源：
- 用户要求把上一轮学习成果全部落地：等温吸/放氢动力学（JMAK-Arrhenius、Sharp-Jones 模型判定）、Kissinger 活化能、运行批次 + metadata 审计、JSON 导入格式配置、工作区 .hdw 归档，并重做 UI 为好看的数据管理界面。

新增模块：
- kissinger.py：Kissinger 拟合（ln(β/Tp²) vs 1000/Tp），至少 3 组、β 不重复，输出 Ea/指前因子/R²/Excel。
- isothermal_kinetics.py：JMAK（n、lnk、R²）、Arrhenius（Ea、lnA）、Sharp-Jones 15 模型线性度判定；各温度最优模型一致或强制指定共同模型时才计算 Ea；输出三 sheet Excel。
- run_storage.py：runs/<时间戳>/raw|processed|preview|origin/metadata.json；源文件 SHA-256、参数与输出记录，原子 JSON 写回。
- import_profiles.py：JSON TXT 列映射配置（time/室温/LP/HP/反应器），parser.parse_txt 增加可选 profile 参数（向后兼容）。
- workspace.py：新建/打开工作区、conditions.json 数据树、.hdw 归档导出/校验/导入（接管/安全接续/独立副本三模式 + lineage）。
- main.py：三栏工作台 UI（顶部工具条 + 左侧数据树 + 中间工作流 + 右侧结果区 + 状态栏），自绘浅色/深色主题（无新增依赖）；工作区管理对话框、全局配置（设备参数/格式管理）、环境检测；新增“Kissinger活化能”“等温动力学”两个工作流类别；导出后自动写入运行批次并刷新结果面板。
- config.py：注册两个新类别（Kissinger活化能 source=txt，等温动力学 source=excel）。

验证：
- 新增测试 34 个：tests/test_kissinger.py、test_isothermal_kinetics.py、test_run_storage.py、test_import_profiles.py、test_workspace.py。
- 全量 pytest：225 passed（上一轮 190）。
- 真实 UI 冒烟通过（窗口构建、主题切换、工作区/条件树、新类别切换、格式下拉）。
- 端到端冒烟通过（Kissinger Excel、等温动力学三 sheet Excel、运行批次 metadata status=completed）。
- 设计文档：docs/superpowers/specs/2026-08-01-workbench-workflows-ui-design.md。
- exe 是否重新打包：否（本次未重新打包）。

## 41. 2026-08-01 重新打包 EXE（含工作台 UI 与全部新工作流）

- 需求：用户询问新 exe 位置，上一轮（第 40 节）标注"未重新打包"，本轮完成正式打包。
- 构建：`python -m PyInstaller --noconfirm hydrogen_exe.spec`，PyInstaller 6.21.0；构建前确认无运行中的 HYDROGEN_EXE 进程。
- 产物：E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe
  - 文件时间：2026-08-01 22:42:54
  - 文件大小：35,029,001 字节（约 33.4 MiB）
  - SHA-256：F2245F7D35E5E779BECC7125C68093176FAD359AA3522D313908AE5121E58FFD
- 启动冒烟：新 exe 启动后主窗口标题为 `HYDROGEN_EXE · 储氢数据工作台`，主/子进程 Responding=True；验证后已关闭测试进程。

## 42. 2026-08-02 UI 重做（对标储氢数据工作台视觉语言）+ 设备参数可编辑 + 深色模式修复

需求来源：
- 用户反馈：现有 UI 瑕疵多、设备参数不能编辑、深色模式基本不可用；要求学习师兄软件的 UI 做法。

学习结论（来自安装包 app_style 反汇编）：
- 师兄软件为 PySide6 + 全局 QSS：浅色 #F5F5F7/#FBFBFD、深色 #1C1D20→#3B3D44 层次背景；强调色 #0A84FF（Primary 按钮白字加粗）；状态色 success #248A3D/#32D74B、warning #B7791F/#FFD60A、danger #D70015/#FF453A；主字体 Microsoft YaHei UI 13px，标题 17/21px 600；控件圆角 8-12px、Padding 7px 10px；顶部设置栏 + 底部边框、左侧导航 + 右边框、卡片式工作区。

实现：
- main.py 主题系统重写（_apply_theme）：
  - 完整深浅双主题调色板，显式配置 TButton/Primary/Ghost/Danger、TEntry/TSpinbox/TCombobox、TCheckbutton/TRadiobutton、Treeview 与 Heading、Notebook Tab、Scrollbar、LabelFrame 卡片等所有状态颜色；深色下所有正文对比度 ≥11.5:1，浅色 ≥4.5:1（Primary 按钮为加粗大号文字 3.65 ≥ 3:1）。
  - 顶部栏改为中性底色 + 底部细分隔线（对齐 TopSettingsBar）；主操作按钮用 Primary/Ghost 样式。
  - 输入区拆为两行（按钮行 + 质量/编码/格式行），时间范围与 TPD 截止温度由 6 个单选按钮改为紧凑下拉框（var 语义不变）。
- 设备参数可编辑：
  - config.py 新增 device_config_path/load_device_config/save_device_config/device_formula_params；容量公式改为 {LP_VOL_ML}/{SMALL_VOL_ML}/{LARGE_VOL_ML} 占位符；FormulaEngine.apply 自动从当前设备配置填充（未传时兜底默认值，向后兼容）。
  - preprocess（零点容量预览）、cycle_performance、pct_vanthoff、kissinger、isothermal_kinetics 均改为读取运行时设备配置（体积与气体常数）。
  - 全局配置对话框"设备参数"页改为可编辑并保存到 %APPDATA%\HYDROGEN_EXE\device_config.json，保存后立即生效、无需重启。

验证：
- 新增 tests/test_device_config.py（6 个用例）：保存/加载、默认值、非法值拒绝、公式占位符、PCT 容量随体积变化。
- 更新 tests/test_main_origin.py 两处 params 断言（现包含体积占位符）。
- 全量 pytest：231 passed（上一轮 225）。
- 双主题程序化对比度校验全部达标；浅/深主题截图保存于 visualizations/2026/08/01/019fbd92-*/hydrogen_exe_light_v2.png 与 hydrogen_exe_dark_v2.png。
- 重新打包并启动冒烟通过。
- exe 是否重新打包：是。
  - 路径：E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe
  - 文件时间：2026-08-02 01:50:55；大小：35,033,974 字节
  - SHA-256：846A8614FA63C30116703CB51CB42629720FCBB83B68AEF76DF7FAF35FA4DDD7

## 43. 2026-08-02 修复默认布局：中间栏选项框截断 + 右侧页签不随宽度变化

需求来源：
- 用户反馈：直接打开时中间栏上方选项框显示不全；最右栏上方三个选项框不随下方框变化大小。

定位（读取真实 UI 几何参数）：
- 默认初始布局把中间栏只分到约 509px，而输入按钮行需要约 602px（“选择Excel表格”被裁掉）、参数行约 535px（过滤阈值框被裁掉）、输出行约 528px（文件名输入框被压扁）。
- ttk.Panedwindow 的初始 sash 依赖窗口映射时序，未映射时一次性 after(120) 初始化会错过，且后续布局可能重置 sash。
- 右栏 ttk.Notebook 页签宽度固定，不随内容区宽度变化。

修复：
- main.py：
  - 初始布局改为 sash 看门狗：`_apply_sash_positions()` + `_sash_watchdog()`，每 400ms 检查 sash 是否塌缩（<100）并纠正，最长约 16 秒，直到布局稳定；默认 sash0=170、右栏约 24% 宽度。
  - 中间栏按钮文案缩短（选择TXT/多TXT/循环文件夹/PCT文件夹/Excel表格），参数行“过滤阈值”移至第二行，输出行 label 与输入框缩短；左右栏请求宽度减小（左树 150、运行记录列收窄），给中间栏留出约 800px。
  - 右栏 Notebook 替换为自定义等宽页签按钮（结果摘要/运行记录/输出位置，grid 三列 weight=1 均分）+ 内容面板切换 `_show_result_tab()`；摘要改为自动换行只读 Text；页签与内容随右栏宽度同步缩放。
  - 左栏“+体系/+样品/+项目/+条件”改为 2×2 grid，重命名/删除另起一行。

验证：
- 几何诊断：默认 1280×780 下 sash=170/973，左/中/右=170/797/289，中间栏无任何 CLIP；右栏页签按钮 90/90/89 均分，窗口缩到 1000 后自动变为 63/63/63。
- 全量 pytest：231 passed（与上轮一致）。
- 深浅主题截图更新：visualizations/2026/08/01/019fbd92-*/hydrogen_exe_light_v3.png 与 hydrogen_exe_dark_v3.png。
- 重新打包并启动冒烟通过（主窗口标题正常，主/子进程响应）。
- exe 是否重新打包：是。
  - 路径：E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe
  - 文件时间：2026-08-02 02:06:09；大小：35,036,953 字节
  - SHA-256：B1A12AB22F2118EF96F7A2ECE8BB0FD7DAD19660689A8CF375010452A8A749FE

## 44. 2026-08-02 输入按钮等间距布局 + UI 参数监视脚本

需求来源：
- 用户要求：中间栏上方五个按钮保持大小不变、等间距，间距随中间栏大小变化；左右栏尺寸需要手动调整，先提供 UI 参数监视脚本供读取。

实现：
- main.py 输入文件按钮行改为 5 列等权重 grid（frm_file 列 weight=1 + 每列 weight=1），按钮在各列居中、保持自然宽度，列间空隙随中间栏宽度伸缩。
- 新增 tools/ui_inspector.py：运行主窗口，每秒把窗口尺寸、sash 位置、三栏宽度、五个输入按钮与右栏页签按钮的几何参数（含相邻间距）、以及所有 CLIP/SQUISH 问题写入 E:\AI-Work\HYDROGEN_EXE\ui_inspector.json，并在控制台打印摘要；用于用户手动调整后供脚本读取。

验证：
- 默认 1280×780：五个按钮宽 114px 不变，间距 40/40/40/40px 相等（首按钮 x=20，整体居中）；中间栏 797px。
- 全量 pytest：231 passed。
- 重新打包并启动冒烟通过。
- exe 是否重新打包：是。
  - 路径：E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe
  - 文件时间：2026-08-02 02:12:19；大小：35,037,587 字节
  - SHA-256：EA9EA1374DAB9E0F1F91E40E79C82014A6AACB36CAF6B768D22FF3083B129CB4

## 45. 2026-08-02 布局等比缩放：按钮固定、三栏随窗口比例变化

需求来源：
- 用户手动调整好 UI 后要求：以后窗口无论放大缩小，按钮大小保持不变，其它面板等比例缩放。

实现：
- main.py 布局改为比例基准模型：
  - 默认 sash 比例取自用户调整值（窗口 1280 时左 289px、右 311px，即 ratios=[0.226, 0.243]）。
  - `_layout_watchdog`（400ms 轮询）：初始化阶段反复应用基准并用读回验证，真正生效才标记完成，避免首次布局重置被误判为用户拖动；窗口缩放时按比例重设 sash（按钮固定、面板/间距等比）；用户拖动分隔条后自动把当前位置锚定为新比例，后续缩放遵循新比例。
  - 输入按钮保持自然宽度（114px）不变，五列等权 grid 居中，间距随中间栏宽度伸缩。

验证：
- 默认 1280：sash=289/969，按钮宽 114×5，间距约 16px。
- 放大到 1600：sash=361/1212（严格按比例），按钮仍 114，间距 50px。
- 模拟拖动 sash=400/1400：比例自动更新为 [0.25, 0.125]；再缩放到 1400 时 sash=350/1120 遵循新比例。
- 全量 pytest：231 passed。
- 重新打包并启动冒烟通过。
- exe 是否重新打包：是。
  - 路径：E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe
  - 文件时间：2026-08-02 02:22:26；大小：35,038,286 字节
  - SHA-256：F0109EFA9A3342523E76B7EFF5C71AB92294B2A5DAE7544740C81DB133273AA8

## 46. 2026-08-02 输出行文件名输入框：加宽 1.5 倍并靠右

需求来源：
- 用户反馈中间栏下方文件名输入框太靠左、宽度偏小。

实现：
- main.py 输出行：文件名输入框宽度由 14 改为 21（约 1.5 倍），并将“文件名:”标签与输入框移至该行右侧（pack side=right，输入框贴右）。

验证：
- 实测输出行宽 658px 时输入框宽 163px、距右边缘 5px。
- 相关回归 tests/test_main_origin.py + tests/test_worker.py：43 passed。
- 重新打包并启动冒烟通过。
- exe 是否重新打包：是。
  - 路径：E:\AI-Work\HYDROGEN_EXE\dist\HYDROGEN_EXE.exe
  - 文件时间：2026-08-02 02:28:07；大小：35,036,494 字节
  - SHA-256：6D36EE3CBD38928B576A507CB3706E9F9890FFEF9448F84BD50AB915706536A9

## 47. 2026-08-24 审查《HYDROGEN_EXE_优化意见.md》并落实低风险工程改进

审查结论：报告总体方向合理，但部分建议不应直接执行。

采纳：
- 保留现有 tkinter + Origin 业务架构，不进行一次性 `main.py` 大拆分。
- 增加 `pytest.ini`，固定测试目录、统一报告参数，并登记 `origin`/`slow` 标记；未来真实 Origin COM 测试可单独标记，当前 mock 测试继续正常运行。
- 增加 `.github/workflows/tests.yml`，在 Windows runner 上安装依赖并执行 `pytest -q -m "not origin"`，建立干净环境的 headless 测试基线。
- `worker.py` 的日志优先写入 Windows 用户 `%APPDATA%\\HYDROGEN_EXE`，目录不可写时回退到系统临时目录，并避免重复添加日志 handler。
- `main.py` 在导出请求、Excel/Origin worker 开始与结束、GUI 错误处记录关键参数和输出路径，便于定位实验室机器上的问题。
- `requirements.txt` 与 `requirements-dev.txt` 增加兼容上界，避免未来主版本升级造成未经验证的破坏性变化。
- `installer.nsi` 的 NSIS 输出文件改为相对路径 `dist\\HYDROGEN_EXE_Setup.exe`，去除开发者机器绝对路径。
- 取消忽略固定开发汇总文件，使后续版本控制可以保留开发记录。

不采纳及原因：
- 不引入 matplotlib/Plotly，也不补 PNG/PDF/EPS 导出：用户已明确当前不需要 PNG 导出，且会增加 EXE 体积和跨机器依赖。
- 暂不拆分 `main.py`：属于较大重构，需按面板和控制器分阶段进行，不能与本轮工程修正混合实施。
- 暂不实现 Origin 无安装降级绘图：当前用户流程依赖已安装 Origin，新增绘图库会改变打包体积和图形格式，需单独确认验收标准。
- 暂不引入 pip-tools/完整锁文件：当前先用上界约束控制兼容范围，避免把 Windows/Origin 依赖锁死到单台开发机。
- 暂不修改中文 UI 国际化、布局 watchdog 和根目录工具文件归档：这些属于后续维护性工作，不影响当前功能正确性。

修改文件：
- `worker.py`
- `main.py`
- `tests/test_worker.py`
- `requirements.txt`
- `requirements-dev.txt`
- `README.md`
- `pytest.ini`
- `.github/workflows/tests.yml`
- `tests/fixtures/sample_data.txt`
- `installer.nsi`
- `.gitignore`

验证：
- 修改前基线：`231 passed in 73.54s`。
- 修改后：`232 passed in 69.97s`；`pytest -m "not origin"` 同样 `232 passed`；相关测试 `44 passed`；`compileall` 与 `git diff --check` 通过。
- 后续补充：将 parser/filter 的实验文件依赖改为仓库内合成 fixture `tests/fixtures/sample_data.txt`，全量测试复核为 `232 passed in 70.07s`，不再依赖被忽略的根目录实验 TXT。
- 未重建 EXE，因为本轮未改变业务算法、Origin 绘图命令或打包运行时资源；修改的是日志、测试、依赖约束、CI 和 NSIS 产物路径。
- Notion：第 47 节已按约 800 字符分 2 批追加，两个请求均返回成功；当前可用回读接口只返回页面元数据，未返回完整 Markdown，因此不把回读结果当作正文校验。

## 48. 2026-08-24 分批重构第一批：提取输入区视图

目标：开始拆分 `main.py`，每批先备份、再修改、再验证；本批不改变 UI 结构、业务逻辑或导出流程。

备份：
- 编辑前备份目录：`E:\AI-Work\HYDROGEN_EXE\backups\20260824_120024_batch01_before_input_view`
- 备份包含当前 Python 源码、测试目录、工程配置、开发汇总、CI 配置和 README。

实现：
- 新增 `views/__init__.py` 和 `views/input_panel.py`。
- 修改 `main.py`、`.gitignore`。
- 将输入文件按钮、质量、编码、格式、工作流、时间/温度范围、过滤阈值控件从 `main.py` 提取到 `build_input_panel()`。
- 继续由 `HydrogenApp` 持有原有 widget 和 `StringVar` 属性，回调名称和业务状态保持不变，作为后续分批迁移的兼容边界。
- `main.py` 的 `_build_center_panel()` 只调用输入区视图构建函数，再继续创建预览、输出和操作区域。

验证：
- 相关回归测试：`53 passed`。
- 全量 pytest：`232 passed in 69.94s`。
- `compileall`、`git diff --check` 通过。
- GUI 冒烟：启动 `main.py` 后进程保持运行 3 秒，确认窗口主程序可启动；随后只关闭本次测试进程。
- 未重建 EXE；本批只改变 Python 模块组织，没有改变业务算法或 Origin 命令。
- 本批完成后暂停，等待下一批验收。

## 49. 2026-08-24 分批重构第二批：提取数据块预览区

目标：只迁移中间栏的数据块预览控件构造，继续保持刷新、模式切换和业务状态由 `HydrogenApp` 管理。

备份：
- 编辑前备份目录：`E:\AI-Work\HYDROGEN_EXE\backups\20260824_132124_batch02_before_preview_view`
- 为第一、第二批备份生成 `SHA256SUMS.txt`；第二批清单中的 114 个文件已逐项重新计算 SHA-256 并验证一致。

实现：
- 新增 `views/preview_panel.py`，提供 `build_preview_panel()`。
- 将数据块预览 Treeview、三列标题与宽度、垂直滚动条和勾选项容器从 `main.py` 提取到独立视图模块。
- `HydrogenApp` 继续持有同名 `tree`、`chk_frame` 属性；`_set_preview_mode()`、`_refresh_preview()` 及各工作流刷新方法保持原位，不改变行为。
- 新增 `tests/test_preview_panel.py`，在 headless 环境验证控件契约、滚动条绑定和布局参数。
- `main.py` 本批由 3712 行降至 3692 行。

验证：
- 相关回归测试：`45 passed`。
- 全量 pytest：`233 passed in 69.72s`。
- `compileall`、`git diff --check` 通过。
- 实际 Tk 构造检查通过：预览列、列宽、勾选容器、质量与时间范围默认值保持正确。
- 未重建 EXE；本批只改变视图构造代码的位置，不改变业务算法、线程模型或 Origin 命令。
- 本批完成后暂停，等待第三批验收。

## 50. 2026-08-24 分批重构第三批：提取输出与导出操作区

目标：迁移输出目录、文件名、导出按钮、Origin 状态和日志按钮的控件构造，不改变导出状态机或回调实现。

备份：
- 编辑前备份目录：`E:\AI-Work\HYDROGEN_EXE\backups\20260824_132602_batch03_before_output_view`
- 备份清单包含 119 个文件，已逐项重新计算 SHA-256 并验证一致。

实现：
- 新增 `views/output_panel.py`，提供 `build_output_panel()`。
- 将输出目录选择、输出路径显示、文件名输入框、Excel/Origin 导出按钮、Origin 状态文本和查看日志按钮从 `main.py` 提取到独立视图模块。
- `HydrogenApp` 继续持有 `var_outdir`、`var_output_name`、`btn_excel`、`btn_origin`、`var_origin_status`，所有业务方法和状态切换逻辑保持原位。
- 新增 `tests/test_output_panel.py`，在 headless 环境验证变量、按钮回调、默认禁用状态、样式和布局参数。
- `main.py` 本批由 3692 行降至 3668 行。

验证：
- 相关回归测试：`46 passed`。
- 全量 pytest：`234 passed in 69.78s`。
- `compileall`、`git diff --check` 通过。
- 实际 Tk 构造检查通过：输出变量默认值、Origin 状态、按钮文案和默认禁用状态均保持正确。
- 未重建 EXE；本批只改变视图构造代码的位置，不改变业务算法、线程模型或 Origin 命令。
- 本批完成后暂停，等待第四批验收。

## 51. 2026-08-24 分批重构第四批：提取右侧结果区

目标：迁移右侧结果摘要、运行记录和输出位置页的控件构造，保留页签切换、数据刷新和目录操作方法。

备份：
- 编辑前备份目录：`E:\AI-Work\HYDROGEN_EXE\backups\20260824_133343_batch04_before_result_view`
- 备份清单包含 124 个文件，已逐项重新计算 SHA-256 并验证一致。

实现：
- 新增 `views/result_panel.py`，提供 `build_result_panel()`。
- 将右侧面板、三个等宽页签按钮、摘要只读 Text、运行记录 Treeview 和输出位置操作控件从 `main.py` 提取到独立视图模块。
- `HydrogenApp` 继续持有原有结果区变量和 widget 属性；`_show_result_tab()`、`_refresh_runs_tree()`、`_open_output_folder()` 等行为方法保持原位。
- 新增 `tests/test_result_panel.py`，在 headless 环境验证面板属性、运行记录列、初始摘要、刷新调用和页签按钮回调。
- `main.py` 本批由 3668 行降至 3590 行。

验证：
- 相关回归测试：`47 passed`。
- 全量 pytest：`235 passed in 69.78s`。
- `compileall`、`git diff --check` 通过。
- 实际 Tk 构造检查通过：摘要页默认激活、摘要只读、运行记录列正确，切换运行记录页时变量与按钮样式同步更新。
- 未重建 EXE；本批只改变视图构造代码的位置，不改变业务算法、线程模型或 Origin 命令。
- 本批完成后暂停，等待第五批验收。

## 52. 2026-08-24 分批重构第五批：提取左侧实验数据树

目标：迁移左侧搜索、实验数据树和节点管理按钮的控件构造，保留工作区树的数据刷新与增删改逻辑。

备份：
- 编辑前备份目录：`E:\AI-Work\HYDROGEN_EXE\backups\20260824_134102_batch05_before_navigation_view`
- 备份清单包含 129 个文件，已逐项重新计算 SHA-256 并验证一致。

实现：
- 新增 `views/navigation_panel.py`，提供 `build_navigation_panel()`。
- 将实验数据树标题、搜索框、Treeview、体系/样品/项目/条件新增按钮、重命名和删除按钮从 `main.py` 提取到独立视图模块。
- `HydrogenApp` 继续持有 `var_tree_search`、`tree_conditions`；`_refresh_conditions_tree()`、`_add_tree_node()`、`_rename_tree_node()`、`_delete_tree_node()` 保持原位。
- 新增 `tests/test_navigation_panel.py`，在 headless 环境验证搜索事件、树列配置、四类新增按钮和重命名/删除回调。
- `main.py` 本批由 3590 行降至 3553 行。

验证：
- 相关回归测试：`48 passed`。
- 全量 pytest：`236 passed in 69.93s`。
- `compileall`、`git diff --check` 通过。
- 实际 Tk 构造检查通过：搜索默认值、树显示模式、首列宽度和六个节点操作按钮均保持正确。
- 首次 GUI 检查把 Tcl 单元素对象元组误按普通字符串比较；按 Tkinter 实际返回类型修正检查后通过，代码无需修改。
- 未重建 EXE；本批只改变视图构造代码的位置，不改变工作区数据、业务算法、线程模型或 Origin 命令。
- 本批完成后暂停，等待第六批验收。

## 53. 2026-08-24 分批重构第六批：提取应用外壳视图

目标：迁移顶部工具栏、主容器、三栏承载区和状态栏的控件构造；窗口配置、主题调用、三栏内容与业务回调继续由 `HydrogenApp` 管理。

备份：
- 编辑前备份目录：`E:\AI-Work\HYDROGEN_EXE\backups\20260824_140000_batch06_before_shell_view`
- 备份包含 Python 源码、测试、视图、工具、文档、CI 和工程配置共 158 个文件；`SHA256SUMS.txt` 已逐项重新计算并验证一致。

实现：
- 新增 `views/app_shell.py`，提供 `build_application_shell()`。
- 将顶部标题、工作区/全局配置/环境检测/主题按钮、工作区名称、分隔线、三栏 `Panedwindow`、状态栏从 `main.py` 提取到独立视图模块。
- `HydrogenApp` 继续持有 `main_container`、`body_paned`、`var_workspace_name`、`var_status` 属性；窗口标题、尺寸、主题、三栏构造和布局 watchdog 仍保持在 `main.py`。
- 新增 `tests/test_app_shell.py`，验证外壳控件契约、默认变量、三栏承载区和四个回调绑定。

验证：
- 相关回归：`49 passed in 0.91s`。
- 全量 pytest：`237 passed in 70.29s`。
- `compileall`、`git diff --check` 通过。
- 真实 Tk 构造检查通过：外壳、三栏承载区、工作区名称、状态文本和三块面板均正常构造。
- 未重建 EXE；本批只迁移控件构造位置，未改变业务算法、Origin 自动化、线程模型或打包内容。

## 54. 2026-08-24 分批重构第七批：提取主题样式模块

目标：将浅色/深色配色与 `ttk.Style` 配置从主窗口类迁出，保持主题切换行为和全部样式名称不变。

备份：
- 编辑前备份目录：`E:\AI-Work\HYDROGEN_EXE\backups\20260824_141500_batch07_before_theme_view`
- 备份包含源码、测试、视图、工具、文档、CI 和工程配置共 163 个文件；`SHA256SUMS.txt` 已逐项重新计算并验证一致。

实现：
- 新增 `views/theme.py`，集中定义 `THEME_LIGHT`、`THEME_DARK`、两套调色板和 `apply_theme()`。
- `main.py` 从主题模块导入兼容别名；`HydrogenApp._apply_theme()` 缩减为委托调用，`_toggle_theme()` 和 `_theme_color()` 仍保留原有外部行为。
- 新增 `tests/test_theme.py`，覆盖浅色和深色主要样式、Treeview 选中态、主题引擎不可用时的回退以及根窗口背景更新。

验证：
- 相关回归：`51 passed in 0.94s`。
- 全量 pytest：`239 passed in 70.25s`。
- `compileall`、`git diff --check` 通过。
- 真实 Tk 检查通过：主窗口浅色启动后可切换到深色再切回浅色，顶部栏颜色与主题状态均正确。
- 未重建 EXE；本批仅重组 Python 视图样式代码，不改变业务算法、Origin 自动化、线程模型或打包内容。

## 55. 2026-08-24 分批重构第八批：提取专项工作流对话框

目标：将放氢活化能和 Kissinger 流程的自包含参数录入对话框迁出主模块，保留工作流启动、确认后状态写入和导出编排。

备份：
- 编辑前备份目录：`E:\AI-Work\HYDROGEN_EXE\backups\20260824_142500_batch08_before_workflow_dialogs`
- 备份包含源码、测试、视图、工具、文档、CI 和工程配置共 168 个文件；`SHA256SUMS.txt` 已逐项重新计算并验证一致。

实现：
- 新增 `views/workflow_dialogs.py`，迁移 `ActivationTemperatureDialog` 与 `KissingerInputDialog`。
- `main.py` 保持两个类的导入名称和所有原调用点，因此 `_start_activation_workbook()`、Kissinger 录入及其他温度对话框调用的业务行为不变。
- 新增 `tests/test_workflow_dialogs.py`，覆盖温度输入成功/缺失校验、Kissinger 三组有效数据与升温速率重复校验。

验证：
- 相关回归：`54 passed in 1.15s`。
- 全量 pytest：`243 passed in 70.22s`。
- `compileall`、`git diff --check` 通过。
- 真实 Tk 检查通过：两类对话框可正常构造，活化能温度默认值与 Kissinger 的 5/10/20 ℃/min 默认升温速率保持正确。
- 未重建 EXE；本批只迁移 GUI 对话框代码，不改变业务算法、Origin 自动化、线程模型或打包内容。

## 56. 2026-08-24 分批重构第九批：提取类别状态控制器

目标：将主窗口中“画图类别切换到输入/预览控件状态”的分支迁入专用控制器，不改变导出分流、数据处理或 Origin 自动化。

备份：
- 编辑前备份目录：`E:\AI-Work\HYDROGEN_EXE\backups\20260824_143500_batch09_before_category_controller`
- 备份包含源码、测试、视图、工具、文档、CI 和工程配置共 173 个文件；`SHA256SUMS.txt` 已逐项重新计算并验证一致。

实现：
- 新增 `controllers/category_state.py` 和 `controllers/__init__.py`。
- 通过不可变 `CategoryLabels` 显式注入工作流名称，`update_category_controls()` 接管放氢活化能、循环性能、PCT/Van't Hoff、Kissinger、等温动力学、TPD 和普通吸/放氢的输入按钮、范围控件、预览模式和 Origin 按钮状态。
- `main.py` 的 `_on_category_changed()` 缩减为兼容委托，仍传入原有类别常量与 `_check_origin()`，所有导出和数据处理方法保持原位。
- 新增 `tests/test_category_state.py`，覆盖活化能工作簿恢复、PCT 切换时清理循环状态、TPD 显示截止温度并恢复 TXT 输入三条关键路径。

验证：
- 相关回归：`54 passed in 0.98s`。
- 全量 pytest：`246 passed in 70.17s`。
- `compileall`、`git diff --check` 通过。
- 真实 Tk 检查通过：在已构造的主窗口中切换 TPD 与放氢，范围标签和温度/时间组合框显示状态均正确。
- 未重建 EXE；本批只重组 GUI 状态编排代码，不改变业务算法、Origin 自动化、线程模型或打包内容。
