"""Tests for formula_engine.py."""

import numpy as np
import pandas as pd
import pytest

from config import PLOT_CATEGORIES
from formula_engine import FormulaEngine, FormulaRule


def _make_df() -> pd.DataFrame:
    """Create a sample DataFrame with internal column names."""
    return pd.DataFrame(
        {
            "Time": ["10:00:00", "10:00:01", "10:00:02"],
            "Time_min": [0.0, 1.0, 2.0],
            "Temp_C": [25.0, 25.1, 25.2],
            "LP_bar": [0.100, 0.101, 0.102],
            "HP_bar": [50.0, 49.5, 49.0],
            "Reactor_C": [100.0, 100.1, 100.2],
        }
    )


class TestWhitelistFunctions:
    def test_log(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("log_HP", "log(HP_bar)")])
        result = engine.apply(_make_df(), "test")
        assert "log_HP" in result.df.columns
        expected = np.log(_make_df()["HP_bar"])
        np.testing.assert_array_almost_equal(result.df["log_HP"].values, expected.values)

    def test_sqrt(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("sqrt_HP", "sqrt(HP_bar)")])
        result = engine.apply(_make_df(), "test")
        expected = np.sqrt(_make_df()["HP_bar"])
        np.testing.assert_array_almost_equal(result.df["sqrt_HP"].values, expected.values)

    def test_abs(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("abs_LP", "abs(LP_bar)")])
        result = engine.apply(_make_df(), "test")
        expected = np.abs(_make_df()["LP_bar"])
        np.testing.assert_array_almost_equal(result.df["abs_LP"].values, expected.values)

    def test_elementwise_min(self):
        """min should use np.minimum (element-wise), not Python min."""
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("lesser", "min(LP_bar, HP_bar)")])
        result = engine.apply(_make_df(), "test")
        expected = np.minimum(_make_df()["LP_bar"], _make_df()["HP_bar"])
        np.testing.assert_array_almost_equal(result.df["lesser"].values, expected.values)

    def test_elementwise_max(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("greater", "max(LP_bar, HP_bar)")])
        result = engine.apply(_make_df(), "test")
        expected = np.maximum(_make_df()["LP_bar"], _make_df()["HP_bar"])
        np.testing.assert_array_almost_equal(result.df["greater"].values, expected.values)

    def test_round(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("rounded", "round(HP_bar, 1)")])
        result = engine.apply(_make_df(), "test")
        expected = np.round(_make_df()["HP_bar"], 1)
        np.testing.assert_array_almost_equal(result.df["rounded"].values, expected.values)


class TestArithmetic:
    def test_column_subtraction(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("diff", "HP_bar - LP_bar")])
        result = engine.apply(_make_df(), "test")
        expected = _make_df()["HP_bar"] - _make_df()["LP_bar"]
        np.testing.assert_array_almost_equal(result.df["diff"].values, expected.values)

    def test_column_division(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("ratio", "HP_bar / LP_bar")])
        result = engine.apply(_make_df(), "test")
        expected = _make_df()["HP_bar"] / _make_df()["LP_bar"]
        np.testing.assert_array_almost_equal(result.df["ratio"].values, expected.values)

    def test_constant_multiplication(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("scaled", "HP_bar * 1000")])
        result = engine.apply(_make_df(), "test")
        expected = _make_df()["HP_bar"] * 1000
        np.testing.assert_array_almost_equal(result.df["scaled"].values, expected.values)

    def test_complex_expression(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("calc", "(HP_bar - LP_bar) / Temp_C * 100")])
        result = engine.apply(_make_df(), "test")
        df = _make_df()
        expected = (df["HP_bar"] - df["LP_bar"]) / df["Temp_C"] * 100
        np.testing.assert_array_almost_equal(result.df["calc"].values, expected.values)


