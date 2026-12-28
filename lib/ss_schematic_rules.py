# -*- coding: utf-8 -*-
"""Pure rules for schematic mapping and layout (no Revit imports)."""
import math
import json

UGO_FAMILY = u"SMNX_EF_э_КР (задание смежников)"


def annotation_token(family, type_name):
    return json.dumps([family, type_name], ensure_ascii=True)


def annotation_label(token):
    if not token:
        return u"Без фильтра"
    names = json.loads(token)
    if not isinstance(names, list) or len(names) != 2 or not all(isinstance(n, type(u"")) and n for n in names):
        raise ValueError(u"Неверно сохранён фильтр УГО. Выберите значение заново.")
    return u"{} : {}".format(*names)


def row_filter(row):
    return row[4] if len(row) == 5 else u""


def row_key(row):
    return tuple(row[:2]) + (row_filter(row),)


def needs_annotation(rows, family, type_name):
    return family == UGO_FAMILY and any(r[0] == family and r[1] in (u"*", type_name) and row_filter(r) for r in rows)


def number(value):
    result = float(value.replace(u",", u".") if hasattr(value, "replace") else value)
    if math.isnan(result) or math.isinf(result):
        raise ValueError(u"Смещения должны быть конечными числами.")
    return result


def offset(slot, settings):
    return (number(settings["offset_x"]) + slot * number(settings["step_x"]),
            number(settings["offset_y"]) + slot * number(settings["step_y"]))


def mapping_for(rows, family, type_name, annotation=u""):
    candidates = [r for r in rows if r[0] == family and r[1] in (type_name, u"*")
                  and (not row_filter(r) or row_filter(r) == annotation)]
    priority = lambda r: (r[1] == type_name, bool(row_filter(r)))
    best = max([priority(r) for r in candidates]) if candidates else None
    matches = [r for r in candidates if priority(r) == best]
    if len(matches) != 1:
        raise ValueError(u"Для «{} : {}» найдено соответствий: {}. Уточните настройки."
                         .format(family, type_name, len(matches)))
    return matches[0][2], matches[0][3]


def validate_rows(rows):
    keys = set()
    for row in rows:
        if len(row) not in (4, 5) or not all(row[:4]):
            raise ValueError(u"В каждой строке соответствий заполните все четыре поля.")
        if len(row) == 5 and not isinstance(row[4], (str, type(u""))):
            raise ValueError(u"Фильтр УГО сохранён в неверном формате.")
        if row_filter(row):
            if row[0] != UGO_FAMILY:
                raise ValueError(u"Фильтр УГО применяется только к семейству задания смежников.")
            annotation_label(row_filter(row))
        key = row_key(row)
        if key in keys:
            raise ValueError(u"Повторное соответствие для «{} : {}», УГО: {}."
                             .format(row[0], row[1], annotation_label(row_filter(row))))
        keys.add(key)


def next_slot(used):
    slot = 0
    while slot in used:
        slot += 1
    return slot
