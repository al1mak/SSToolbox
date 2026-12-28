# -*- coding: utf-8 -*-
"""Read UGO FamilyType references using actual library functions and API doubles."""
import ast
import io
import os
import sys
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from ss_schematic_rules import annotation_token, annotation_label
NS = types.SimpleNamespace


class Params(list):
    @property
    def Count(self):
        return len(self)


class Id(object):
    def __init__(self, value):
        self.Value = value

    def __eq__(self, other):
        return isinstance(other, Id) and self.Value == other.Value

    def __ne__(self, other):
        return not self == other


Id.InvalidElementId = Id(-1)


class Owner(object):
    def __init__(self, params=None):
        self.params = params or []

    def GetParameters(self, name):
        return Params(self.params if name == u"УГО" else [])


class Symbol(Owner):
    def __init__(self, params=None):
        Owner.__init__(self, params)
        self.Id = Id(2)
        self.Category = NS(Id=Id(3))
        self.Family = NS(Name="annotation", GetFamilyTypeParameterValues=lambda pid: [Id(10), Id(11)])

    def get_Parameter(self, key):
        return NS(AsString=lambda: "T")


class Instance(Owner):
    def __init__(self, symbol, params=None):
        Owner.__init__(self, params)
        self.Symbol = symbol


class Nested(object):
    def __init__(self, name="nested"):
        self.FamilyName, self.TypeName = "annotation", name
        self.Category = NS(Id=Id(1))


class Collector(object):
    def __init__(self, doc):
        self.doc = doc

    def OfClass(self, cls):
        return self

    def OfCategoryId(self, cid):
        return self

    def WhereElementIsNotElementType(self):
        return self

    def __iter__(self):
        return iter(self.doc.instances)


def parameter(storage="ElementId"):
    return NS(StorageType=storage, Id=Id(20), AsElementId=lambda: Id(10))


path = os.path.join(os.path.dirname(__file__), "..", "lib", "ss_schematic.py")
with io.open(path, encoding="utf-8") as source:
    tree = ast.parse(source.read())
names = {"ugo_parameter", "annotation_value", "collect_ugo_options", "symbol_name"}
tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
namespace = dict(DB=NS(FamilyInstance=Instance, FamilySymbol=Symbol, NestedFamilyTypeReference=Nested,
                        ElementId=Id, BuiltInCategory=NS(OST_GenericAnnotation=1),
                        BuiltInParameter=NS(SYMBOL_NAME_PARAM=0), StorageType=NS(ElementId="ElementId"),
                        FilteredElementCollector=Collector),
                 annotation_token=annotation_token, annotation_label=annotation_label)
exec(compile(tree, path, "exec"), namespace)
ugo_parameter, annotation_value, collect_ugo_options = (namespace[n] for n in
                                                       ("ugo_parameter", "annotation_value", "collect_ugo_options"))


class UgoTests(unittest.TestCase):
    def test_instance_parameter_overrides_type(self):
        own, shared = parameter(), parameter()
        self.assertIs(own, ugo_parameter(Instance(Symbol([shared]), [own]), u"УГО"))

    def test_type_parameter_used_only_if_instance_parameter_absent(self):
        shared = parameter()
        self.assertIs(shared, ugo_parameter(Instance(Symbol([shared])), u"УГО"))
        with self.assertRaises(ValueError):
            ugo_parameter(Instance(Symbol([shared]), [parameter("String")]), u"УГО")

    def test_duplicate_parameter_rejected(self):
        with self.assertRaises(ValueError):
            ugo_parameter(Symbol([parameter(), parameter()]), u"УГО")

    def test_nested_and_loaded_symbols_have_stable_identity(self):
        loaded = Symbol()
        loaded.Category = NS(Id=Id(1))
        doc = NS(GetElement=lambda eid: loaded if eid.Value == 11 else Nested())
        self.assertEqual(annotation_token("annotation", "nested"), annotation_value(doc, Id(10)))
        self.assertEqual(annotation_token("annotation", "T"), annotation_value(doc, Id(11)))

    def test_wrong_category_rejected(self):
        with self.assertRaises(ValueError):
            annotation_value(NS(GetElement=lambda eid: Symbol()), Id(11))

    def test_choices_include_unplaced_nested_types_for_instance_parameter(self):
        symbol = Symbol()
        doc = NS(instances=[Instance(symbol, [parameter()])],
                 GetElement=lambda eid: Nested("one" if eid.Value == 10 else "two"))
        modules = dict((name, types.ModuleType(name)) for name in
                       ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.Exceptions"))
        modules["Autodesk.Revit.Exceptions"].ArgumentException = RuntimeError
        with patch.dict(sys.modules, modules):
            options, errors = collect_ugo_options(doc, {"T": symbol}, u"УГО")
        self.assertEqual(2, len(options["T"]))
        self.assertIn(annotation_token("annotation", "two"), options["T"])


if __name__ == "__main__":
    unittest.main()
