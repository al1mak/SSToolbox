# -*- coding: utf-8 -*-
"""Regression tests of real dialog handlers with control doubles, without WPF/Revit."""
import ast
import io
import json
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from ss_schematic_rules import number, validate_rows

PATH = os.path.join(os.path.dirname(__file__), "..", "LowVoltage.tab", "Circuits.panel",
                    "PlaceSchematicLoads.pushbutton", "script.py")
with io.open(PATH, encoding="utf-8") as source:
    tree = ast.parse(source.read())
tree.body = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "SettingsWindow"]
namespace = dict(forms=types.SimpleNamespace(WPFWindow=object), number=number, validate_rows=validate_rows)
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
        ("offset_x", "30"), ("offset_y", "0"), ("step_x", "20"), ("step_y", "0")))
    win.workset_box = Control(value=u"workset")
    win.model = {u"model": {u"type": object(), u"other": object()}}
    win.detail = {u"detail": {u"symbol": object(), u"other": object()}}
    win.suggestions = {u"model": [u"detail"]}
    win.error_text, win.hint_text = Control(), Control()
    win.mapping_list = Control()
    for name, value in zip(("model_family", "model_type", "detail_family", "detail_type"),
                            editor if editor is not None else [None] * 4):
        setattr(win, name, Control(value=value))
    return win


class SchematicSettingsTests(unittest.TestCase):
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
