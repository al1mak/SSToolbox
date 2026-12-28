# -*- coding: utf-8 -*-
"""Pure rules for schematic mapping and layout (no Revit imports)."""
import math


def number(value):
    result = float(value.replace(u",", u".") if hasattr(value, "replace") else value)
    if math.isnan(result) or math.isinf(result):
        raise ValueError(u"Смещения должны быть конечными числами.")
    return result


def offset(slot, settings):
    return (number(settings["offset_x"]) + slot * number(settings["step_x"]),
            number(settings["offset_y"]) + slot * number(settings["step_y"]))


def mapping_for(rows, family, type_name):
    exact = [r for r in rows if r[0] == family and r[1] == type_name]
    matches = exact or [r for r in rows if r[0] == family and r[1] == u"*"]
    if len(matches) != 1:
        raise ValueError(u"Для «{} : {}» найдено соответствий: {}. Уточните настройки."
                         .format(family, type_name, len(matches)))
    return matches[0][2], matches[0][3]


def validate_rows(rows):
    keys = set()
    for row in rows:
        if len(row) != 4 or not all(row):
            raise ValueError(u"В каждой строке соответствий заполните все четыре поля.")
        key = tuple(row[:2])
        if key in keys:
            raise ValueError(u"Повторное соответствие для «{} : {}».".format(*key))
        keys.add(key)


def next_slot(used):
    slot = 0
    while slot in used:
        slot += 1
    return slot