class TestSecurity:
    def test_dunder_import_blocked(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("bad", "__import__('os')")])
        result = engine.apply(_make_df(), "test")
        assert len(result.warnings) == 1
        assert "Unsafe expression" in result.warnings[0] or "Blocked" in result.warnings[0]
        assert result.df["bad"].isna().all()

    def test_exec_blocked(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("bad", "exec('print(1)')")])
        result = engine.apply(_make_df(), "test")
        assert len(result.warnings) == 1

    def test_attribute_access_blocked(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("bad", "HP_bar.drop")])
        result = engine.apply(_make_df(), "test")
        assert len(result.warnings) == 1
        assert "Attribute" in result.warnings[0] or "Unsafe" in result.warnings[0]

    def test_unknown_function_blocked(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("bad", "open('file')")])
        result = engine.apply(_make_df(), "test")
        assert len(result.warnings) == 1

    def test_unknown_column_warning(self):
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("bad", "NonExistent + 1")])
        result = engine.apply(_make_df(), "test")
        assert len(result.warnings) == 1
        assert "Unknown name" in result.warnings[0] or "Unsafe" in result.warnings[0]

    def test_eval_function_name_blocked(self):
        """'eval' should not be callable as a function name."""
        engine = FormulaEngine()
        engine.register("test", [FormulaRule("bad", "eval('1+1')")])
        result = engine.apply(_make_df(), "test")
        assert len(result.warnings) == 1
        assert result.df["bad"].isna().all()


class TestEdgeCases:
    def test_empty_category(self):
        """No formulas → return original DataFrame."""
        engine = FormulaEngine()
        engine.register("empty", [])
        result = engine.apply(_make_df(), "empty")
        assert len(result.warnings) == 0
        assert list(result.df.columns) == list(_make_df().columns)

    def test_unknown_category(self):
        engine = FormulaEngine()
        result = engine.apply(_make_df(), "nonexistent")
        assert "Unknown category" in result.warnings[0]

    def test_builtin_category_exists(self):
        """Built-in '吸氢' should be registered."""
        engine = FormulaEngine()
        categories = engine.list_categories()
        assert "吸氢" in categories

    def test_builtin_category_applies(self):
        """Built-in '吸氢' category should apply formulas and add columns."""
        engine = FormulaEngine()
        result = engine.apply(_make_df(), "吸氢", params={"MASS": "140"})
        assert len(result.warnings) == 0
        assert "H2_total_wt" in result.df.columns
        assert len(result.df) == len(_make_df())

    def test_builtin_category_fangqing(self):
        """Built-in '放氢' category should also exist."""
        engine = FormulaEngine()
        categories = engine.list_categories()
        assert "放氢" in categories

    def test_builtin_category_tpd_uses_desorption_formula(self):
        """TPD should use desorption capacity formulas with Reactor_C as X."""
        engine = FormulaEngine()
        categories = engine.list_categories()
        assert "TPD" in categories

        df = pd.DataFrame(
            {
                "Time": ["18:27:53"],
                "Time_min": [1.0 / 60.0],
                "Temp_C": [32.5],
                "LP_bar": [0.003],
                "HP_bar": [0.0],
                "Reactor_C": [351.3],
            }
        )

        result = engine.apply(df, "TPD", params={"MASS": "156"})

        assert result.df["H2_LP_wt"].iloc[0] == pytest.approx(0.0009704881962639594)
        assert result.df["H2_HP_wt"].iloc[0] == pytest.approx(0.1434527691504734)
        assert result.df["H2_total_wt"].iloc[0] == pytest.approx(0.14442325734673736)

    def test_desorption_formula_matches_fq_manual_workbook(self):
        """Desorption formula should match the verified FQ manual calculation."""
        engine = FormulaEngine()
        df = pd.DataFrame(
            {
                "Time": ["18:27:53"],
                "Time_min": [1.0 / 60.0],
                "Temp_C": [32.5],
                "LP_bar": [0.003],
                "HP_bar": [0.0],
                "Reactor_C": [351.3],
            }
        )

        result = engine.apply(df, "\u653e\u6c22", params={"MASS": "156"})

        assert result.df["H2_LP_wt"].iloc[0] == pytest.approx(0.0009704881962639594)
        assert result.df["H2_HP_wt"].iloc[0] == pytest.approx(0.1434527691504734)
        assert result.df["H2_total_wt"].iloc[0] == pytest.approx(0.14442325734673736)

    def test_chained_formulas(self):
        """Later formulas can reference columns created by earlier ones."""
        engine = FormulaEngine()
        engine.register(
            "chain",
            [
                FormulaRule("diff", "HP_bar - LP_bar"),
                FormulaRule("diff_pct", "diff / HP_bar * 100"),
            ],
        )
        result = engine.apply(_make_df(), "chain")
        assert "diff" in result.df.columns
        assert "diff_pct" in result.df.columns
        assert len(result.warnings) == 0
