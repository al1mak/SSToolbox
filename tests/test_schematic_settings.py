# -*- coding: utf-8 -*-
"""Regression tests of real dialog handlers with control doubles, without WPF/Revit."""
import ast
import io
import json
import os
import sys
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from ss_schematic_rules import (number, validate_rows, row_key, row_filter, annotation_label,
                                 annotation_token, UGO_FAMILY)

PATH = os.path.join(os.path.dirname(__file__), "..", "LowVoltage.tab", "Circuits.panel",
                    "PlaceSchematicLoads.pushbutton", "script.py")
with io.open(PATH, encoding="utf-8") as source:
    tree = ast.parse(source.read())
tree.body = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "SettingsWindow"]
namespace = dict(forms=types.SimpleNamespace(WPFWindow=object), number=number, validate_rows=validate_rows)
namespace.update(row_key=row_key, row_filter=row_filter, annotation_label=annotation_label, UGO_FAMILY=UGO_FAMILY)
exec(compile(tree, PATH, "exec"), namespace)
SettingsWindow = namespace["SettingsWindow"]


class Control(object):
    def __init__(self, value=None, text=u"", index=-1):
        self.SelectedItem, self.Text, self.SelectedIndex = value, text, index


ROW = [u"model", u"type", u"detail", u"symbol"]


def window(rows=None, editor=None):
    win = SettingsWindow.__new__(SettingsWindow)
    win.rows = [list(row) for row in (rows or [])]
    win.editing_index = None
    win.result = None
    win.closed = False
    win.Close = lambda: setattr(win, "closed", True)
    win.fields = dict((key, Control(text=value)) for key, value in (
        ("view_address", u"Адрес"), ("model_address", u"Адрес"),
        ("load_source_param", u"SMNX_Имя нагрузки"), ("load_target_param", u"SMNX_Адрес устройства"),
        ("ugo_param", u"УГО"),
        ("offset_x", "30"), ("offset_y", "0"), ("step_x", "20"), ("step_y", "0")))
    win.workset_box = Control(value=u"workset")
    win.model = {u"model": {u"type": object(), u"other": object()}}
    win.detail = {u"detail": {u"symbol": object(), u"other": object()}}
    win.suggestions = {u"model": [u"detail"]}
    win.error_text, win.hint_text = Control(), Control()
    win.mapping_list = Control()
    win.ugo_box = Control(index=0)
    win.ugo_panel = Control()
    win.ugo_tokens, win.ugo_options, win.ugo_errors = [u""], {}, set()
    for name, value in zip(("model_family", "model_type", "detail_family", "detail_type"),
                            editor if editor is not None else [None] * 4):
        setattr(win, name, Control(value=value))
    return win


