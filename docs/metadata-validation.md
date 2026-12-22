# Проверка метаданных основной конфигурации

## Результат

Проверены независимые пути через интерфейс Better Tools и клиент MCP (stdio). Сценарий открывает веб-интерфейс редактора в Edge через Playwright. Создание метаданных в этом прогоне выполняется через мастера, карточки и редактор BSL. Сценарий MCP запускает Node-сервер и отправляет запросы JSON-RPC.

| Конфигурация | Платформа | Создано через интерфейс | Создано через MCP | Совпало файлов после выгрузки |
| --- | --- | ---: | ---: | ---: |
| Бухгалтерия предприятия 3.0.213.17, две отдельные копии | 8.3.27.2214 | 184 | 184 | 163 из 163 |
| Чистая, все назначения форм | 8.3.27.2214 | 228 | 228 | 248 из 248 |
| Чистая, все назначения форм | 8.5.1.1529 | 229 | 229 | 249 из 249 |

Платформа импортировала XML, применила изменения в отдельных файловых базах и выполнила обратную выгрузку. Проверены UUID, ссылки на регистры, назначения основных форм, главный реквизит, файлы макетов, модуль и пакет XDTO. Между независимыми прогонами сравнивались все файлы новых объектов с нормализацией UUID в XML и порядка ссылок на движения. Внутри одного прогона UUID должен сохраняться без замены. Несколько вложенных объектов могут храниться в одном XML.

В обеих копиях Бухгалтерии дополнительно прослежены ссылки от корня конфигурации через `ChildObjects`. После применения и обратной выгрузки в каждом прогоне сохранились все 101 567 полных имён и UUID, включая объекты исходной конфигурации и вложенные элементы.

В копиях Бухгалтерии базовый сценарий включал 48 видов верхнего уровня и 136 вложенных объектов. В расширенных прогонах добавлены вторая таблица внешнего источника с полем и 42 формы. Проверены 116 сочетаний вида владельца и вложенного объекта. В 8.5.1 дополнительно проверен цвет палитры.

### Границы проверки

- Для чистых конфигураций совпали все 38 видов из таблицы `$validTypes` в `meta-compile`, 19 владельцев форм основной конфигурации из `form-add` и пять типов макетов из `template-add`. Версия cc-1c-skills закреплена для воспроизводимости.
- На каждый расширенный прогон пришлось 99 вызовов проверок, включая пакетную проверку 141 описания на 8.3.27 или 142 на 8.5.1. Ошибок нет. Валидатор формы выдаёт предупреждение о неизвестном префиксе `CalculationRegisterRecordSet`. 1С приняла и выгрузила эту форму на обеих версиях.
- `Interface` и `WebSocketClient` добавляются после проверки внешними скриптами, которые их не распознают. 1С получает полный комплект. Вложенные виды, для которых нет валидатора в наборе, проверяются через платформу.
- В Бухгалтерии есть семь предупреждений о возможных неверных ссылках в HTML справки и макетов. Проверено побайтовое совпадение этих файлов в копии MCP с исходной выгрузкой. Это ссылки в формах входящего и исходящего электронного письма и в двух макетах обработки онлайн-сервисов регламентированной отчётности.
- Проверки относятся к основной конфигурации. Внешние EPF, ERF и расширения исключены из этого набора. Исполнение прикладной логики всех созданных объектов не проверялось.

## Состав расширенного прогона

