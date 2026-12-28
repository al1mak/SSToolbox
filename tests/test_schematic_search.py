# -*- coding: utf-8 -*-
"""Exercise the actual search with a minimal document/collector double; no Revit."""
import ast
from collections import defaultdict
import io
import os
import sys
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from ss_schematic_rules import mapping_for, offset, next_slot


class Id(object):
    def __init__(self, value):
        self.Value = value

    def __eq__(self, other):
        return isinstance(other, Id) and self.Value == other.Value

    def __ne__(self, other):
        return not self == other


class Params(list):
    @property
    def Count(self):
        return len(self)


class Param(object):
    StorageType = "String"

    def __init__(self, name, value):
        self.Definition = NS(Name=name)
        self.value = value

    def AsString(self):
        return self.value


class Point(object):
    def __init__(self, x=0, y=0):
        self.x, self.y = x, y

    def Add(self, other):
        return Point(self.x + other.x, self.y + other.y)

    def Multiply(self, value):
        return Point(self.x * value, self.y * value)


class Symbol(object):
    def __init__(self, family):
        self.Family = NS(Name=family)
        self.Parameters = []

    def get_Parameter(self, key):
        return Param("type", "T")


class Instance(object):
    def __init__(self, eid, family, category, params=None, workset=1):
        self.Id, self.UniqueId = Id(eid), str(eid)
        self.Symbol = Symbol(family)
        self.Category = NS(Id=Id(category), Name=str(category))
        self.ViewSpecific = category != 2
        self.Parameters = [Param(k, v) for k, v in (params or {}).items()]
        self.Location = Point()
        self.Location.Point = Point()
        self.workset = workset

    def GetParameters(self, name):
        return Params(p for p in self.Parameters if p.Definition.Name == name)


class ElectricalSystem(object):
    def __init__(self, panel, loads):
        self.BaseEquipment, self.Elements = panel, loads


class Collector(object):
    def __init__(self, doc, view=None):
        self.doc, self.view = doc, view
        self.items = doc.view if view is not None else doc.model

    def OfClass(self, cls):
        if cls is ElectricalSystem:
            self.items = self.doc.circuits
        return self

    def WherePasses(self, workset):
        self.items = [e for e in self.items if e.workset == workset]
        return self

    def WhereElementIsNotElementType(self):
        return self

    def __iter__(self):
        return iter(self.items)


DB = NS(FilteredElementCollector=Collector, FamilyInstance=Instance, ElementWorksetFilter=lambda w: w,
        BuiltInCategory=NS(OST_DetailComponents=1, OST_ElectricalEquipment=2), ElementId=Id,
        BuiltInParameter=NS(SYMBOL_NAME_PARAM=0), StorageType=NS(String="String"), LocationPoint=Point,
        UnitUtils=NS(ConvertToInternalUnits=lambda x, unit: x), UnitTypeId=NS(Millimeters=0))
path = os.path.join(os.path.dirname(__file__), "..", "lib", "ss_schematic.py")
with io.open(path, encoding="utf-8") as source:
    tree = ast.parse(source.read())
names = {"symbol_name", "read_address", "address_diagnostic", "collect_plan"}
tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
namespace = dict(DB=DB, ElectricalSystem=ElectricalSystem, defaultdict=defaultdict,
                 get_schema=lambda: None, tracked=lambda e, schema: None,
                 mapping_for=mapping_for, offset=offset, next_slot=next_slot)
exec(compile(tree, path, "exec"), namespace)
collect_plan = namespace["collect_plan"]


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.settings = dict(view_address="address", model_address="address", workset="W",
                             offset_x="30", offset_y="0", step_x="20", step_y="0",
                             mappings=[["load", "*", "detail", "T"]])
        self.anchor = Instance(1, "anchor", 1, {"address": "P1"})
        self.panel = Instance(2, "panel", 2, {"address": "P1"})
        self.load = Instance(3, "load", 2)
        self.doc = NS(model=[self.panel, self.load], view=[self.anchor],
                      circuits=[ElectricalSystem(self.panel, [self.load])])
        self.view = NS(Id=Id(100), Scale=1, RightDirection=Point(1, 0), UpDirection=Point(0, 1))

    def run_plan(self):
        return collect_plan(self.doc, self.view, self.settings, {"detail": {"T": object()}}, 1)

    def test_connected_load_is_planned(self):
        tasks, issues, panels, skipped, diag = self.run_plan()
        self.assertEqual(1, len(tasks))
        self.assertEqual(1, panels)
        self.assertEqual([], issues)
        self.assertEqual(1, diag["view_addressed"])

    def test_wrong_parameter_no_longer_silent(self):
        self.settings["view_address"] = "wrong"
        tasks, issues, panels, skipped, diag = self.run_plan()
        self.assertEqual([], tasks)
        self.assertEqual(0, diag["view_addressed"])
        self.assertTrue(diag["messages"])
        self.assertIn("address", diag["samples"][0][1])
        self.assertIn("wrong", diag["samples"][0][1])

    def test_empty_address_explained(self):
        self.anchor.Parameters[0].value = "  "
        diag = self.run_plan()[4]
        self.assertIn(u"пуст", diag["samples"][0][1])

    def test_type_parameter_is_reported_without_using_it_as_instance_address(self):
        self.anchor.Symbol.Parameters = self.anchor.Parameters
        self.anchor.Parameters = []
        result = self.run_plan()
        self.assertEqual([], result[0])
        self.assertIn(u"(тип)", result[4]["samples"][0][1])

    def test_other_view_category_is_reported(self):
        self.anchor.Category.Id = Id(4)
        diag = self.run_plan()[4]
        self.assertEqual(1, diag["view_instances"])
        self.assertEqual(0, diag["view_details"])
        self.assertTrue(diag["messages"])

    def test_panel_in_other_workset_not_matched(self):
        self.panel.workset = 2
        result = self.run_plan()
        self.assertEqual([], result[0])
        self.assertEqual(0, result[4]["model_addressed"])
        self.assertTrue(result[1])

    def test_unconnected_test_family_does_not_replace_a_load(self):
        self.doc.circuits = []
        result = self.run_plan()
        self.assertEqual([], result[0])
        self.assertEqual(1, result[2])
        self.assertIn(u"нет непосредственно подключённых нагрузок", result[1][0][1])

    def test_two_circuits_do_not_duplicate_load(self):
        self.doc.circuits *= 2
        result = self.run_plan()
        self.assertEqual(1, len(result[0]))
        self.assertEqual(2, result[4]["circuits"])


if __name__ == "__main__":
    unittest.main()
