# -*- coding: utf-8 -*-
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from ss_load_names import merge_load_names


class LoadNamesTests(unittest.TestCase):
    def test_merge_keeps_existing_order_and_removes_duplicates(self):
        self.assertEqual(merge_load_names([u" Б; А; Б ", u"А", u"В; Б"]), u"Б; А; В")

    def test_empty_parts_and_missing_values(self):
        self.assertEqual(merge_load_names([None, u" ; ; ", u" А ; ; Б "]), u"А; Б")

    def test_repeat_is_idempotent(self):
        value = merge_load_names([u"А", u"Б"])
        self.assertEqual(merge_load_names([value, u"А", u"Б"]), value)

    def test_case_and_commas_are_preserved(self):
        self.assertEqual(merge_load_names([u"А, Б", u"а", u"А"]), u"А, Б; а; А")


if __name__ == "__main__":
    unittest.main()
