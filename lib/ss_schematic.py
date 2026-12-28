# -*- coding: utf-8 -*-
"""Drafting-view load placement. All writes are atomic."""
from collections import defaultdict

from pyrevit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem
from Autodesk.Revit.DB.ExtensibleStorage import Schema, SchemaBuilder, Entity, AccessLevel
from System import Guid, String

from ss_schematic_rules import (mapping_for, offset, next_slot, needs_annotation,
                                annotation_token, annotation_label, UGO_FAMILY)


def ugo_parameter(owner, name):
    matches = owner.GetParameters(name)
    if not matches.Count and isinstance(owner, DB.FamilyInstance):
        matches = owner.Symbol.GetParameters(name)
    if matches.Count != 1 or matches[0].StorageType != DB.StorageType.ElementId:
        raise ValueError(u"Параметр УГО «{}»: требуется один параметр выбора типа семейства "
                         u"на экземпляре или его типе.".format(name))
    return matches[0]


def annotation_value(doc, eid):
    element = doc.GetElement(eid)
    if element is None or element.Category is None or element.Category.Id != DB.ElementId(DB.BuiltInCategory.OST_GenericAnnotation):
        raise ValueError(u"УГО не ссылается на тип категории «Типовые аннотации».")
    if isinstance(element, DB.NestedFamilyTypeReference):
        return annotation_token(element.FamilyName, element.TypeName)
    if isinstance(element, DB.FamilySymbol):
        return annotation_token(element.Family.Name, symbol_name(element))
    raise ValueError(u"Не удалось прочитать семейство и тип УГО.")


def collect_ugo_options(doc, symbols, parameter_name):
    """FamilyType choices include nested, non-shared annotations invisible to collectors."""
    options, errors = {}, set()
    if not symbols:
        return options, errors
    if not parameter_name:
        return options, {u"Укажите имя параметра УГО в настройках."}
    owners = list(symbols.values())
    first = owners[0]
    ids = set(s.Id.Value for s in owners)
    instances = (DB.FilteredElementCollector(doc).OfClass(DB.FamilyInstance)
                 .OfCategoryId(first.Category.Id).WhereElementIsNotElementType())
    owners += [e for e in instances if e.Symbol.Id.Value in ids]
    parameter_ids = set()
    applicable = {}
    for owner in owners:
        symbol = owner.Symbol if isinstance(owner, DB.FamilyInstance) else owner
        name = symbol_name(symbol)
        options.setdefault(name, {})
        try:
            parameter = ugo_parameter(owner, parameter_name)
            if parameter.Id.Value not in parameter_ids:
                from Autodesk.Revit.Exceptions import ArgumentException
                try:
                    values = symbol.Family.GetFamilyTypeParameterValues(parameter.Id)
                except ArgumentException as error:
                    raise ValueError(u"«{}» не является параметром типа вложенного семейства: {}"
                                     .format(parameter_name, error))
                applicable[parameter.Id.Value] = list(values)
                parameter_ids.add(parameter.Id.Value)
            for eid in applicable[parameter.Id.Value] + [parameter.AsElementId()]:
                if eid == DB.ElementId.InvalidElementId:
                    continue
                token = annotation_value(doc, eid)
                options[name][token] = annotation_label(token)
        except ValueError as error:
            errors.add(u"{}: {}".format(name, error))
    return options, errors


SCHEMA_GUID = Guid("6c69bc50-425f-4bdb-92b0-41204863c96b")


def symbol_name(symbol):
    return symbol.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString()


def collect_symbols(doc):
    model, detail = {}, {}
    for symbol in DB.FilteredElementCollector(doc).OfClass(DB.FamilySymbol):
        is_detail = symbol.Category and symbol.Category.Id == DB.ElementId(DB.BuiltInCategory.OST_DetailComponents)
        if is_detail:
            if symbol.Family.FamilyPlacementType != DB.FamilyPlacementType.ViewBased:
                continue
            target = detail
        else:
            if symbol.Family.IsInPlace:
                continue
            target = model
        target.setdefault(symbol.Family.Name, {})[symbol_name(symbol)] = symbol
    return model, detail


