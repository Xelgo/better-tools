# Компоненты Better Tools

## ZCode

[ZCode](https://github.com/zai-org/ZCode) © 2026 Z.AI Co., Ltd. Исходный код ZCode распространяется на условиях [Apache License 2.0](https://github.com/zai-org/ZCode/blob/main/LICENSE).

В Better Tools адаптированы запуск настольного приложения, меню, отладка и интеграция с Git. Добавлены инструменты разработки для 1С, работа с проектами и локальный сервер. Код интеграции находится в `ZCode/packages/desktop/one-c` и `ZCode/packages/desktop/src/main/oneC`.

[Текст лицензии](https://github.com/Xelgo/better-tools/blob/main/ZCode/LICENSE) · [Уведомления проекта](https://github.com/Xelgo/better-tools/blob/main/ZCode/NOTICE.md) · [Лицензии зависимостей ZCode](https://github.com/Xelgo/better-tools/blob/main/ZCode/THIRD-PARTY-NOTICES.md)

## BSL Analyzer

[BSL Analyzer 0.4.10](https://github.com/itrous/bsl-analyzer/tree/e30d061e0f14480c19970e267e36fe38772d58fb) © BSL Analyzer Contributors. Код этой версии распространяется на условиях [MIT](https://github.com/itrous/bsl-analyzer/blob/e30d061e0f14480c19970e267e36fe38772d58fb/LICENSE-MIT).

Better Tools подключает локальный анализатор через адаптер Electron или протокол LSP. Адаптер собирается из `bsl-electron` и исходников указанной версии. Анализатор устанавливается отдельно.

[Текст лицензии](BSL-Analyzer/LICENSE-MIT) · [Уведомления авторов](BSL-Analyzer/NOTICE) · [Сведения о лицензировании этой версии](https://github.com/itrous/bsl-analyzer/blob/e30d061e0f14480c19970e267e36fe38772d58fb/LICENSING.md)

## Редактор и предпросмотр

| Компонент | Назначение | Лицензия |
| --- | --- | --- |
| [Electron](https://github.com/electron/electron) | Окно IDE | [MIT](https://github.com/electron/electron/blob/main/LICENSE) |
| [Monaco Editor](https://github.com/microsoft/monaco-editor) | Редактор кода | [MIT](https://github.com/microsoft/monaco-editor/blob/main/LICENSE.txt) |
| [1C Syntax](https://github.com/1c-syntax/vsc-language-1c-bsl/tree/v2.1.4) | Грамматики BSL и запросов | [MIT](https://github.com/1c-syntax/vsc-language-1c-bsl/blob/v2.1.4/LICENSE.md) |
| [CDT 41](https://github.com/lekot/VScodePluginFor1CDev/tree/c92d2273659edcbb82081199a8330bed5b113faf) | Предпросмотр схемы компоновки данных | [MIT](https://github.com/Xelgo/better-tools/blob/main/ZCode/packages/desktop/one-c/web/dcs/LICENSE-CDT.txt) |
| [CDT 41](https://github.com/lekot/VScodePluginFor1CDev/tree/83048608e7a195999ee1fe56f7bf5ee0b4f8a6b2) с правками [BslEdit](https://github.com/alonehobo/BslEdit), коммит `8e1558cf` передан автором | Разбор и запись текста в конструкторе запросов, `web/dcs/query-core.js` | [MIT](https://github.com/Xelgo/better-tools/blob/main/ZCode/packages/desktop/one-c/web/dcs/LICENSE-CDT.txt) |
| [BslEdit](https://github.com/alonehobo/BslEdit), коммит `8e1558cf` передан автором | Списки стандартных полей и таблиц из `query-check.mjs` для проверки запроса, `web/queryCheck.js` | [MIT](https://github.com/Xelgo/better-tools/blob/main/ZCode/packages/desktop/one-c/web/dcs/LICENSE-preview-core.txt) |
| [BslEdit](https://github.com/alonehobo/BslEdit), коммит `8e1558cf` передан автором | Расстановка блоков по рядам из `query-diagram-model.js` для схемы пакета, `web/queryBatch.js` | [MIT](https://github.com/Xelgo/better-tools/blob/main/ZCode/packages/desktop/one-c/web/dcs/LICENSE-preview-core.txt) |
| [BslEdit](https://github.com/alonehobo/BslEdit) | Модули предпросмотра в составе CDT 41, правка СКД в редакторе и через MCP | [MIT](https://github.com/Xelgo/better-tools/blob/main/ZCode/packages/desktop/one-c/web/dcs/LICENSE-preview-core.txt) |
| [BSLEdit](https://github.com/alonehobo/BslEdit), коммит `8e1558cf` | Часть правил проверки объекта и формы в `object_check.py` | [MIT](BSLEdit/LICENSE) |
| [cc-1c-skills](https://github.com/Nikolay-Shirokov/cc-1c-skills), form-validate 1.19 в составе BSLEdit | Часть правил проверки формы в `object_check.py` | [MIT](cc-1c-skills/LICENSE) |
| [zip](https://github.com/zip-rs/zip2/tree/v9.9.0) 9.9.0 с [flate2](https://github.com/rust-lang/flate2-rs) и [zlib-rs](https://github.com/trifectatechfoundation/zlib-rs) | Распаковка IDE в стартере | [MIT](https://github.com/zip-rs/zip2/blob/v9.9.0/LICENSE), [MIT или Apache 2.0](https://github.com/rust-lang/flate2-rs/blob/main/LICENSE-MIT), [Zlib](https://github.com/trifectatechfoundation/zlib-rs/blob/main/LICENSE) |
| [rusqlite](https://github.com/rusqlite/rusqlite/tree/v0.44.0) 0.44.0 со встроенным [SQLite](https://sqlite.org) | Настройки рабочих областей в стартере | [MIT](https://github.com/rusqlite/rusqlite/blob/v0.44.0/LICENSE), [общественное достояние](https://sqlite.org/copyright.html) |
| [base64](https://github.com/marshallpierce/rust-base64) 0.23 и [windows-sys](https://github.com/microsoft/windows-rs) 0.61 | Защита пароля прокси в стартере | [MIT](https://github.com/marshallpierce/rust-base64/blob/master/LICENSE-MIT), [MIT](https://github.com/microsoft/windows-rs/blob/master/license-mit) |
| [Lucide](https://github.com/lucide-icons/lucide) | Значки | [ISC и MIT](https://github.com/lucide-icons/lucide/blob/main/LICENSE) |
