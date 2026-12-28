# -*- coding: utf-8 -*-
import io
import json
import os
import traceback

from pyrevit import DB, EXEC_PARAMS, HOST_APP, forms, script
from ss_schematic import collect_symbols, collect_plan, place, collect_ugo_options
from ss_schematic_rules import (number, validate_rows, row_key, row_filter, annotation_label, UGO_FAMILY)

TITLE = u"Расставить нагрузки"
FIELDS = (
    ("view_address", u"Сопоставление панелей: параметр адреса на схеме", u"Sminex_адрес устройства"),
    ("model_address", u"Сопоставление панелей: параметр адреса в модели", u"Sminex_адрес устройства"),
    ("load_source_param", u"Перенос нагрузки: откуда читать в модели (параметр экземпляра)", u"SMNX_Имя нагрузки"),
    ("load_target_param", u"Перенос нагрузки: куда записывать на схеме (параметр экземпляра)", u"SMNX_Адрес устройства"),
    ("ugo_param", u"Имя параметра УГО для семейства задания смежников", u"УГО"),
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
    def __init__(self, settings, model, detail, worksets, doc):
        forms.WPFWindow.__init__(self, script.get_bundle_file("Settings.xaml"))
        from System.Windows import Thickness
        from System.Windows.Controls import TextBlock, TextBox
        self.result = None
        self.model, self.detail, self.worksets = model, detail, worksets
        self.doc = doc
        self.ugo_options, self.ugo_errors = {}, set()
        self.ugo_tokens = [u""]
        self.ugo_param_name = None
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
        self.model_type.SelectionChanged += self.model_type_changed
        self.detail_type.SelectionChanged += self.selection_changed
        self.ugo_box.SelectionChanged += self.selection_changed
        self.fields["ugo_param"].LostFocus += self.reload_ugo
        self.reload_ugo(None, None)
        self.refresh()
        if self.rows:
            self.mapping_list.SelectedIndex = 0
            self.edit_click(None, None)

    def editor_row(self):
        row = [box.SelectedItem for box in (self.model_family, self.model_type,
                                           self.detail_family, self.detail_type)]
        if row[0] == UGO_FAMILY and self.ugo_box.SelectedIndex > 0:
            row.append(self.ugo_tokens[self.ugo_box.SelectedIndex])
        return row

    def ugo_choices(self, type_name):
        if type_name != u"*":
            return self.ugo_options.get(type_name, {})
        choices = {}
        for values in self.ugo_options.values():
            choices.update(values)
        return choices

    def reload_ugo(self, sender, args):
        name = self.fields["ugo_param"].Text.strip()
        if name != self.ugo_param_name:
            token = row_filter(self.editor_row())
            self.ugo_options, self.ugo_errors = collect_ugo_options(self.doc, self.model.get(UGO_FAMILY, {}), name)
            self.ugo_param_name = name
            self.model_type_changed(None, None)
            self.select_ugo(token)

    def select_ugo(self, token):
        if not token:
            self.ugo_box.SelectedIndex = 0
        else:
            if token not in self.ugo_tokens:
                labels = list(self.ugo_box.ItemsSource)
                self.ugo_tokens.append(token)
                self.ugo_box.ItemsSource = labels + [u"Недоступно: " + annotation_label(token)]
            self.ugo_box.SelectedIndex = self.ugo_tokens.index(token)

    def model_type_changed(self, sender, args):
        from System.Windows import Visibility
        enabled = self.model_family.SelectedItem == UGO_FAMILY
        self.ugo_panel.Visibility = Visibility.Visible if enabled else Visibility.Collapsed
        choices = self.ugo_choices(self.model_type.SelectedItem) if enabled else {}
        self.ugo_tokens = [u""] + sorted(choices, key=lambda token: choices[token])
        self.ugo_box.ItemsSource = [u"Без фильтра"] + [choices[t] for t in self.ugo_tokens[1:]]
        self.ugo_box.SelectedIndex = 0
        self.selection_changed(None, None)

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
        if self.model_family.SelectedItem == UGO_FAMILY and not self.ugo_choices(self.model_type.SelectedItem):
            self.hint_text.Text += u" Нет доступных УГО. " + u"; ".join(sorted(self.ugo_errors))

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
                index = next((i for i, old in enumerate(rows) if row_key(old) == row_key(row)), None)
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
        self.model_type_changed(None, None)

    def detail_changed(self, sender, args):
        types = sorted(self.detail.get(self.detail_family.SelectedItem, {}))
        self.detail_type.ItemsSource = types
        self.detail_type.SelectedItem = types[0] if len(types) == 1 else None
        self.selection_changed(None, None)

    def refresh(self):
        self.mapping_list.ItemsSource = [u"{} : {}{}  →  {} : {}".format(
            row[0], row[1], u" | УГО: " + annotation_label(row_filter(row)) if row_filter(row) else u"",
            row[2], row[3]) for row in self.rows]

    def add_click(self, sender, args):
        row = self.editor_row()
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
        row = self.rows[index]
        family, typ, target, target_type = row[:4]
        self.editing_index = index
        self.model_family.SelectedItem = family
        self.model_type.SelectedItem = typ
        self.detail_family.SelectedItem = target
        self.detail_type.SelectedItem = target_type
        self.select_ugo(row_filter(row))
        self.selection_changed(None, None)

    def replace_click(self, sender, args):
        index = self.mapping_list.SelectedIndex
        if index < 0:
            return
        row = self.editor_row()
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
            if not values["load_source_param"] or not values["load_target_param"]:
                raise ValueError(u"Укажите параметры источника и назначения для переноса нагрузки.")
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
            if any(row_filter(r) for r in rows) and not values["ugo_param"]:
                raise ValueError(u"Укажите имя параметра УГО (по умолчанию «УГО»).")
            for row in rows:
                family, typ, target, target_type = row[:4]
                if family not in self.model or (typ != u"*" and typ not in self.model[family]):
                    raise ValueError(u"Семейство/тип модели больше не доступны: {} : {}.".format(family, typ))
                if target_type not in self.detail.get(target, {}):
                    raise ValueError(u"Загрузите точечный элемент узла {} : {}.".format(target, target_type))
                if row_filter(row) and row_filter(row) not in self.ugo_choices(typ):
                    raise ValueError(u"УГО «{}» недоступно для выбранного типа модели. Выберите значение заново."
                                     .format(annotation_label(row_filter(row))))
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
        window = SettingsWindow(settings, model, detail, worksets, doc)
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
    if not settings["load_source_param"].strip() or not settings["load_target_param"].strip():
        forms.alert(u"Через Shift+клик задайте параметры переноса нагрузки из модели на схему.", title=TITLE)
        return
    tasks, issues, panel_count, skipped = collect_plan(doc, view, settings, detail, worksets[settings["workset"]])
    created = place(doc, view, tasks, settings) if tasks else []
    output = script.get_output()
    output.set_title(TITLE)
    print(u"Вид: {}. Сопоставлено панелей: {}. К размещению: {}. Размещено: {}. Уже размещено: {}. Замечаний/пропусков: {}. Ошибок записи: 0."
          .format(escape(view.Name), panel_count, len(tasks), len(created), skipped, len(issues)))
    if not created:
        print(u"Модель не изменена.")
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
