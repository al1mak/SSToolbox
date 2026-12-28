# -*- coding: utf-8 -*-
import io
import json
import os
import traceback

from pyrevit import DB, EXEC_PARAMS, HOST_APP, forms, script
from ss_schematic import collect_symbols, collect_plan, place
from ss_schematic_rules import number, validate_rows

TITLE = u"Расставить нагрузки"
FIELDS = (
    ("view_address", u"Параметр адреса на схеме", u"Sminex_адрес устройства"),
    ("model_address", u"Параметр адреса в модели", u"Sminex_адрес устройства"),
    ("offset_x", u"От панели до первой нагрузки: X, мм на листе", u"30"),
    ("offset_y", u"От панели до первой нагрузки: Y, мм на листе", u"0"),
    ("step_x", u"Между нагрузками: шаг X, мм на листе", u"20"),
    ("step_y", u"Между нагрузками: шаг Y, мм на листе", u"0"),
)


def catalog():
    import ss_schematic
    path = os.path.join(os.path.dirname(ss_schematic.__file__), "ss_schematic_catalog.json")
    with io.open(path, encoding="utf-8") as stream:
        return json.load(stream)


class SettingsWindow(forms.WPFWindow):
    def __init__(self, settings, model, detail, worksets):
        forms.WPFWindow.__init__(self, script.get_bundle_file("Settings.xaml"))
        from System.Windows import Thickness
        from System.Windows.Controls import TextBlock, TextBox
        self.result = None
        self.model, self.detail, self.worksets = model, detail, worksets
        self.rows = [list(row) for row in settings["mappings"]]
        self.editing_index = None
        self.fields = {}
        self.suggestions = catalog()
        for key, label, default in FIELDS:
            caption = TextBlock(Text=label, Margin=Thickness(0, 0, 0, 4))
            box = TextBox(Text=settings[key], MinHeight=28, Margin=Thickness(0, 0, 0, 8))
            self.fields_panel.Children.Add(caption)
            self.fields_panel.Children.Add(box)
            self.fields[key] = box
        self.workset_box.ItemsSource = sorted(worksets)
        if settings["workset"] in worksets:
            self.workset_box.SelectedItem = settings["workset"]
        self.model_family.ItemsSource = sorted(model)
        self.detail_family.ItemsSource = sorted(detail)
        self.model_family.SelectionChanged += self.model_changed
        self.detail_family.SelectionChanged += self.detail_changed
        self.model_type.SelectionChanged += self.selection_changed
        self.detail_type.SelectionChanged += self.selection_changed
        self.refresh()
        if self.rows:
            self.mapping_list.SelectedIndex = 0
            self.edit_click(None, None)

    def editor_row(self):
        return [box.SelectedItem for box in (self.model_family, self.model_type,
                                             self.detail_family, self.detail_type)]

    def selection_changed(self, sender, args):
        self.error_text.Text = u""
        if all(self.editor_row()):
            self.hint_text.Text = u"Соответствие выбрано. Кнопка «Сохранить» сохранит его вместе с остальными настройками."
        elif self.model_family.SelectedItem is not None:
            targets = self.suggestions.get(self.model_family.SelectedItem, [])
            self.hint_text.Text = (u"Выберите семейство и тип схемы. Варианты из справочника: "
                                   + (u"; ".join(targets) if targets else u"не указаны"))
        else:
            self.hint_text.Text = u"Выберите соответствие; «Добавить» позволяет собрать несколько строк перед сохранением."

    def clear_editor(self):
        self.editing_index = None
        for box in (self.model_family, self.model_type, self.detail_family, self.detail_type):
            box.SelectedItem = None
        self.selection_changed(None, None)

    def rows_to_save(self):
        rows = [list(row) for row in self.rows]
        row = self.editor_row()
        if any(row):
            if not all(row):
                raise ValueError(u"Завершите выбор: семейство и тип модели, семейство и тип схемы.")
            index = self.editing_index
            if index is None:
                index = next((i for i, old in enumerate(rows) if old[:2] == row[:2]), None)
            if index is None:
                rows.append(row)
            else:
                rows[index] = row
        validate_rows(rows)
        return rows

    def model_changed(self, sender, args):
        family = self.model_family.SelectedItem
        self.model_type.ItemsSource = [u"*"] + sorted(self.model.get(family, {}))
        self.model_type.SelectedItem = u"*"
        targets = self.suggestions.get(family, [])
        loaded = [name for name in targets if name in self.detail]
        self.detail_family.SelectedItem = loaded[0] if len(loaded) == 1 else None
        self.selection_changed(None, None)

    def detail_changed(self, sender, args):
        types = sorted(self.detail.get(self.detail_family.SelectedItem, {}))
        self.detail_type.ItemsSource = types
        self.detail_type.SelectedItem = types[0] if len(types) == 1 else None
        self.selection_changed(None, None)

    def refresh(self):
        self.mapping_list.ItemsSource = [u"{} : {}  →  {} : {}".format(*row) for row in self.rows]

    def add_click(self, sender, args):
        row = [box.SelectedItem for box in (self.model_family, self.model_type, self.detail_family, self.detail_type)]
        try:
            validate_rows(self.rows + [row])
        except ValueError as error:
            self.error_text.Text = u"{}".format(error)
            return
        self.rows.append(row)
        self.refresh()
        self.clear_editor()

    def remove_click(self, sender, args):
        index = self.mapping_list.SelectedIndex
        if index >= 0:
            del self.rows[index]
            self.refresh()
            self.clear_editor()

    def edit_click(self, sender, args):
        index = self.mapping_list.SelectedIndex
        if index < 0:
            return
        family, typ, target, target_type = self.rows[index]
        self.editing_index = index
        self.model_family.SelectedItem = family
        self.model_type.SelectedItem = typ
        self.detail_family.SelectedItem = target
        self.detail_type.SelectedItem = target_type
        self.selection_changed(None, None)

    def replace_click(self, sender, args):
        index = self.mapping_list.SelectedIndex
        if index < 0:
            return
        row = [box.SelectedItem for box in (self.model_family, self.model_type, self.detail_family, self.detail_type)]
        rows = list(self.rows)
        rows[index] = row
        try:
            validate_rows(rows)
        except ValueError as error:
            self.error_text.Text = u"{}".format(error)
            return
        self.rows = rows
        self.refresh()
        self.clear_editor()

    def save_click(self, sender, args):
        try:
            values = dict((key, box.Text.strip()) for key, box in self.fields.items())
            if not values["view_address"] or not values["model_address"]:
                raise ValueError(u"Укажите оба параметра адреса.")
            for key in ("offset_x", "offset_y", "step_x", "step_y"):
                number(values[key])
            if number(values["step_x"]) == 0 and number(values["step_y"]) == 0:
                raise ValueError(u"Хотя бы один шаг между нагрузками должен отличаться от нуля.")
            if number(values["offset_x"]) == 0 and number(values["offset_y"]) == 0:
                raise ValueError(u"Задайте ненулевое смещение от панели.")
            values["workset"] = self.workset_box.SelectedItem
            if values["workset"] is None:
                raise ValueError(u"Выберите рабочий набор.")
            rows = self.rows_to_save()
            for family, typ, target, target_type in rows:
                if family not in self.model or (typ != u"*" and typ not in self.model[family]):
                    raise ValueError(u"Семейство/тип модели больше не доступны: {} : {}.".format(family, typ))
                if target_type not in self.detail.get(target, {}):
                    raise ValueError(u"Загрузите точечный элемент узла {} : {}.".format(target, target_type))
            values["mappings"] = rows
            self.result = values
            self.Close()
        except ValueError as error:
            self.error_text.Text = u"{}".format(error)

    def cancel_click(self, sender, args):
        self.Close()


