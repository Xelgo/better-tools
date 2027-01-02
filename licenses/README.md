# Компоненты Better Tools

## Better Tools

Собственный код проекта распространяется по лицензии [Apache License 2.0](https://github.com/Xelgo/better-tools/blob/main/LICENSE). В пакетах стартера и IDE копия лицензии находится в `BetterTools/LICENSE` рядом с каталогами сторонних компонентов. Лицензии и уведомления об авторских правах сторонних проектов сохраняются.

## ZCode

[ZCode](https://github.com/zai-org/ZCode) © 2026 Z.AI Co., Ltd. Исходный код ZCode распространяется на условиях [Apache License 2.0](https://github.com/zai-org/ZCode/blob/main/LICENSE).

В Better Tools адаптированы запуск настольного приложения, меню, отладка и интеграция с Git. Добавлены инструменты разработки для 1С, работа с проектами и локальный сервер. Код интеграции находится в `ide/packages/desktop/one-c` и `ide/packages/desktop/src/main/oneC`.

[Текст лицензии](https://github.com/Xelgo/better-tools/blob/main/ZCode/LICENSE) · [Уведомления проекта](https://github.com/Xelgo/better-tools/blob/main/ZCode/NOTICE.md) · [Лицензии зависимостей ZCode](https://github.com/Xelgo/better-tools/blob/main/ZCode/THIRD-PARTY-NOTICES.md)

## BSL Analyzer

[BSL Analyzer 0.4.11](https://github.com/itrous/bsl-analyzer/tree/4e595548285746e10c2fe4386ada5ac434d80a34) © BSL Analyzer Contributors. Код этой версии распространяется на условиях [MIT](https://github.com/itrous/bsl-analyzer/blob/4e595548285746e10c2fe4386ada5ac434d80a34/LICENSE-MIT).

Better Tools подключает локальный анализатор через адаптер Electron или протокол LSP. Адаптер собирается из `bsl-electron` и исходников указанной версии. Анализатор устанавливается отдельно.

Для `ide/packages/desktop/one-c/bsl_members.json` взяли имена и сигнатуры из исходников BSL Analyzer под лицензией MIT. Имена и параметры в `platform_facts.json` авторы анализатора [получили из модели 1C:EDT](https://github.com/itrous/bsl-analyzer/blob/4e595548285746e10c2fe4386ada5ac434d80a34/crates/bsl-platform/data/PROVENANCE.md), а списки в `platform_overlays.json` сверили со справкой 1С 8.3.27. Для 28 недостающих методов и свойств таблица хранит имена из [platform_facts.json](https://github.com/itrous/bsl-analyzer/blob/4e595548285746e10c2fe4386ada5ac434d80a34/crates/bsl-platform/data/platform_facts.json), для методов также имена, порядок и обязательность параметров. Для каждого из 87 типов в таблице есть SHA-256 отсортированного списка имён из [platform_overlays.json](https://github.com/itrous/bsl-analyzer/blob/4e595548285746e10c2fe4386ada5ac434d80a34/crates/bsl-platform/data/platform_overlays.json). Тексты справки 1С остаются на компьютере пользователя. Лицензия MIT на них не распространяется.

Таблицу пересобирает команда `python scripts/generate_bsl_members.py <каталог исходников BSL Analyzer 0.4.11>`. При смене версии нужно сверить список пропусков `GAPS` в скрипте и три имени в `OVERLAYS` в `bsl_members.py`, которые добавляет сам анализатор.

[Текст лицензии](BSL-Analyzer/LICENSE-MIT) · [Уведомления авторов](BSL-Analyzer/NOTICE) · [Сведения о лицензировании этой версии](https://github.com/itrous/bsl-analyzer/blob/4e595548285746e10c2fe4386ada5ac434d80a34/LICENSING.md)

## ibcmd-rs

[ibcmd-rs 0.0.15-alpha](https://github.com/Untru/ibcmd-rs/releases/tag/v0.0.15-alpha) читает конфигурацию файловой базы и серверной базы на Microsoft SQL Server или PostgreSQL. По команде пользователя стартер отдельно от IDE устанавливает программу, [лицензию MIT](https://github.com/Untru/ibcmd-rs/blob/v0.0.15-alpha/LICENSE) и каталог `third-party` из выпуска. В нём находятся лицензии и уведомления morph1c, zlib и ibcmd-number-format, а также исходники ibcmd-number-format.

## Python для IDE

Стартер по запросу скачивает [CPython 3.14.11](https://github.com/python/cpython/tree/28de0e370c679378fe11ef1de8aecc6df1329e99) в [сборке Astral 20261215](https://github.com/astral-sh/python-build-standalone/tree/e71e6429170678ded6b7c5033cb9a71254df6260). Архивы Better Tools не содержат Python. [Лицензия Python](https://github.com/python/cpython/blob/v3.14.11/LICENSE) и [лицензии компонентов сборки](https://github.com/astral-sh/python-build-standalone/blob/20261215/docs/running.md#licensing) действуют отдельно от [лицензии средств сборки](https://github.com/astral-sh/python-build-standalone/blob/20261215/LICENSE).

Для распаковки стартер использует flate2 и [tar 0.4.47](https://github.com/alexcrichton/tar-rs/tree/345f692523563e3c57f204b936aa97c75320b610) ([MIT](tar-rs/LICENSE-MIT)) с [filetime 0.2.30](https://github.com/alexcrichton/filetime/tree/13bf4e976d2488444a9c0245fe05bf177126cb28) ([MIT](filetime/LICENSE-MIT)).

## Редактор и предпросмотр

| Компонент | Назначение | Лицензия |
| --- | --- | --- |
| [Electron](https://github.com/electron/electron) | Окно IDE | [MIT](https://github.com/electron/electron/blob/main/LICENSE) |
| [Monaco Editor](https://github.com/microsoft/monaco-editor) | Редактор кода | [MIT](https://github.com/microsoft/monaco-editor/blob/main/LICENSE.txt) |
| [1C Syntax](https://github.com/1c-syntax/vsc-language-1c-bsl/tree/v2.1.4) | Грамматики BSL и запросов | [MIT](https://github.com/1c-syntax/vsc-language-1c-bsl/blob/v2.1.4/LICENSE.md) |
| [CDT 41](https://github.com/lekot/VScodePluginFor1CDev/tree/c92d2273659edcbb82081199a8330bed5b113faf) | Предпросмотр схемы компоновки данных | [MIT](https://github.com/Xelgo/better-tools/blob/main/ide/packages/desktop/one-c/web/dcs/LICENSE-CDT.txt) |
| [CDT 41](https://github.com/lekot/VScodePluginFor1CDev/tree/83048608e7a195999ee1fe56f7bf5ee0b4f8a6b2) с правками [BslEdit](https://github.com/alonehobo/BslEdit), коммит `9e3cac1b` передан автором | Разбор и запись текста, каталоги стандартных полей и виртуальных таблиц в конструкторе запросов, `web/dcs/query-core.js` | [MIT](https://github.com/Xelgo/better-tools/blob/main/ide/packages/desktop/one-c/web/dcs/LICENSE-CDT.txt) |
| [BSLEdit](https://github.com/alonehobo/BslEdit), коммит `9e3cac1b` передан автором | Порядок источников, объединение заимствованных таблиц и полей, производные поля регистров по `query-builder-metadata.js`, дерево полей и параметры виртуальных таблиц по `query-builder.html` | [MIT](BSLEdit/LICENSE) · [CDT 41](../ide/packages/desktop/one-c/web/dcs/LICENSE-CDT.txt) |
| [BslEdit](https://github.com/alonehobo/BslEdit), коммит `8e1558cf` передан автором | Списки стандартных полей и таблиц из `query-check.mjs` для проверки запроса, `web/queryCheck.js` | [MIT](https://github.com/Xelgo/better-tools/blob/main/ide/packages/desktop/one-c/web/dcs/LICENSE-preview-core.txt) |
| [BslEdit](https://github.com/alonehobo/BslEdit), коммит `8e1558cf` передан автором | Расстановка блоков по рядам из `query-diagram-model.js` для схемы пакета, `web/queryBatch.js` | [MIT](https://github.com/Xelgo/better-tools/blob/main/ide/packages/desktop/one-c/web/dcs/LICENSE-preview-core.txt) |
| [BslEdit](https://github.com/alonehobo/BslEdit) | Модули предпросмотра в составе CDT 41, правка СКД в редакторе и через MCP | [MIT](https://github.com/Xelgo/better-tools/blob/main/ide/packages/desktop/one-c/web/dcs/LICENSE-preview-core.txt) |
| [BSLEdit](https://github.com/alonehobo/BslEdit), 1c-preview-core, коммит `675299c5` | Отображение управляемых форм в `web/formCore`, сборка через `ci/import-form-preview.mjs` | [MIT](BSLEdit/LICENSE) · [CDT 41](../ide/packages/desktop/one-c/web/dcs/LICENSE-CDT.txt) |
| [BSLEdit](https://github.com/alonehobo/BslEdit), 1c-preview-core, коммит `197f485e` | Ввод, выделение и размеры ячеек, буфер и отображение табличного макета по `template-edit.js` и `template-preview.js` в `web/sheet*.js` и `spreadsheet.py` | [MIT](BSLEdit/LICENSE) |
| [BSLEdit](https://github.com/alonehobo/BslEdit), 1c-preview-core, коммит `b7b2c63` | Сравнение управляемых форм и табличных документов в `web/formCore/diff.min.js`, сборка через `ci/import-git-diff.mjs` | [MIT](BSLEdit/LICENSE) |
| [BSLEdit](https://github.com/alonehobo/BslEdit), коммит `8e1558cf` | Часть правил проверки объекта и формы в `object_check.py` | [MIT](BSLEdit/LICENSE) |
| [cc-1c-skills](https://github.com/Nikolay-Shirokov/cc-1c-skills), form-validate 1.19 в составе BSLEdit | Часть правил проверки формы в `object_check.py` | [MIT](cc-1c-skills/LICENSE) |
| [zip](https://github.com/zip-rs/zip2/tree/v9.9.0) 9.9.0 с [flate2](https://github.com/rust-lang/flate2-rs) и [zlib-rs](https://github.com/trifectatechfoundation/zlib-rs) | Распаковка IDE в стартере | [MIT](https://github.com/zip-rs/zip2/blob/v9.9.0/LICENSE), [MIT или Apache 2.0](https://github.com/rust-lang/flate2-rs/blob/main/LICENSE-MIT), [Zlib](https://github.com/trifectatechfoundation/zlib-rs/blob/main/LICENSE) |
| [rusqlite](https://github.com/rusqlite/rusqlite/tree/v0.44.0) 0.44.0 со встроенным [SQLite](https://sqlite.org) | Настройки рабочих областей в стартере | [MIT](https://github.com/rusqlite/rusqlite/blob/v0.44.0/LICENSE), [общественное достояние](https://sqlite.org/copyright.html) |
| [base64](https://github.com/marshallpierce/rust-base64) 0.23 и [windows-sys](https://github.com/microsoft/windows-rs) 0.61 | Защита пароля прокси в стартере | [MIT](https://github.com/marshallpierce/rust-base64/blob/master/LICENSE-MIT), [MIT](https://github.com/microsoft/windows-rs/blob/master/license-mit) |
| [objc2](https://github.com/madsmtm/objc2) 0.6, objc2-foundation и objc2-app-kit 0.3 | Меню стартера в macOS | [MIT](https://github.com/madsmtm/objc2/blob/main/LICENSE-MIT.txt) |
| [Lucide](https://github.com/lucide-icons/lucide) | Значки | [ISC и MIT](https://github.com/lucide-icons/lucide/blob/main/LICENSE) |
