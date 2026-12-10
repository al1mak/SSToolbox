# -*- coding: utf-8 -*-


def merge_load_names(values):
    """Объединить списки через ;, сохранив порядок и регистр имён."""
    names = []
    seen = set()
    for value in values:
        for part in (value or u"").split(u";"):
            name = part.strip()
            if name and name not in seen:
                names.append(name)
                seen.add(name)
    return u"; ".join(names)
