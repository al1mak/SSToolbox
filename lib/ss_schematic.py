# -*- coding: utf-8 -*-
"""Drafting-view load placement. All writes are atomic."""
from collections import defaultdict

from pyrevit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem
from Autodesk.Revit.DB.ExtensibleStorage import Schema, SchemaBuilder, Entity, AccessLevel
from System import Guid, String

from ss_schematic_rules import mapping_for, offset, next_slot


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


def address_diagnostic(element, name):
    """Explain an address failure without silently switching project parameters."""
    params = element.GetParameters(name)
    if params.Count == 0:
        reason = u"нет параметра экземпляра «{}»".format(name)
    elif params.Count != 1:
        reason = u"параметр «{}» неоднозначен: {}".format(name, params.Count)
    elif params[0].StorageType != DB.StorageType.String:
        reason = u"параметр «{}» не текстовый".format(name)
    else:
        reason = u"параметр «{}» пуст".format(name)
    found = []
    for owner, label in ((element, u"экземпляр"), (element.Symbol, u"тип")):
        for param in owner.Parameters:
            param_name = param.Definition.Name
            if u"адрес" in param_name.lower() or u"address" in param_name.lower():
                found.append(u"{} ({})".format(param_name, label))
    if found:
        reason += u". Доступные параметры адреса: " + u"; ".join(sorted(set(found)))
    return reason


