# -*- coding: utf-8 -*-

import traceback

from pyrevit import DB, EXEC_PARAMS, HOST_APP, forms, script

from ss_load_names import merge_load_names


TITLE = u"Собрать нагрузки"


def collect_symbols(doc):
    families = {}
    for symbol in DB.FilteredElementCollector(doc).OfClass(DB.FamilySymbol):
        parameter = symbol.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
        name = parameter.AsString() if parameter else None
        if name:
            families.setdefault(symbol.Family.Name, {})[name] = symbol
    return families


class SettingsWindow(forms.WPFWindow):
    def __init__(self, families, parameter_name, family_name, type_name):
        forms.WPFWindow.__init__(self, script.get_bundle_file("Settings.xaml"))
        self.result = None
        self.families = families
        self.load_param.Text = parameter_name
        self.family_box.ItemsSource = sorted(families)
        self.family_box.SelectionChanged += self.family_changed
        if family_name in families:
            self.family_box.SelectedItem = family_name
            if type_name in families[family_name]:
                self.type_box.SelectedItem = type_name

    def family_changed(self, sender, args):
        family = self.family_box.SelectedItem
        self.type_box.ItemsSource = sorted(self.families.get(family, {}))
        self.type_box.SelectedIndex = -1
        self.error_text.Text = u""

    def save_click(self, sender, args):
        parameter = self.load_param.Text.strip()
        family = self.family_box.SelectedItem
        type_name = self.type_box.SelectedItem
        if not parameter or family is None or type_name is None:
            self.error_text.Text = u"Заполните параметр, выберите семейство и его типоразмер."
            return
        self.result = (parameter, family, type_name)
        self.Close()

    def cancel_click(self, sender, args):
        self.Close()


def read_text(element, name, writable=False):
    parameters = element.GetParameters(name)
    if parameters.Count != 1:
        raise ValueError(u"Параметр «{}»: найдено {}. Требуется один параметр экземпляра."
                         .format(name, parameters.Count))
    parameter = parameters[0]
    if parameter.StorageType != DB.StorageType.String:
        raise ValueError(u"Параметр «{}» должен быть текстовым.".format(name))
    if writable and parameter.IsReadOnly:
        raise ValueError(u"Параметр «{}» недоступен для записи.".format(name))
    return parameter, parameter.AsString() or u""


def escape(value):
    return value.replace(u"&", u"&amp;").replace(u"<", u"&lt;").replace(u">", u"&gt;")


def main():
    config = script.get_config()
    parameter_name = config.get_option("load_param", u"SMNX_Имя нагрузки")
    target_type = config.get_option("target_type", u"Ам-4")
    target_family = config.get_option("target_family", u"")
    uidoc = HOST_APP.uidoc
    doc = uidoc.Document if uidoc else None
    if doc is None or doc.IsFamilyDocument or doc.IsReadOnly or doc.IsLinked:
        forms.alert(u"Откройте доступный для записи проект Revit.", title=TITLE)
        return
    families = collect_symbols(doc)
    if not families:
        forms.alert(u"В проекте нет загруженных семейств с типоразмерами.", title=TITLE)
        return
    configured = (target_family in families
                  and target_type in families[target_family] and parameter_name.strip())
    if EXEC_PARAMS.config_mode or not configured:
        window = SettingsWindow(families, parameter_name, target_family, target_type)
        window.ShowDialog()
        if window.result is None:
            return
        parameter_name, target_family, target_type = window.result
        config.set_option("load_param", parameter_name)
        config.set_option("target_family", target_family)
        config.set_option("target_type", target_type)
        script.save_config()
        if EXEC_PARAMS.config_mode:
            return
    target_symbol = families[target_family][target_type]
    elements = sorted((doc.GetElement(eid) for eid in uidoc.Selection.GetElementIds()),
                      key=lambda element: element.Id.Value)
    if len(elements) < 2:
        forms.alert(u"Выделите один «{}» и устройства-источники.".format(target_type), title=TITLE)
        return
    targets = []
    for element in elements:
        if isinstance(element, DB.FamilyInstance):
            if element.Symbol.Id == target_symbol.Id:
                targets.append(element)
    if len(targets) != 1:
        forms.alert(u"В выделении должен быть ровно один экземпляр «{} : {}». Найдено: {}."
                    .format(target_family, target_type, len(targets)), title=TITLE)
        return
    target = targets[0]
    try:
        parameter, old_value = read_text(target, parameter_name, writable=True)
    except ValueError as error:
        forms.alert(u"Получатель {}: {}".format(target.Id.Value, error), title=TITLE)
        return

    values = [old_value]
    issues = []
    processed = 0
    for element in elements:
        if element.Id == target.Id:
            continue
        try:
            if not isinstance(element, DB.FamilyInstance):
                raise ValueError(u"Элемент не является экземпляром семейства текущего проекта.")
            _, value = read_text(element, parameter_name)
            if not merge_load_names([value]):
                raise ValueError(u"Имя нагрузки пустое.")
            values.append(value)
            processed += 1
        except ValueError as error:
            issues.append((element.Id, u"{}".format(error)))

    new_value = merge_load_names(values)
    changed = False
    if processed and new_value != old_value:
        with DB.Transaction(doc, TITLE) as transaction:
            if transaction.Start() != DB.TransactionStatus.Started:
                raise RuntimeError(u"Не удалось начать транзакцию.")
            try:
                set_result = parameter.Set(new_value)
                doc.Regenerate()
                actual_value = parameter.AsString() or u""
                if actual_value != new_value:
                    raise RuntimeError(
                        u"Параметр «{}» получателя {} не сохранил требуемый список.\n"
                        u"Результат Set: {}.\nОжидалось: «{}».\nПолучено: «{}».\n"
                        u"Операция отменена."
                        .format(parameter_name, target.Id.Value, set_result,
                                new_value, actual_value))
                if transaction.Commit() != DB.TransactionStatus.Committed:
                    raise RuntimeError(u"Revit не сохранил транзакцию.")
                changed = True
            except Exception:
                if transaction.GetStatus() == DB.TransactionStatus.Started:
                    transaction.RollBack()
                raise

    output = script.get_output()
    output.set_title(TITLE)
    print(u"Выделено: {}. Обработано источников: {}. Пропущено: {}. Изменено получателей: {}. Ошибок записи: 0."
          .format(len(elements), processed, len(issues), int(changed)))
    print(u"Получатель: {}. {}".format(output.linkify(target.Id),
          u"Список дополнен." if changed else u"Модель не изменена."))
    print(u"Имя нагрузки: {}".format(escape(new_value if changed else old_value)))
    for element_id, reason in issues:
        print(u"Пропуск {}: {}".format(output.linkify(element_id), escape(reason)))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Диагностика доступна в самом диалоге, даже если вывод pyRevit скрыт.
        details = traceback.format_exc()
        forms.alert(
            u"Не удалось завершить сбор нагрузок.\n\n{}: {}\n\n"
            u"Полная диагностика — в разделе «Подробности» этого окна."
            .format(type(error).__name__, error),
            title=TITLE, expanded=details, warn_icon=True)
