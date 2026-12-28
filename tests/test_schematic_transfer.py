# -*- coding: utf-8 -*-
"""Real transfer/transaction functions with document doubles; no Revit execution."""
import ast
import io
import os
from types import SimpleNamespace as NS
import unittest


SOURCE = u"SMNX_Имя нагрузки"
TARGET = u"SMNX_Адрес устройства"


class Params(list):
    @property
    def Count(self):
        return len(self)


class Parameter(object):
    def __init__(self, value=u"", storage="String", readonly=False, accept=True, result=True):
        self.value, self.StorageType, self.IsReadOnly = value, storage, readonly
        self.accept, self.result = accept, result

    def AsString(self):
        return self.value

    def Set(self, value):
        if self.accept:
            self.value = value
        return self.result


class Element(object):
    def __init__(self, eid, params=None):
        self.Id, self.UniqueId = NS(Value=eid), str(eid)
        self.params = params or {}

    def GetParameters(self, name):
        return Params(self.params.get(name, []))

    def SetEntity(self, entity):
        self.entity = entity


class Entity(object):
    def __init__(self, schema):
        self.Set = self

    def __getitem__(self, key):
        return lambda field, value: None


class Transaction(object):
    def __init__(self, doc, title):
        self.doc, self.status = doc, "NotStarted"

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def Start(self):
        self.initial = len(self.doc.items)
        self.status = "Started"
        return self.status

    def GetStatus(self):
        return self.status

    def RollBack(self):
        del self.doc.items[self.initial:]
        self.status = "RolledBack"

    def Commit(self):
        self.status = "Committed"
        return self.status


class Document(object):
    def __init__(self, targets):
        self.items, self.targets, self.regenerations = [], list(targets), 0
        self.Create = NS(NewFamilyInstance=self.create)

    def create(self, point, symbol, view):
        element = Element(100 + len(self.items), {TARGET: [self.targets.pop(0)]})
        self.items.append(element)
        return element

    def Regenerate(self):
        self.regenerations += 1


path = os.path.join(os.path.dirname(__file__), "..", "lib", "ss_schematic.py")
with io.open(path, encoding="utf-8") as source:
    tree = ast.parse(source.read())
names = {"text_parameter", "load_text", "write_load_text", "place"}
tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
namespace = dict(DB=NS(StorageType=NS(String="String"), Transaction=Transaction,
                        TransactionStatus=NS(Started="Started", Committed="Committed")),
                 get_schema=lambda create: NS(GetField=lambda name: name), Entity=Entity, String=str)
exec(compile(tree, path, "exec"), namespace)
load_text, write_load_text, place = (namespace[name] for name in ("load_text", "write_load_text", "place"))


def task(value=u"MD.1", eid=1):
    return (Element(10), Element(eid), NS(IsActive=True), None, 0, value)


class TransferTests(unittest.TestCase):
    def test_source_text_preserved_including_semicolons(self):
        text = u" Нагрузка 1; Нагрузка 2 "
        source = Element(1, {SOURCE: [Parameter(text, readonly=True)]})
        self.assertEqual(text, load_text(source, SOURCE))

    def test_invalid_source_rejected(self):
        for params in ([], [Parameter("a"), Parameter("b")], [Parameter(" ")], [Parameter(None)],
                       [Parameter("1", storage="Integer")]):
            with self.assertRaises(ValueError):
                load_text(Element(1, {SOURCE: params}), SOURCE)

    def test_invalid_destination_rejected(self):
        for params in ([], [Parameter(), Parameter()], [Parameter(readonly=True)], [Parameter(storage="Integer")]):
            with self.assertRaises(ValueError):
                write_load_text(Document([]), Element(1, {TARGET: params}), TARGET, "value")

    def test_false_set_result_with_correct_text_is_success(self):
        parameter = Parameter(result=False)
        doc = Document([])
        write_load_text(doc, Element(1, {TARGET: [parameter]}), TARGET, u"Нагрузка")
        self.assertEqual(u"Нагрузка", parameter.value)
        self.assertEqual(1, doc.regenerations)

    def test_true_set_result_with_wrong_text_is_failure(self):
        with self.assertRaises(RuntimeError):
            write_load_text(Document([]), Element(1, {TARGET: [Parameter(accept=False)]}), TARGET, "value")

    def test_new_instance_receives_value_before_commit(self):
        doc = Document([Parameter()])
        created = place(doc, None, [task(u"Нагрузка 7")], {"load_target_param": TARGET})
        self.assertEqual(1, len(created))
        self.assertEqual(u"Нагрузка 7", doc.items[0].params[TARGET][0].value)

    def test_second_write_failure_rolls_back_first_placement(self):
        doc = Document([Parameter(), Parameter(readonly=True)])
        with self.assertRaises(RuntimeError) as error:
            place(doc, None, [task(eid=1), task(eid=2)], {"load_target_param": TARGET})
        self.assertIn(u"Нагрузка модели 2", str(error.exception))
        self.assertEqual([], doc.items)


if __name__ == "__main__":
    unittest.main()
