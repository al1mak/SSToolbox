# -*- coding: utf-8 -*-
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from ss_schematic_rules import mapping_for, offset, number, next_slot, validate_rows


class SchematicRulesTests(unittest.TestCase):
    def test_exact_type_overrides_family(self):
        rows = [["model", "*", "detail", "generic"], ["model", "T", "detail", "special"]]
        self.assertEqual(("detail", "special"), mapping_for(rows, "model", "T"))
        self.assertEqual(("detail", "generic"), mapping_for(rows, "model", "other"))

    def test_missing_and_ambiguous_mappings_rejected(self):
        for rows in ([], [["m", "*", "d", "1"], ["m", "*", "d", "2"]]):
            with self.assertRaises(ValueError):
                mapping_for(rows, "m", "T")

    def test_invalid_rows_rejected(self):
        for rows in ([["m", "*", "d", None]], [["m", "*", "d", "1"]] * 2):
            with self.assertRaises(ValueError):
                validate_rows(rows)

    def test_xy_layout_signed_and_decimal_comma(self):
        s = dict(offset_x="30,5", offset_y="-10", step_x="0", step_y="-20")
        self.assertEqual((30.5, -50.0), offset(2, s))

    def test_horizontal_layout(self):
        s = dict(offset_x="30", offset_y="0", step_x="20", step_y="0")
        self.assertEqual((90.0, 0.0), offset(3, s))

    def test_non_finite_rejected(self):
        for value in ("nan", "inf", "-inf", "text"):
            with self.assertRaises(ValueError):
                number(value)

    def test_slots_keep_existing_and_fill_gap(self):
        used = {0, 2, 3}
        self.assertEqual(1, next_slot(used))
        used.add(1)
        self.assertEqual(4, next_slot(used))


if __name__ == "__main__":
    unittest.main()
