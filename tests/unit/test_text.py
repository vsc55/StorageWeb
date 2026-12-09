"""storageweb/text.py: el orden natural (los números por su valor)."""
from __future__ import annotations

from storageweb.text import csv_cell, natural_key


def test_natural_order_numbers_by_value_and_text_without_case_or_accents():
    names = ["arch136.txt", "arch14.txt", "Arch2.txt", "arch1.txt", "b.txt", "10 notas", "9 notas", "Ébano", "eco"]
    assert sorted(names, key=natural_key) == ["9 notas", "10 notas", "arch1.txt", "Arch2.txt", "arch14.txt",
                                              "arch136.txt", "b.txt", "Ébano", "eco"]



def test_csv_cells_never_start_a_formula():
    for evil in ("=HYPERLINK(\"https://evil/\")", "+1", "-1+cmd|' /C calc'!A0", "@SUM(1)", "\tx", "\rx"):
        assert csv_cell(evil).startswith("'")
    assert csv_cell("ana") == "ana" and csv_cell(5) == 5 and csv_cell("") == ""
