# -*- coding: utf-8 -*-
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from ss_schematic_rules import mapping_for, offset, number, next_slot, validate_rows
from ss_schematic_rules import annotation_token, annotation_label, UGO_FAMILY, needs_annotation


class SchematicRulesTests(unittest.TestCase):
    def test_ugo_selects_corresponding_schematic(self):
        a, b = annotation_token("УГО", "ПДВ"), annotation_token("УГО", "ОЗК")
        rows = [[UGO_FAMILY, "*", "d", "PDV", a], [UGO_FAMILY, "*", "d", "OZK", b]]
        validate_rows(rows)
        self.assertEqual(("d", "OZK"), mapping_for(rows, UGO_FAMILY, "T", b))
        with self.assertRaises(ValueError):
            mapping_for(rows, UGO_FAMILY, "T", annotation_token("УГО", "Другое"))

    def test_optional_ugo_with_general_fallback_and_exact_type_priority(self):
        token = annotation_token("a", "b")
        rows = [[UGO_FAMILY, "*", "d", "general"], [UGO_FAMILY, "*", "d", "filtered", token]]
        self.assertEqual(("d", "filtered"), mapping_for(rows, UGO_FAMILY, "T", token))
        self.assertEqual(("d", "general"), mapping_for(rows, UGO_FAMILY, "T", ""))
        rows.append([UGO_FAMILY, "T", "d", "exact"])
        self.assertEqual(("d", "exact"), mapping_for(rows, UGO_FAMILY, "T", token))

    def test_filter_validation_and_backward_compatible_key(self):
        token = annotation_token("a", "b")
        with self.assertRaises(ValueError):
            validate_rows([[UGO_FAMILY, "*", "d", "T", token]] * 2)
        with self.assertRaises(ValueError):
            validate_rows([["other", "*", "d", "T", token]])
        with self.assertRaises(ValueError):
            validate_rows([[UGO_FAMILY, "*", "d", "T"], [UGO_FAMILY, "*", "d", "T", ""]])
        validate_rows([["other", "*", "d", "T"]])
        self.assertFalse(needs_annotation([[UGO_FAMILY, "*", "d", "T"]], UGO_FAMILY, "T"))

    def test_ugo_identity_preserves_family_and_type(self):
        self.assertNotEqual(annotation_token("Family1", "T"), annotation_token("Family2", "T"))
        self.assertEqual(u"Семейство : Тип", annotation_label(annotation_token(u"Семейство", u"Тип")))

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