def escape(value):
    return value.replace(u"&", u"&amp;").replace(u"<", u"&lt;").replace(u">", u"&gt;")


def main():
    uidoc = HOST_APP.uidoc
    doc = uidoc.Document if uidoc else None
    if doc is None or doc.IsFamilyDocument or doc.IsReadOnly or doc.IsLinked:
        forms.alert(u"Откройте доступный для записи проект Revit.", title=TITLE)
        return
    worksets = dict((w.Name, w.Id) for w in DB.FilteredWorksetCollector(doc).OfKind(DB.WorksetKind.UserWorkset))
    if not worksets:
        forms.alert(u"В проекте нет пользовательских рабочих наборов.", title=TITLE)
        return
    config = script.get_config()
    settings = dict((key, config.get_option(key, default)) for key, _, default in FIELDS)
    settings["workset"] = config.get_option("workset", u"2_СПА")
    settings["mappings"] = json.loads(config.get_option("mappings_json", "[]"))
    model, detail = collect_symbols(doc)
    if EXEC_PARAMS.config_mode:
        window = SettingsWindow(settings, model, detail, worksets)
        window.ShowDialog()
        if window.result is not None:
            for key, value in window.result.items():
                if key != "mappings":
                    config.set_option(key, value)
            config.set_option("mappings_json", json.dumps(window.result["mappings"], ensure_ascii=True))
            script.save_config()
            forms.alert(u"Настройки расстановки сохранены. Соответствий: {}."
                        .format(len(window.result["mappings"])), title=TITLE)
        return
    view = uidoc.ActiveView
    if view is None or view.IsTemplate or view.ViewType != DB.ViewType.DraftingView:
        forms.alert(u"Откройте чертёжный вид со схемой и расставленными панелями.", title=TITLE)
        return
    if settings["workset"] not in worksets or not settings["mappings"]:
        forms.alert(u"Через Shift+клик выберите рабочий набор и добавьте соответствия семейств и типов.", title=TITLE)
        return
    validate_rows(settings["mappings"])
    tasks, issues, panel_count, skipped, diagnostics = collect_plan(doc, view, settings, detail, worksets[settings["workset"]])
    created = place(doc, view, tasks) if tasks else []
    output = script.get_output()
    output.set_title(TITLE)
    print(u"Вид: {}. Сопоставлено панелей: {}. К размещению: {}. Размещено: {}. Уже размещено: {}. Замечаний/пропусков: {}. Ошибок записи: 0."
          .format(escape(view.Name), panel_count, len(tasks), len(created), skipped, len(issues)))
    if not created:
        print(u"Модель не изменена.")
    print(u"Поиск на схеме: экземпляров семейств {} → элементов узлов {} → с заполненным адресом {}. "
          u"Ранее созданных командой обозначений: {}."
          .format(diagnostics["view_instances"], diagnostics["view_details"],
                  diagnostics["view_addressed"], diagnostics["owned"]))
    print(u"Поиск в модели, рабочий набор «{}»: экземпляров {} → кандидатов в панели {} → с адресом {}. "
          u"Цепей от панелей рабочего набора: {}."
          .format(escape(settings["workset"]), diagnostics["model_instances"], diagnostics["model_panels"],
                  diagnostics["model_addressed"], diagnostics["circuits"]))
    print(u"Параметр адреса схемы: «{}». Параметр адреса модели: «{}»."
          .format(escape(settings["view_address"]), escape(settings["model_address"])))
    for message in diagnostics["messages"]:
        print(escape(message))
    if diagnostics["samples"]:
        print(u"Примеры исключённых из поиска элементов (до 20 различных вариантов):")
        for eid, message in diagnostics["samples"]:
            print(u"{} | {}".format(output.linkify(eid), escape(message)))
    for item_id, load_id, anchor_id in created:
        print(u"Размещён {} | нагрузка {} | панель на схеме {}".format(
            output.linkify(item_id), output.linkify(load_id), output.linkify(anchor_id)))
    for eid, message in issues:
        print(u"Пропуск {}: {}".format(output.linkify(eid), escape(message)))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        forms.alert(u"Расстановка прервана. Если запись началась, вся расстановка этого запуска отменена.\n\n{}: {}"
                    .format(type(error).__name__, error), title=TITLE,
                    expanded=traceback.format_exc(), warn_icon=True)
