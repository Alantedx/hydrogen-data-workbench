"""Small data-entry dialogs used by specialized analysis workflows."""

from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk


class ActivationTemperatureDialog(tk.Toplevel):
    """Collect one temperature value for every activation-energy workbook sheet."""

    def __init__(
        self,
        parent: tk.Misc,
        sheet_names: list[str],
        initial_temperatures: dict[str, float] | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("填写放氢活化能温度")
        self.resizable(False, False)
        self.confirmed = False
        self.temperatures: dict[str, float] = {}
        self._vars: dict[str, tk.StringVar] = {}

        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="工作表").grid(
            row=0, column=0, sticky="w", padx=(0, 12), pady=(0, 6)
        )
        ttk.Label(frm, text="温度(℃)").grid(
            row=0, column=1, sticky="w", pady=(0, 6)
        )

        initial_temperatures = initial_temperatures or {}
        first_entry = None
        for row_idx, sheet_name in enumerate(sheet_names, start=1):
            ttk.Label(frm, text=sheet_name, width=32).grid(
                row=row_idx, column=0, sticky="w", padx=(0, 12), pady=3
            )
            initial = initial_temperatures.get(sheet_name, "")
            value = "" if initial == "" else str(initial)
            var = tk.StringVar(value=value)
            entry = ttk.Entry(frm, textvariable=var, width=12)
            entry.grid(row=row_idx, column=1, sticky="w", pady=3)
            self._vars[sheet_name] = var
            if first_entry is None:
                first_entry = entry

        btn_row = len(sheet_names) + 1
        btns = ttk.Frame(frm)
        btns.grid(row=btn_row, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(btns, text="取消", command=self._on_cancel).pack(
            side="right", padx=(6, 0)
        )
        ttk.Button(btns, text="确定", command=self._on_ok).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.bind("<Return>", lambda _event: self._on_ok())
        self.bind("<Escape>", lambda _event: self._on_cancel())
        self.transient(parent)
        self.grab_set()
        if first_entry is not None:
            first_entry.focus_set()

    def _on_ok(self) -> None:
        temperatures: dict[str, float] = {}
        for sheet_name, var in self._vars.items():
            raw = var.get().strip()
            if not raw:
                messagebox.showerror("提示", f"请填写 {sheet_name} 的温度。", parent=self)
                return
            try:
                temperatures[sheet_name] = float(raw)
            except ValueError:
                messagebox.showerror(
                    "提示", f"{sheet_name} 的温度不是有效数字。", parent=self
                )
                return
        self.temperatures = temperatures
        self.confirmed = True
        self.destroy()

    def _on_cancel(self) -> None:
        self.confirmed = False
        self.destroy()


class KissingerInputDialog(tk.Toplevel):
    """Collect heating rate beta and peak temperature Tp per TPD/DSC file."""

    def __init__(
        self,
        parent: tk.Misc,
        file_paths: list[str],
        initial_points: list[tuple[float, float]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("Kissinger：填写升温速率与峰温")
        self.resizable(False, False)
        self.confirmed = False
        self.points: list[tuple[float, float]] = []
        self._beta_vars: list[tk.StringVar] = []
        self._tp_vars: list[tk.StringVar] = []

        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)
        ttk.Label(
            frm,
            text="至少 3 组数据；β 不能重复。Tp 应来自可比较的同类峰。",
            style="Muted.TLabel",
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))

        ttk.Label(frm, text="文件").grid(row=1, column=0, sticky="w", padx=(0, 10))
        ttk.Label(frm, text="β(℃/min)").grid(
            row=1, column=1, sticky="w", padx=(0, 10)
        )
        ttk.Label(frm, text="Tp(℃)").grid(row=1, column=2, sticky="w")

        initial_points = initial_points or []
        defaults = [(5.0, 350.0), (10.0, 370.0), (20.0, 390.0)]
        for row_idx, path in enumerate(file_paths, start=2):
            name = Path(path).name
            beta, tp = (
                defaults[row_idx - 2]
                if row_idx - 2 < len(defaults)
                else (10.0, 350.0)
            )
            if row_idx - 2 < len(initial_points):
                beta, tp = initial_points[row_idx - 2]
            beta_var = tk.StringVar(value=f"{beta:g}")
            tp_var = tk.StringVar(value=f"{tp:g}")
            self._beta_vars.append(beta_var)
            self._tp_vars.append(tp_var)
            ttk.Label(frm, text=name, width=34).grid(
                row=row_idx, column=0, sticky="w", padx=(0, 10), pady=3
            )
            ttk.Entry(frm, textvariable=beta_var, width=10).grid(
                row=row_idx, column=1, sticky="w", padx=(0, 10), pady=3
            )
            ttk.Entry(frm, textvariable=tp_var, width=10).grid(
                row=row_idx, column=2, sticky="w", pady=3
            )

        btn_row = len(file_paths) + 2
        btns = ttk.Frame(frm)
        btns.grid(row=btn_row, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(btns, text="取消", command=self._on_cancel).pack(
            side="right", padx=(6, 0)
        )
        ttk.Button(btns, text="确定", command=self._on_ok).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.bind("<Return>", lambda _event: self._on_ok())
        self.bind("<Escape>", lambda _event: self._on_cancel())
        self.transient(parent)
        self.grab_set()

    def _on_ok(self) -> None:
        points: list[tuple[float, float]] = []
        for index, (beta_var, tp_var) in enumerate(
            zip(self._beta_vars, self._tp_vars), start=1
        ):
            try:
                beta = float(beta_var.get().strip())
                tp = float(tp_var.get().strip())
            except ValueError:
                messagebox.showerror(
                    "提示", f"第 {index} 组的 β 或 Tp 不是有效数字。", parent=self
                )
                return
            if beta <= 0:
                messagebox.showerror(
                    "提示", f"第 {index} 组的 β 必须大于 0。", parent=self
                )
                return
            points.append((beta, tp))
        betas = [point[0] for point in points]
        if len(set(betas)) != len(betas):
            messagebox.showerror("提示", "升温速率 β 不能重复。", parent=self)
            return
        if len(points) < 3:
            messagebox.showerror("提示", "至少需要 3 组数据。", parent=self)
            return
        self.points = points
        self.confirmed = True
        self.destroy()

    def _on_cancel(self) -> None:
        self.confirmed = False
        self.destroy()