def collect_plan(doc, view, settings, detail_symbols, workset_id):
    issues, tasks = [], []
    diagnostics = {"model_instances": 0, "model_panels": 0, "model_addressed": 0,
                   "circuits": 0, "view_instances": 0, "view_details": 0,
                   "view_addressed": 0, "owned": 0, "samples": [], "messages": []}
    # Only current document; model panels must belong to the configured workset.
    candidates = list(DB.FilteredElementCollector(doc).OfClass(DB.FamilyInstance)
                      .WherePasses(DB.ElementWorksetFilter(workset_id))
                      .WhereElementIsNotElementType())
    by_id = dict((e.Id.Value, e) for e in candidates if not e.ViewSpecific)
    diagnostics["model_instances"] = len(by_id)
    outgoing = defaultdict(dict)
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        base = circuit.BaseEquipment
        if base is not None and base.Id.Value in by_id:
            diagnostics["circuits"] += 1
            for load in circuit.Elements:
                if load.Id != base.Id:
                    outgoing[base.Id.Value][load.UniqueId] = load
    panel_index = defaultdict(list)
    equipment_id = DB.ElementId(DB.BuiltInCategory.OST_ElectricalEquipment)
    for panel in candidates:
        if panel.ViewSpecific or (panel.Id.Value not in outgoing and
                                 (not panel.Category or panel.Category.Id != equipment_id)):
            continue
        diagnostics["model_panels"] += 1
        try:
            address = read_address(panel, settings["model_address"], optional=True)
            if address:
                panel_index[address].append(panel)
                diagnostics["model_addressed"] += 1
            else:
                diagnostics.setdefault("model_samples", []).append(panel)
        except ValueError as error:
            issues.append((panel.Id, u"{}".format(error)))
    view_instances = sorted(DB.FilteredElementCollector(doc, view.Id)
                            .OfClass(DB.FamilyInstance).WhereElementIsNotElementType(),
                            key=lambda e: e.Id.Value)
    diagnostics["view_instances"] = len(view_instances)
    detail_id = DB.ElementId(DB.BuiltInCategory.OST_DetailComponents)
    details = [e for e in view_instances if e.Category and e.Category.Id == detail_id]
    diagnostics["view_details"] = len(details)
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
    diagnostics["owned"] = len(owned)
    sample_keys = set()
    def sample(element, reason):
        # One representative per family/type/reason; keep large drawings readable.
        key = (element.Symbol.Family.Name, symbol_name(element.Symbol), reason)
        if key not in sample_keys and len(diagnostics["samples"]) < 20:
            sample_keys.add(key)
            diagnostics["samples"].append((element.Id, u"{} : {} | {} | {}".format(
                key[0], key[1], element.Category.Name if element.Category else u"без категории", reason)))
    panel_count, skipped = 0, 0
    for anchor in details:
        if anchor.Id.Value in owned:
            continue
        try:
            address = read_address(anchor, settings["view_address"], optional=True)
            if not address:
                sample(anchor, address_diagnostic(anchor, settings["view_address"]))
                continue
            diagnostics["view_addressed"] += 1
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
                    family, type_name = mapping_for(settings["mappings"], load.Symbol.Family.Name, symbol_name(load.Symbol))
                    symbol = detail_symbols.get(family, {}).get(type_name)
                    if symbol is None:
                        raise ValueError(u"Не загружен точечный элемент узла «{} : {}».".format(family, type_name))
                    slot = next_slot(slots[anchor.UniqueId])
                    dx, dy = offset(slot, settings)
                    # Paper millimetres -> view/model feet. X right, Y up.
                    x = DB.UnitUtils.ConvertToInternalUnits(dx * view.Scale, DB.UnitTypeId.Millimeters)
                    y = DB.UnitUtils.ConvertToInternalUnits(dy * view.Scale, DB.UnitTypeId.Millimeters)
                    point = anchor.Location.Point.Add(view.RightDirection.Multiply(x)).Add(view.UpDirection.Multiply(y))
                    tasks.append((anchor, load, symbol, point, slot))
                    slots[anchor.UniqueId].add(slot)
                    existing.add(key)
                except ValueError as error:
                    issues.append((load.Id, u"Панель {}: {}".format(address, error)))
        except ValueError as error:
            issues.append((anchor.Id, u"{}".format(error)))
    for element in view_instances:
        if element.Category and element.Category.Id != detail_id:
            sample(element, u"не «Элемент узла» — не участвует в поиске панелей схемы")
    for element in diagnostics.pop("model_samples", []):
        if len(diagnostics["samples"]) >= 20:
            break
        sample(element, u"Модель: " + address_diagnostic(element, settings["model_address"]))
    messages = diagnostics["messages"]
    if not details:
        messages.append(u"На активном виде нет экземпляров категории «Элементы узлов». "
                        u"Модельное семейство не заменяет обозначение панели на чертёжном виде.")
    elif not diagnostics["view_addressed"] and not panel_count:
        messages.append(u"На схеме не найдено новых обозначений с заполненным текстовым параметром «{}». "
                        u"Проверьте точное имя параметра в настройках и адрес у панели на схеме."
                        .format(settings["view_address"]))
    if not diagnostics["model_instances"]:
        messages.append(u"В рабочем наборе «{}» нет экземпляров семейств модели.".format(settings["workset"]))
    elif not diagnostics["model_addressed"]:
        messages.append(u"В рабочем наборе «{}» нет модельных панелей с заполненным текстовым параметром «{}»."
                        .format(settings["workset"], settings["model_address"]))
    if not tasks and not skipped:
        messages.append(u"Для расстановки нужны: обозначение панели на схеме с адресом → панель модели "
                        u"с тем же адресом в выбранном рабочем наборе → подключённая электрической цепью нагрузка "
                        u"→ соответствие семейства и типа в настройках. Просто поставить семейство в модели недостаточно.")
    return tasks, issues, panel_count, skipped, diagnostics


def place(doc, view, tasks):
    created = []
    with DB.Transaction(doc, u"Расставить нагрузки на схеме") as tx:
        if tx.Start() != DB.TransactionStatus.Started:
            raise RuntimeError(u"Не удалось начать транзакцию.")
        try:
            schema = get_schema(create=True)
            for anchor, load, symbol, point, slot in tasks:
                if not symbol.IsActive:
                    symbol.Activate()
                    doc.Regenerate()
                item = doc.Create.NewFamilyInstance(point, symbol, view)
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
