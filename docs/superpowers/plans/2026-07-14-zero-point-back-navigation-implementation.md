# 零点选择返回导航实施计划

日期：2026-07-14

## 测试清单

1. ZeroPointDialog 返回动作保存零点和质量原始文本。
2. 确定、跳过、返回分别设置 confirm/skip/back，保持 confirmed 兼容字段。
3. 第一项传入 `allow_back=False`，后续项为 `True`。
4. 循环数据从后一项返回，上一项恢复已确认值，当前项再次前进时恢复未确认草稿。
5. 普通多 TXT/TPD 从 B 返回直接回到 A，同源多个块仍只询问一次。
6. 普通流程返回后 skip 会删除旧确认值和所有同源块的质量覆盖。
7. 循环流程 skip 返回 None，导出请求不创建 Worker。
8. 没有 result_action 的既有测试替身继续按 confirmed 字段解释。

## 实施顺序

1. 更新 `tests/test_preprocess.py`，确认对话框动作测试先失败；再修改 `preprocess.py`。
2. 更新 `tests/test_main_origin.py`，确认返回、草稿、去重和 skip 测试先失败。
3. 在 `main.py` 增加共享零点序列状态机，并接入 `_collect_zero_points`、`_collect_cycle_zero_points`。
4. 运行目标测试、完整 pytest 和编译检查。
5. 检查正式 EXE 占用，执行 PyInstaller；必要时使用 `dist_pending`。
6. 启动冒烟检查并更新固定开发改动汇总。
