## Обязательное правило хранения данных BetterTools

IDE работает только с XML-выгрузкой конфигурации. Формат EDT не поддерживаем и не добавляем.

В каталоге проекта 1С хранятся исходники и лёгкие текстовые настройки в `.BetterTools`. Не создавать `.build/BetterTools`. Все рабочие данные принадлежат активной рабочей области, выбранной в стартере. Через `storage.py` размещать в `<Workspace>/.metadata/BetterTools` сборки, временные базы и выгрузки, результаты сравнения и слияния, архивы, резервные копии, конвертацию, кеши, журналы и временные каталоги. Это относится также к MCP, фоновым очередям и дочерним процессам. Учитывать разные диски Workspace и исходников. Для атомарной записи допустим только краткоживущий файл публикации на целевом томе с гарантированной очисткой. Явно указанные пользователем конечные файлы экспорта сохранять по выбранному пути. Кеш конкретного Workspace хранить внутри рабочей области, общий кеш - в служебной папке программы в профиле пользователя.

При изменениях проверять отдельный проект вне Workspace и прямое открытие. Служебные данные исключать из поиска проектов, обработки исходников, Git и индексации. Не удалять пользовательские данные и старые архивы без проверенного переноса.

## Локальная dev-сборка BetterTools на Windows

- После каждой завершённой серии правок всегда собирать и устанавливать новую dev-версию стартера и IDE без отдельной просьбы пользователя. Перед итоговым ответом запустить `pwsh -File scripts/build-dev.ps1` и проверить запуск обоих компонентов. Если после сборки внесены ещё правки, повторить сборку с новым номером версии.
- Рабочая установка для пользователя одна, в `%APPDATA%/BetterTools/one-c`. Стартер и IDE обновлять в этом каталоге через штатную установку пакетов. На рабочем столе использовать один ярлык `Better Tools.lnk`, который запускает установленный стартер. При обновлении переиспользовать тот же ярлык и каталог установки.
- Собирать стартер и IDE из актуального `origin/main` со всеми текущими локальными правками проекта. Для обоих компонентов использовать один номер dev-версии. Продолжать последовательность `0.0.126`, `0.0.127`, `0.0.128` и далее, увеличивая последнюю часть номера установленной dev-версии на единицу. После проверки запуска новой версии удалить предыдущие локальные dev-установки штатным способом.
- Промежуточные пакеты и результаты сборки хранить через `storage.py` в одном рабочем каталоге `<Workspace>/.metadata/BetterTools/releases/dev`. После проверки установки очищать этот каталог от пакетов и распакованных копий. Не создавать отдельную папку сборки для каждого номера или коммита. Выпуски GitHub, настройки, рабочие области и пользовательские файлы в очистку dev-сборок не входят.

## Кроссплатформенность BetterTools

BetterTools разрабатываем как кроссплатформенное приложение. Используй переносимые API, библиотеки и инструменты. Решения, работающие только в Windows, допустимы лишь при отсутствии подходящего кроссплатформенного варианта.

Если без такого решения нельзя обойтись, сразу создай отдельную задачу технического долга в GitHub Issues и добавь ссылку на неё в исходную задачу. Укажи причину исключения, затронутую функциональность и план перехода на кроссплатформенное решение.

## Подготовка MR

После каждой завершённой серии правок без отдельной просьбы пользователя публикуй изменения задачи в отдельной ветке и открывай Pull Request (MR) в `main`. Если для задачи уже есть открытый PR, обновляй его. В описании указывай связанные задачи, результаты проверок и версию dev-сборки. В итоговом ответе давай ссылку на PR.

Просьба не поручать моделям ниже уровня SOL, ASTRA или OPUS подготовку и отправку Merge Request (MR). На GitHub это относится к Pull Request (PR).

# Работа с задачами