def read_address(element, name, optional=False):
    params = element.GetParameters(name)
    if params.Count == 0 and optional:
        return u""
    if params.Count != 1:
        raise ValueError(u"Параметр экземпляра «{}»: найдено {}.".format(name, params.Count))
    p = params[0]
    if p.StorageType != DB.StorageType.String:
        raise ValueError(u"Параметр «{}» должен быть текстовым.".format(name))
    return (p.AsString() or u"").strip()


def text_parameter(element, name, writable=False):
    params = element.GetParameters(name)
    if params.Count != 1:
        raise ValueError(u"Элемент {}: параметр экземпляра «{}», найдено {}."
                         .format(element.Id.Value, name, params.Count))
    parameter = params[0]
    if parameter.StorageType != DB.StorageType.String:
        raise ValueError(u"Элемент {}: параметр «{}» должен быть текстовым."
                         .format(element.Id.Value, name))
    if writable and parameter.IsReadOnly:
        raise ValueError(u"Элемент {}: параметр «{}» недоступен для записи."
                         .format(element.Id.Value, name))
    return parameter


def load_text(element, name):
    value = text_parameter(element, name).AsString() or u""
    if not value.strip():
        raise ValueError(u"Параметр нагрузки «{}» пуст.".format(name))
    return value


def write_load_text(doc, element, name, value):
    parameter = text_parameter(element, name, writable=True)
    result = parameter.Set(value)
    doc.Regenerate()
    actual = parameter.AsString() or u""
    if actual != value:
        raise RuntimeError(u"Элемент {}: не удалось записать «{}». Set: {}. "
                           u"Ожидалось: «{}». Получено: «{}»."
                           .format(element.Id.Value, name, result, value, actual))


def get_schema(create=False):
    schema = Schema.Lookup(SCHEMA_GUID)
    if schema is None and create:
        builder = SchemaBuilder(SCHEMA_GUID)
        builder.SetSchemaName("SSToolboxSchematicLoadV1")
        builder.SetReadAccessLevel(AccessLevel.Public)
        builder.SetWriteAccessLevel(AccessLevel.Public)
        for field in ("Anchor", "Source", "Slot"):
            builder.AddSimpleField(field, String)
        schema = builder.Finish()
    return schema


def tracked(element, schema):
    if schema is None:
        return None
    entity = element.GetEntity(schema)
    if not entity.IsValid():
        return None
    return tuple(entity.Get[String](schema.GetField(f)) for f in ("Anchor", "Source", "Slot"))


