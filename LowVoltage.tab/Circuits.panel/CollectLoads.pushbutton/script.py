# -*- coding: utf-8 -*-

from pyrevit import DB, EXEC_PARAMS, HOST_APP, forms, script

from ss_load_names import merge_load_names


TITLE = u"Собрать нагрузки"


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
    if EXEC_PARAMS.config_mode:
        parameter_name = forms.ask_for_string(
            default=parameter_name, prompt=u"Имя текстового параметра экземпляра", title=TITLE)
        if parameter_name is None:
            return
        target_type = forms.ask_for_string(
            default=target_type, prompt=u"Точное имя типоразмера получателя (регистр не учитывается)",
            title=TITLE)
        if target_type is None:
            return
        if not parameter_name.strip() or not target_type.strip():
            forms.alert(u"Имя параметра и типоразмер не должны быть пустыми.", title=TITLE)
            return
        config.set_option("load_param", parameter_name.strip())
        config.set_option("target_type", target_type.strip())
        script.save_config()
        return

    uidoc = HOST_APP.uidoc
    doc = uidoc.Document if uidoc else None
    if doc is None or doc.IsFamilyDocument or doc.IsReadOnly or doc.IsLinked:
        forms.alert(u"Откройте доступный для записи проект Revit.", title=TITLE)
        return
    elements = sorted((doc.GetElement(eid) for eid in uidoc.Selection.GetElementIds()),
                      key=lambda element: element.Id.Value)
    if len(elements) < 2:
        forms.alert(u"Выделите один «{}» и устройства-источники.".format(target_type), title=TITLE)
        return
    targets = []
    for element in elements:
        if isinstance(element, DB.FamilyInstance):
            type_parameter = element.Symbol.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
            type_name = type_parameter.AsString() if type_parameter else u""
            if (type_name or u"").strip().lower() == target_type.strip().lower():
                targets.append(element)
    if len(targets) != 1:
        forms.alert(u"В выделении должен быть ровно один экземпляр типа «{}». Найдено: {}."
                    .format(target_type, len(targets)), title=TITLE)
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
                if not parameter.Set(new_value) or parameter.AsString() != new_value:
                    raise RuntimeError(u"Не удалось записать список нагрузок.")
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
    except Exception:
        script.get_logger().exception(u"Ошибка сбора имён нагрузки.")
        forms.alert(u"Не удалось завершить сбор нагрузок. Ошибок: 1. "
                    u"Техническая причина — в окне вывода pyRevit.", title=TITLE)