В столбце количества учтены владелец и все его вложенные элементы. Вызовы MCP можно повторить по [инструкции](guide.md#одинаковые-действия-в-ide-и-mcp). Точный порядок и имена заданы в [сценарии](../tests/check_metadata_scenarios.py).

| Вид | Идентификатор | В meta-compile | Количество | Вложенные виды |
| --- | --- | --- | ---: | --- |
| Язык | `Language` | — | 1 | — |
| Подсистема | `Subsystem` | — | 2 | Subsystem |
| Элемент стиля | `StyleItem` | — | 1 | — |
| Стиль | `Style` | — | 1 | — |
| Общая картинка | `CommonPicture` | да | 1 | — |
| Интерфейс | `Interface` | — | 1 | — |
| Параметр сеанса | `SessionParameter` | да | 1 | — |
| Роль | `Role` | — | 1 | — |
| Общий макет | `CommonTemplate` | да | 1 | — |
| Критерий отбора | `FilterCriterion` | да | 4 | Command, Form × 2 |
| Общий модуль | `CommonModule` | да | 1 | — |
| Общий реквизит | `CommonAttribute` | да | 1 | — |
| План обмена | `ExchangePlan` | да | 10 | Attribute × 2, TabularSection, Command, Template, Form × 4 |
| Пакет XDTO | `XDTOPackage` | — | 1 | — |
| Web-сервис | `WebService` | да | 3 | Operation, Parameter |
| HTTP-сервис | `HTTPService` | да | 3 | URLTemplate, Method |
| WS-ссылка | `WSReference` | да | 1 | — |
| WebSocket-клиент | `WebSocketClient` | — | 1 | — |
| Подписка на событие | `EventSubscription` | да | 1 | — |
| Регламентное задание | `ScheduledJob` | да | 1 | — |
| Хранилище настроек | `SettingsStorage` | да | 5 | Template, Form × 3 |
| Функциональная опция | `FunctionalOption` | да | 1 | — |
| Параметр функциональных опций | `FunctionalOptionsParameter` | да | 1 | — |
| Определяемый тип | `DefinedType` | да | 1 | — |
| Бот | `Bot` | — | 1 | — |
| Цвет палитры | `PaletteColor` | — | 1 | — |
| Общая команда | `CommonCommand` | да | 1 | — |
| Группа команд | `CommandGroup` | да | 1 | — |
| Константа | `Constant` | да | 1 | — |
| Общая форма | `CommonForm` | да | 1 | — |
| Справочник | `Catalog` | да | 12 | Attribute × 2, TabularSection, Command, Template, Form × 6 |
| Документ | `Document` | да | 10 | Attribute × 2, TabularSection, Command, Template, Form × 4 |
| Нумератор документов | `DocumentNumerator` | да | 1 | — |
| Последовательность | `Sequence` | да | 2 | Dimension |
| Журнал документов | `DocumentJournal` | да | 6 | Column, Command, Template, Form × 2 |
| Перечисление | `Enum` | да | 7 | EnumValue, Command, Template, Form × 3 |
| Отчёт | `Report` | да | 12 | Attribute × 2, TabularSection, Command, Template × 5, Form × 2 |
| Обработка | `DataProcessor` | да | 8 | Attribute × 2, TabularSection, Command, Template, Form × 2 |
| Регистр сведений | `InformationRegister` | да | 10 | Resource, Attribute, Dimension, Command, Template, Form × 4 |
| Регистр накопления | `AccumulationRegister` | да | 9 | Resource, Attribute, Dimension, Command, Template, Form × 3 |
| План видов характеристик | `ChartOfCharacteristicTypes` | да | 12 | Attribute × 2, TabularSection, Command, Template, Form × 6 |
| План счетов | `ChartOfAccounts` | да | 12 | Attribute × 2, TabularSection, AccountingFlag, ExtDimensionAccountingFlag, Command, Template, Form × 4 |
| Регистр бухгалтерии | `AccountingRegister` | да | 9 | Dimension, Resource, Attribute, Command, Template, Form × 3 |
| План видов расчёта | `ChartOfCalculationTypes` | да | 10 | Attribute × 2, TabularSection, Command, Template, Form × 4 |
| Регистр расчёта | `CalculationRegister` | да | 11 | Resource, Attribute, Dimension × 2, Recalculation, Command, Template, Form × 3 |
| Бизнес-процесс | `BusinessProcess` | да | 10 | Attribute × 2, TabularSection, Command, Template, Form × 4 |
| Задача | `Task` | да | 11 | Attribute × 2, TabularSection, AddressingAttribute, Command, Template, Form × 4 |
| Внешний источник данных | `ExternalDataSource` | да | 24 | Table × 2, Field × 3, Cube, DimensionTable, Dimension, Resource, Form × 7, Command × 3, Template × 3, Function |
| Сервис интеграции | `IntegrationService` | — | 2 | IntegrationServiceChannel |

## Назначения форм

Помимо произвольных форм проверены следующие назначения. Для групп включается иерархия. Для внешнего источника используются две таблицы с разными типами данных.

| Владелец | Назначения |
| --- | --- |
| Справочник | OBJECT, LIST, CHOICE, FOLDER, FOLDER_CHOICE |
| Регистр сведений | RECORD, LIST, RECORD_SET |
| Регистр накопления | RECORD_SET, LIST |
| Хранилище настроек | SAVE, LOAD |
| Документ | OBJECT, LIST, CHOICE |
| План счетов | OBJECT, LIST, CHOICE |
| План видов характеристик | OBJECT, LIST, CHOICE, FOLDER, FOLDER_CHOICE |
| План видов расчёта | OBJECT, LIST, CHOICE |
| Задача | OBJECT, LIST, CHOICE |
| Бизнес-процесс | OBJECT, LIST, CHOICE |
| План обмена | OBJECT, LIST, CHOICE |
| Таблица внешнего источника | OBJECT, LIST, RECORD, CHOICE |
| Отчёт | OBJECT |
| Обработка | OBJECT |
| Перечисление | LIST, CHOICE |
| Журнал документов | LIST |
| Критерий отбора | LIST |
| Регистр бухгалтерии | LIST, RECORD_SET |
| Регистр расчёта | LIST, RECORD_SET |

## Повторный прогон

```powershell
py -B tests/check_metadata_scenarios.py --all-forms
py -B tests/check_metadata_scenarios.py --all-forms --version 8.5.1.1529
py -B tests/check_metadata_scenarios.py --source "C:\Projects\Demo\cf"
```

В режиме `--source` необходима выгрузка без тестовых объектов. Для каждого пути создаётся новая копия и отдельная база. Подробности установки и ограничения описаны в [руководстве](guide.md#воспроизводимая-проверка).