- Задачи проекта ведём в [GitHub Issues](https://github.com/Xelgo/better-tools/issues). Перед работой найди соответствующую задачу и прочитай её описание и комментарии.
- После каждого содержательного этапа оставляй в соответствующей задаче комментарий на русском языке. Укажи, что сделано или выяснено, какие проверки выполнены и с каким результатом, что осталось сделать или проверить вручную. При наличии добавь ссылку на коммит или PR.
- Закрывай задачи в GitHub самостоятельно, если все необходимые проверки прошли успешно, результат соответствует требованиям задачи и дополнительная ручная проверка не требуется. Перед закрытием оставь комментарий на русском языке с результатами проверок. Если работа или проверки ещё не завершены, оставь задачу открытой. В сообщениях коммитов и описаниях PR используй обычные ссылки вида `#123` без команд автоматического закрытия.

## Проверка BSL через MCP

После правок в нескольких модулях вызови `get_project_problems` с именем проекта из `list_projects`. Для расширения или внешнего объекта укажи его имя. Начни с `summaryOnly: true`. При `starting` или `running` повтори тот же вызов. Вывод об отсутствии ошибок во всём проекте делай только по сводке без фильтров при `state=checked`, `uncheckedModules=0` и `bySeverity.error=0`. Проверь `draftModules`. Если есть черновики, сводка описывает состояние редактора. Для проверки сохранённого файла используй `check_module`.

При `running` и `partial` итоги относятся только к проверенным модулям. При `matchedComplete=true` проверены все модули под отбором. Проверь `failedModules`. После трёх тайм-аутов подряд проход остановится с `reason=timeouts`. Для повторной проверки сбойных модулей передай `retry: true` один раз. При `reason=metadataReload` сервер сам обновляет метаданные. Повтори только проверку.

Для разбора замечаний убери `summaryOnly`. Передавай `snapshot`, прежние фильтры и `offset=nextOffset` до `nextOffset=null`. Если снимок устарел (`expired`) или нужна проверка после новой правки, начни без `snapshot` и `offset`. [Описание инструмента](docs/guide.md#замечания-bsl-по-проекту).

Если в ответе есть `retryAfterSeconds`, подожди указанное число секунд и повтори проверку без снимка. `nameCheckModules` показывает, в скольких проверенных модулях под отбором по объекту и пути анализатор может пропустить неизвестное имя или вызов.

## Обновления BSL Analyzer

При изменении интеграции или версии сверять этот реестр с [движком](https://github.com/itrous/bsl-analyzer) и дополнять его в том же PR. Один постоянный ID на сценарий, даже при переименовании правила. Для новой доработки указать задачу BetterTools, место в коде, воспроизведение, тест и задачу или PR движка. Если соответствия нет, записать причину и повторять поиск по симптомам и коду при каждом обновлении.

В конце сообщения каждого связанного коммита добавлять по одной строке Git trailer на сценарий. При squash переносить строки в итоговый коммит.

```text
BSL-Link: <ID> <add|track|keep|narrow|remove|restore> <версия> <предыдущий-SHA-BetterTools> itrous/bsl-analyzer#<PR> <head|merged>@<SHA-движка>
```

Использовать полные SHA. Для первого коммита или неизвестной ссылки ставить `-` в соответствующее поле. При наличии только задачи писать `itrous/bsl-analyzer#N -` и указывать тип ссылки в реестре. Текущий SHA даёт Git. После слияния указать в задаче ссылку на фактический коммит в main, при следующем изменении ссылаться на него. Историю и снятые строки сохранять с решением и версией. Так можно найти историю `builtin`.

```sh
git log --all --fixed-strings --grep="BSL-Link: builtin " --format="%H %s%n%(trailers:key=BSL-Link,valueonly)"
```

### Проверка перехода

1. Для каждой строки обновить статус через `gh api repos/itrous/bsl-analyzer/pulls/1386 --jq '[.state,.head.sha,.merged_at,.merge_commit_sha]'`, подставив номер PR. Сверить изменившийся HEAD и diff. Только при наличии `merged_at` брать итоговый SHA. Проверить `gh api repos/itrous/bsl-analyzer/compare/SHA...vX.Y.Z --jq .status` для целевого тега. Вхождение подтверждают `ahead` и `identical`. При squash, rebase или переносе сравнить фактическую правку в теге. Закрытие PR, совпадение имён и версия сами по себе ничего не доказывают.
2. Проверить опубликованные `bsl-analyzer-app-*` по размерам и SHA-256 для всех платформ. Единый манифест стартера и IDE — `ide/packages/desktop/one-c/bsl_analyzer.json`. Сверить `rules export --format json` на ru/en, параметры, `bsl_rules.json`, `bsl_parameters.json`, `web/problemRules.js`, `tests/ide/analyzer_rules.txt`, ссылки и установочные тесты. Проверить фактические путь, поставщика и версию движка с учётом .node и переменных окружения.
3. Для кандидата на снятие повторить один положительный и один отрицательный пример на прежнем и новом бинарниках напрямую, затем в BetterTools с отключённой конкретной доработкой. Сравнить IDE и MCP, позицию, количество сообщений, настройки отключения, работу без LSP. Выполнить `tests/ide/test_module_rules.py` и профильные тесты. При смене кода перенести настройки. При частичном покрытии сузить обход, при сомнениях сохранить. Удалять только подтверждённое дублирование отдельным коммитом, оставить регрессионный тест.
4. В задаче и PR записать по ID версию и SHA тега, HEAD или итоговый SHA движка, команды, ожидаемый и полученный результат, решение и ссылку на локальный коммит. При регрессии откатывать снятие доработки вместе с зависимыми изменениями версии и каталогов.

### Реестр BetterTools [#510](https://github.com/Xelgo/better-tools/issues/510)

При переходе [0.4.10](https://github.com/itrous/bsl-analyzer/commit/e30d061e0f14480c19970e267e36fe38772d58fb) → [0.4.11](https://github.com/itrous/bsl-analyzer/commit/4e595548285746e10c2fe4386ada5ac434d80a34) все восемь PR открыты, их HEAD в тег не входят. Решение для всех строк — `keep`. [33876c23] — первый доступный снимок. Для диагностик в `module_rules.py` проверять одноимённые классы в `tests/ide/test_module_rules.py` и сценарии MCP в `tests/ide/test_mcp_check.py`.

| ID | Коммиты BetterTools | Задача / PR / HEAD движка | Что проверить перед снятием |
| --- | --- | --- | --- |
| `module-vars` | [33876c23] | [1374](https://github.com/itrous/bsl-analyzer/issues/1374) / [1384](https://github.com/itrous/bsl-analyzer/pull/1384) / [3a22ca2f] | `web/bslContext.js` → `prioritizeVariables`, `check_bsl_variables.py`. Присваивание до и после курсора, приоритет и отсутствие дублей. Сохранить локальные подсказки без LSP. |
| `this-object` | [6b34cf9c] | [1375](https://github.com/itrous/bsl-analyzer/issues/1375) / [1385](https://github.com/itrous/bsl-analyzer/pull/1385) / [8dee6e69] | `module_slots.py` → `filter_diagnostics`, `ThisObject`. Проверить `ЭтотОбъект/ThisObject` в неглобальном клиентском общем модуле, отдельно серверный и глобальный варианты. Чужой `UnresolvedName` должен остаться. |
| `builtin` | [#398](https://github.com/Xelgo/better-tools/issues/398) [3d684477] [5aa607ca] [cb1ac064] | [1376](https://github.com/itrous/bsl-analyzer/issues/1376) / [1386](https://github.com/itrous/bsl-analyzer/pull/1386) / [e5b494e0] | `builtin_conflicts`, `BuiltinMethodConflict` ↔ `GlobalContextMethodConflict`. Проверить формы, объекты, менеджеры, режим совместимости и `БезКонтекста`. Сохранить самостоятельную проверку объекта. |
| `await` | [6b34cf9c] | [1377](https://github.com/itrous/bsl-analyzer/issues/1377) / [1387](https://github.com/itrous/bsl-analyzer/pull/1387) / [8efc5516] | `awaits_outside_async`, `AwaitOutsideAsync`. Сравнить `Ждать` в обычном и асинхронном методах, отличать вызов `Ждать(...)`. |
| `query-param` | [6b34cf9c] | [1378](https://github.com/itrous/bsl-analyzer/issues/1378) / [1390](https://github.com/itrous/bsl-analyzer/pull/1390) / [cf7bd1ca] | `unset_parameters`, `QueryParameterNotSet`. Два запроса, установка параметра до и после выполнения, проверить позицию. |
| `events` | [33876c23] | [1379](https://github.com/itrous/bsl-analyzer/issues/1379) / [1388](https://github.com/itrous/bsl-analyzer/pull/1388) / [b9dea4e5] | `module_slots.py` → `UnusedLocalMethod`, `check_module_events.py`. Сверить события задач, бизнес-процессов и планов обмена. Проверить неверные сигнатуры и обработчики из XML форм отдельно. |
| `help` | [#450](https://github.com/Xelgo/better-tools/issues/450) [9e3b1e16] [7c21ab4d] | [1380](https://github.com/itrous/bsl-analyzer/issues/1380) / [1391](https://github.com/itrous/bsl-analyzer/pull/1391) / [a882edf1] | `bsl_service.py` → `_wait_initialize`, `test_mcp_check.py`. Холодный старт со справкой, прогресс, первый полезный ответ после `initialize`, зависание и отмена. Сохранить общий кеш. |
| `selection` | [33876c23] | [1381](https://github.com/itrous/bsl-analyzer/issues/1381) / [1393](https://github.com/itrous/bsl-analyzer/pull/1393) / [616d256f] | `web/bslContext.js` → `selectionOwner`, `check_bsl_analyzer.py`. Поля и методы после `Выбрать()`, повторное присваивание, Ctrl+Space с LSP и без него. |
| `form-object-call` | [#399](https://github.com/Xelgo/better-tools/issues/399) | — | `form_method_calls.py` → `FormDataObjectMethod`, `McpCheck.test_external_form_data_method`. Прямой вызов `Объект.НайтиДубли()` у данных управляемой формы при экспорте метода объекта и допустимый вызов после `РеквизитФормыВЗначение()`. |
| `metadata-reload` | [#660](https://github.com/Xelgo/better-tools/issues/660) | — | `bsl_reload.py` → `Metadata.reload`. Заменить реквизит и сразу проверить модуль. Сверить оба имени после `bslAnalyzer/Loading` и сохранность черновика. `Problems.test_saved_panel_and_write_join_reload_with_draft`. |
| `vfs-callers` | [#660](https://github.com/Xelgo/better-tools/issues/660) | — | `bsl_problems.py` → `changes`. Удалить общий модуль и сразу запросить замечания вызывающего. `Problems.test_caller_from_panel_inside_notification_window_is_rechecked`. |
| `lsp-transient` | [#660](https://github.com/Xelgo/better-tools/issues/660) | [задача 1196](https://github.com/itrous/bsl-analyzer/issues/1196) | `bsl_problems.py` → `check`. Запрос во время загрузки возвращает `ContentModified`. Проверить также `RequestCanceled` и ограничение в один повтор в `Problems.test_only_transient_lsp_errors_get_one_more_attempt`. |
| `form-names` | [#660](https://github.com/Xelgo/better-tools/issues/660) [0836ba6c](https://github.com/Xelgo/better-tools/commit/0836ba6cdb8875417b41e780d407af93e8a62fc1) | — | `bsl_corpus.py` → `prepare`, `bsl_members.py` → `complete`, `bsl_documents.py` → `unchecked_names`. Тесты в `test_bsl_corpus.py`, `McpCheck.test_corrected_help_and_rejected_package`, `McpModules.test_name_check_warning`. Проверить отсутствующий вызов в форме и модуле объекта обработки, в EPF с конфигурацией ещё и чтение неизвестного имени. |
| `compile-severity` | [#660](https://github.com/Xelgo/better-tools/issues/660) | — | `module_rules.py` → `compile_errors`, `McpCheck.test_semicolon_in_direct_draft_and_saved_module`, `McpModules.test_old_compile_errors_after_unrelated_edit`. Пропустить `;` между операторами и перед концом блока, поставить `Прервать` вне цикла. Сравнить уровни в редакторе и MCP до и после правки другой строки. |

Проверка 02.01.2027 для #660 на 0.4.11. Для трёх строк решение `add`. [Замеры с перезапуском](https://github.com/Xelgo/better-tools/actions/runs/53299603614) и [повторные загрузки с черновиком](https://github.com/Xelgo/better-tools/actions/runs/53299790353). Для первых двух сценариев отдельной задачи движка не нашли. [369](https://github.com/itrous/bsl-analyzer/issues/369) касается доступности запросов во время загрузки. При обновлении искать подтверждение чтения XML и удаления модуля по `didChangeWatchedFiles`, `bslAnalyzer/Loading` и `vfs-notify`.

Проверка 02.01.2027 для #660, версия 0.4.11. Для `form-names` решение изменилось с `track` на `add`. [#1254](https://github.com/itrous/bsl-analyzer/issues/1254) и [#1300](https://github.com/itrous/bsl-analyzer/pull/1300) относятся к проверке имён. PR вошёл в тег (`eecefd2f6c2be119cfb727261021ac94f40de4a8`, сравнение `ahead`). В `overlays.rs` функция `member_surface_matches` требует точного совпадения и методов, и свойств. Из-за расхождений со справкой 8.3.27 и 8.5.1 даже при полном списке методов `bare_name_miss` пропускает вызовы. Отдельной задачи про эту сверку не найдено. При обновлении искать по `member_surface_matches`, `platform_type_member_surface_verified` и `UnresolvedName`, сверять таблицу с источниками из `licenses/README.md`.

Для `form-names` в #660 решение `narrow` после [0fc9103c](https://github.com/Xelgo/better-tools/commit/0fc9103cb1f0fc84046d01464e1c38fe62040979). В 0.4.11 `db.rs` → `apply_docs_gap_predefined_item_name_overlay` пропускает метод, если запись уже есть. [Задача движка #641](https://github.com/itrous/bsl-analyzer/issues/641) касается отсутствия метода в справке. Отдельной задачи о сверке списков и потере параметра при дополнении не нашли. При обновлении искать также по `GetPredefinedItemName` и `MismatchedArgCount`. Пересобрать таблицу по `licenses/README.md`, сменить `CORRECTION`. Проверить `Справочники.X.ПолучитьИмяПредопределенного(Ссылка)` и вызов без аргумента. В `test_bsl_corpus.py` проверить `test_predefined_item_requires_one_argument`, `test_minimum_and_incomplete_help_warn` и `test_same_size_and_mtime_damage_uses_auto_if_rebuild_fails`.

Снять дополнение к справке, когда на обеих версиях с исходной установленной справкой без дополнения IDE и MCP находят те же ошибки в формах, объектах и менеджерах. Проверить допустимые вызовы, глобальные экспорты, оба имени свойства закрытия формы и описания в подсказках. Отдельно проверить EPF без конфигурации и чтение неизвестной переменной в форме. У формы список полей открыт.

Для `compile-severity` решение `add`, затем `narrow`. В методах с `#Удаление` или `#Вставка` заголовок цикла может меняться (`CompileErrors.test_loop_header_replaced_in_extension`). Отдельной задачи движка про уровень этих сообщений не найдено. При обновлении повторить поиск по `SemicolonPresence`, `MisplacedLoopControl` и пропуску разделителя между операторами.

Проверка 31.12.2026 для #399, версия 0.4.11. Решение для `form-object-call` — `add`. В CLI `analyze` оба варианта проходят без замечаний. Отдельной задачи движка не найдено. [855](https://github.com/itrous/bsl-analyzer/issues/855) охватывает только `Метаданные()`. Повторять поиск по `РеквизитФормыВЗначение`, `FormDataStructure`, `UnresolvedMethodCall` и экспортным методам модуля объекта при каждом обновлении.

Для #660 на 0.4.11 решение по `metadata-reload` — `narrow`. После изменения XML загрузку запускает только проверка MCP. См. `Problems.test_manual_xml_keeps_reports_until_agent_check` и `Projects.test_agent_adds_attribute_then_checks_panel_before_watcher`. Для `form-names` решение `keep`. В `bsl_problems.py` метод `publish` сохраняет признак неполной проверки имён. Отбор и страницы проверяет `Problems.test_name_check_modules_counted_once_per_report`.

Для #660 на 0.4.11 решения `keep` для `metadata-reload` и `form-names`. При первой проверке проекта изменить XML до события наблюдателя. При переполнении очереди проверить модуль до пересчёта хешей. См. `Problems.test_first_inventory_without_watcher_then_late_echo` и `Problems.test_overflow_before_hashes_and_during_reload`. Для отчётов редактора и панели признак неполной проверки имён вычисляется при первом чтении через MCP. См. `Problems.test_form_name_check_waits_for_agent`.

Восемь прежних PR объединены после выпуска 0.4.11. Для каждого итогового SHA сравнение с v0.4.11 дало `behind`. Версия и решения `keep` не меняются.

| PR | HEAD | Итоговый SHA |
| --- | --- | --- |
| [1384](https://github.com/itrous/bsl-analyzer/pull/1384) | `ca97a156864fab411b56bebf92a9b49143bc1b21` | `f339c40d2b90978055bf162ae28bd6b4fa8b11c2` |
| [1385](https://github.com/itrous/bsl-analyzer/pull/1385) | `ee665df4fdce2b8182bed2f8dc8caf29ed1d32ad` | `2f7e30130a9dc3fc32aaa61b52915fc06ea36490` |
| [1386](https://github.com/itrous/bsl-analyzer/pull/1386) | `b7c72ab7211031f845a17f09d6d4d5eae520d142` | `bc81e59af4b8c9ddab404599cc776bafa994b4c0` |
| [1387](https://github.com/itrous/bsl-analyzer/pull/1387) | `7293b24e4faf3b8861e9b470b61e51bfb50d2e4c` | `6504d49ff51c06c96602c2b6aa692fd26f4f3f11` |
| [1390](https://github.com/itrous/bsl-analyzer/pull/1390) | `a350894ac2eeaf83905dafdce554125617282190` | `2af95226407eebe9baad288268958f1788d886e1` |
| [1388](https://github.com/itrous/bsl-analyzer/pull/1388) | `a5a897b33410a01a58179192e97898200b940ba9` | `2f309e0569e644ab3f1e29635c26c91aac27bb60` |
| [1391](https://github.com/itrous/bsl-analyzer/pull/1391) | `1ffecc336bd87d7bcf8f3420b09fb12bd227a612` | `95634616b5da47a35397d087a7a74c7d1715cd5d` |
| [1393](https://github.com/itrous/bsl-analyzer/pull/1393) | `bde532d244bb5b0e34b1399074b2e254c870a5f7` | `34276fd3ff7a5e68463ebdc3a53f987e53daf311` |

[33876c23]: https://github.com/Xelgo/better-tools/commit/33876c230d4f257f7bf457572cdfaa03bed22507
[6b34cf9c]: https://github.com/Xelgo/better-tools/commit/6b34cf9c568ac2621e3b2e8faf0ad56bc645866e
[3d684477]: https://github.com/Xelgo/better-tools/commit/3d68447708ee83ab9652f1810fb5821ca32252eb
[5aa607ca]: https://github.com/Xelgo/better-tools/commit/5aa607cae63e04f8663183ca7ba85b98898c536b
[cb1ac064]: https://github.com/Xelgo/better-tools/commit/cb1ac0644631605bd801a2e11794e21a95be4ca3
[9e3b1e16]: https://github.com/Xelgo/better-tools/commit/9e3b1e1662eacf2fef7eb76f34758c8d6db4a9a0
[7c21ab4d]: https://github.com/Xelgo/better-tools/commit/7c21ab4df337c970bcb1b9d843a3c5f92a7a679b
[3a22ca2f]: https://github.com/itrous/bsl-analyzer/pull/1384/commits/3a22ca2facd3343495d90f0dcfa382c2908dad5e
[8dee6e69]: https://github.com/itrous/bsl-analyzer/pull/1385/commits/8dee6e6941dde3e50527ffdeb914bf9305e7a14f
[e5b494e0]: https://github.com/itrous/bsl-analyzer/pull/1386/commits/e5b494e0a6d24c10a56c2e5d1a05d9d4e18c5fd8
[8efc5516]: https://github.com/itrous/bsl-analyzer/pull/1387/commits/8efc5516f47f4e2db9a671a17da4f6837c9b452b
[cf7bd1ca]: https://github.com/itrous/bsl-analyzer/pull/1390/commits/cf7bd1cae927d15c53af860cb37835bdf9b363cb
[b9dea4e5]: https://github.com/itrous/bsl-analyzer/pull/1388/commits/b9dea4e519b1a9d20de50713469fa1c225db2b9f
[a882edf1]: https://github.com/itrous/bsl-analyzer/pull/1391/commits/a882edf1be0e58aa92a4e4403e3e4c7a6d80282f
[616d256f]: https://github.com/itrous/bsl-analyzer/pull/1393/commits/616d256fa0626ba2ead53234aac92d33ebf5eed6