class SchematicSettingsTests(unittest.TestCase):
    def ugo_window(self, rows=None, editor=None):
        win = window(rows, editor or [UGO_FAMILY, "*", "detail", "symbol"])
        win.model[UGO_FAMILY] = {"T": object()}
        token = annotation_token("annotation", "valve")
        win.ugo_tokens.append(token)
        win.ugo_options = {"T": {token: annotation_label(token)}}
        win.ugo_box.ItemsSource = [u"Без фильтра", annotation_label(token)]
        win.ugo_box.SelectedIndex = 1
        return win, token

    def test_selected_ugo_saved_without_add(self):
        win, token = self.ugo_window()
        win.save_click(None, None)
        self.assertEqual(token, win.result["mappings"][0][4])

    def test_distinct_ugo_can_share_source_family_and_type(self):
        win, token = self.ugo_window()
        other = annotation_token("annotation", "other")
        win.rows = [[UGO_FAMILY, "*", "detail", "other", other]]
        win.ugo_options["T"][other] = annotation_label(other)
        win.save_click(None, None)
        self.assertEqual(2, len(win.result["mappings"]))

    def test_open_general_rule_clears_previous_ugo(self):
        win, token = self.ugo_window(rows=[[UGO_FAMILY, "*", "detail", "symbol"]])
        win.mapping_list.SelectedIndex = 0
        win.edit_click(None, None)
        self.assertEqual(0, win.ugo_box.SelectedIndex)
        self.assertEqual(4, len(win.editor_row()))

    def test_missing_saved_ugo_blocks_save(self):
        win, token = self.ugo_window()
        win.ugo_options = {}
        win.save_click(None, None)
        self.assertIsNone(win.result)
        self.assertTrue(win.error_text.Text)

    def test_ugo_ignored_for_other_family(self):
        win = window(editor=ROW)
        win.ugo_tokens = ["", annotation_token("a", "b")]
        win.ugo_box.SelectedIndex = 1
        self.assertEqual(ROW, win.editor_row())

    def test_ugo_control_visible_only_for_special_family(self):
        win, token = self.ugo_window()
        modules = {"System": types.ModuleType("System"), "System.Windows": types.ModuleType("System.Windows")}
        modules["System.Windows"].Visibility = types.SimpleNamespace(Visible="visible", Collapsed="hidden")
        with patch.dict(sys.modules, modules):
            win.model_type_changed(None, None)
            self.assertEqual("visible", win.ugo_panel.Visibility)
            self.assertIn(annotation_label(token), win.ugo_box.ItemsSource)
            win.model_family.SelectedItem = "model"
            win.model_type_changed(None, None)
            self.assertEqual("hidden", win.ugo_panel.Visibility)
            self.assertEqual([u"Без фильтра"], win.ugo_box.ItemsSource)

    def test_transfer_parameter_names_are_saved(self):
        win = window(editor=ROW)
        win.fields["load_source_param"].Text = u"Другой источник"
        win.save_click(None, None)
        self.assertEqual(u"Другой источник", win.result["load_source_param"])
        self.assertEqual(u"SMNX_Адрес устройства", win.result["load_target_param"])

    def test_empty_transfer_parameter_blocks_save(self):
        win = window(editor=ROW)
        win.fields["load_target_param"].Text = " "
        win.save_click(None, None)
        self.assertIsNone(win.result)
        self.assertFalse(win.closed)

    def test_save_selected_mapping_without_add(self):
        win = window(editor=ROW)
        win.save_click(None, None)
        self.assertTrue(win.closed)
        self.assertEqual([ROW], win.result["mappings"])

    def test_save_does_not_duplicate_added_mapping(self):
        win = window(rows=[ROW], editor=ROW)
        win.save_click(None, None)
        self.assertEqual([ROW], win.result["mappings"])

    def test_save_updates_same_source_key(self):
        win = window(rows=[ROW], editor=ROW[:3] + [u"other"])
        win.save_click(None, None)
        self.assertEqual([ROW[:3] + [u"other"]], win.result["mappings"])
        self.assertEqual([ROW], win.rows)  # Dialog draft not mutated by validation.

    def test_edit_source_key_replaces_opened_row(self):
        win = window(rows=[ROW], editor=[u"model", u"other", u"detail", u"symbol"])
        win.editing_index = 0
        win.save_click(None, None)
        self.assertEqual(1, len(win.result["mappings"]))
        self.assertEqual(u"other", win.result["mappings"][0][1])

    def test_partial_selection_blocks_save_without_losing_rows(self):
        win = window(rows=[ROW], editor=[u"model", u"type", u"detail", None])
        win.save_click(None, None)
        self.assertIsNone(win.result)
        self.assertFalse(win.closed)
        self.assertTrue(win.error_text.Text)
        self.assertEqual([ROW], win.rows)

    def test_complete_selection_clears_stale_error(self):
        win = window(editor=ROW)
        win.error_text.Text = u"Выберите тип схемы"
        win.selection_changed(None, None)
        self.assertEqual(u"", win.error_text.Text)
        self.assertIn(u"Сохранить", win.hint_text.Text)

    def test_deleted_row_is_not_readded_on_save(self):
        win = window(rows=[ROW], editor=ROW)
        win.mapping_list.SelectedIndex = 0
        win.remove_click(None, None)
        win.save_click(None, None)
        self.assertEqual([], win.result["mappings"])

    def test_cancel_does_not_accept_editor(self):
        win = window(editor=ROW)
        win.cancel_click(None, None)
        self.assertIsNone(win.result)
        self.assertTrue(win.closed)

    def test_saved_mapping_survives_json_and_reopen(self):
        win = window(editor=ROW)
        win.save_click(None, None)
        rows = json.loads(json.dumps(win.result["mappings"], ensure_ascii=True))
        reopened = window(rows=rows)
        reopened.mapping_list.SelectedIndex = 0
        reopened.edit_click(None, None)
        self.assertEqual(ROW, reopened.editor_row())
        reopened.save_click(None, None)
        self.assertEqual([ROW], reopened.result["mappings"])


if __name__ == "__main__":
    unittest.main()