def collect_plan(doc, view, settings, detail_symbols, workset_id):
    issues, tasks = [], []
    # Only current document; model panels must belong to the configured workset.
    candidates = list(DB.FilteredElementCollector(doc).OfClass(DB.FamilyInstance)
                      .WherePasses(DB.ElementWorksetFilter(workset_id))
                      .WhereElementIsNotElementType())
    by_id = dict((e.Id.Value, e) for e in candidates if not e.ViewSpecific)
    outgoing = defaultdict(dict)
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        base = circuit.BaseEquipment
        if base is not None and base.Id.Value in by_id:
            for load in circuit.Elements:
                if load.Id != base.Id:
                    outgoing[base.Id.Value][load.UniqueId] = load
    panel_index = defaultdict(list)
    equipment_id = DB.ElementId(DB.BuiltInCategory.OST_ElectricalEquipment)
    for panel in candidates:
        if panel.ViewSpecific or (panel.Id.Value not in outgoing and
                                 (not panel.Category or panel.Category.Id != equipment_id)):
            continue
        try:
            address = read_address(panel, settings["model_address"], optional=True)
            if address:
                panel_index[address].append(panel)
        except ValueError as error:
            issues.append((panel.Id, u"{}".format(error)))
    details = sorted(DB.FilteredElementCollector(doc, view.Id)
                     .OfCategory(DB.BuiltInCategory.OST_DetailComponents)
                     .OfClass(DB.FamilyInstance).WhereElementIsNotElementType(),
                     key=lambda e: e.Id.Value)
    schema = get_schema()
    existing, slots = set(), defaultdict(set)
    owned = set()
    for element in details:
        data = tracked(element, schema)
        if data:
            anchor, source, slot = data
            if anchor and source:
                original_anchor = doc.GetElement(anchor)
                if original_anchor is None or original_anchor.OwnerViewId != view.Id:
                    raise ValueError(u"На виде есть скопированные или потерявшие панель обозначения SSToolbox. "
                                     u"Расстановка остановлена во избежание дубликатов; элемент {}."
                                     .format(element.Id.Value))
                existing.add((anchor, source))
                slots[anchor].add(int(slot))
                owned.add(element.Id.Value)
    panel_count, skipped = 0, 0
    for anchor in details:
        if anchor.Id.Value in owned:
            continue
        try:
            address = read_address(anchor, settings["view_address"], optional=True)
            if not address:
                continue
            matches = panel_index.get(address, [])
            if not matches:
                issues.append((anchor.Id, u"Адрес «{}»: панель в выбранном рабочем наборе не найдена.".format(address)))
                continue
            if len(matches) != 1:
                raise ValueError(u"Адрес «{}» неоднозначен: панелей {}.".format(address, len(matches)))
            panel_count += 1
            panel = matches[0]
            if not isinstance(anchor.Location, DB.LocationPoint):
                raise ValueError(u"У обозначения панели нет точки размещения.")
            loads = sorted(outgoing.get(panel.Id.Value, {}).values(), key=lambda e: e.Id.Value)
            if not loads:
                issues.append((anchor.Id, u"У панели нет непосредственно подключённых нагрузок в электрических цепях."))
            for load in loads:
                key = (anchor.UniqueId, load.UniqueId)
                if key in existing:
                    skipped += 1
                    continue
                try:
                    if not isinstance(load, DB.FamilyInstance):
                        raise ValueError(u"Нагрузка не является экземпляром семейства.")
                    model_family = load.Symbol.Family.Name
                    model_type = symbol_name(load.Symbol)
                    annotation = u""
                    if needs_annotation(settings["mappings"], model_family, model_type):
                        parameter = ugo_parameter(load, settings["ugo_param"])
                        annotation = annotation_value(doc, parameter.AsElementId())
                    family, type_name = mapping_for(settings["mappings"], model_family, model_type, annotation)
                    symbol = detail_symbols.get(family, {}).get(type_name)
                    if symbol is None:
                        raise ValueError(u"Не загружен точечный элемент узла «{} : {}».".format(family, type_name))
                    value = load_text(load, settings["load_source_param"])
                    slot = next_slot(slots[anchor.UniqueId])
                    dx, dy = offset(slot, settings)
                    # Paper millimetres -> view/model feet. X right, Y up.
                    x = DB.UnitUtils.ConvertToInternalUnits(dx * view.Scale, DB.UnitTypeId.Millimeters)
                    y = DB.UnitUtils.ConvertToInternalUnits(dy * view.Scale, DB.UnitTypeId.Millimeters)
                    point = anchor.Location.Point.Add(view.RightDirection.Multiply(x)).Add(view.UpDirection.Multiply(y))
                    tasks.append((anchor, load, symbol, point, slot, value))
                    slots[anchor.UniqueId].add(slot)
                    existing.add(key)
                except ValueError as error:
                    issues.append((load.Id, u"Панель {}: {}".format(address, error)))
        except ValueError as error:
            issues.append((anchor.Id, u"{}".format(error)))
    return tasks, issues, panel_count, skipped


def place(doc, view, tasks, settings):
    created = []
    with DB.Transaction(doc, u"Расставить нагрузки на схеме") as tx:
        if tx.Start() != DB.TransactionStatus.Started:
            raise RuntimeError(u"Не удалось начать транзакцию.")
        try:
            schema = get_schema(create=True)
            for anchor, load, symbol, point, slot, value in tasks:
                if not symbol.IsActive:
                    symbol.Activate()
                    doc.Regenerate()
                item = doc.Create.NewFamilyInstance(point, symbol, view)
                try:
                    write_load_text(doc, item, settings["load_target_param"], value)
                except (ValueError, RuntimeError) as error:
                    raise RuntimeError(u"Нагрузка модели {}: {}".format(load.Id.Value, error))
                entity = Entity(schema)
                for field, value in (("Anchor", anchor.UniqueId), ("Source", load.UniqueId), ("Slot", str(slot))):
                    entity.Set[String](schema.GetField(field), value)
                item.SetEntity(entity)
                created.append((item.Id, load.Id, anchor.Id))
            if tx.Commit() != DB.TransactionStatus.Committed:
                raise RuntimeError(u"Revit не подтвердил сохранение расстановки.")
        except Exception:
            if tx.GetStatus() == DB.TransactionStatus.Started:
                tx.RollBack()
            raise
    return created
