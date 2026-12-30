# Эксперимент RUST_BUILD

Сборка использует каталог `ide`, собственный npm lock-файл, нативное окно `bt-ide` на Rust, tao и wry и процесс Git `bt_git`. Для запуска не требуется дерево `ZCode`. В CI оно исключено из рабочей копии. Лицензии сохранены в `licenses/ZCode`. Имена переменных ZCODE_DATA_BASE_DIR и ZCODE_1C_ROOT оставлены для совместимости со стартером.

Интерфейс работает в системном WebView. Нужны WebView2 Runtime в Windows, WebKitGTK 4.1 и GTK 3 в Linux, системный WebKit в macOS. Сохранились сервер Python 3.11+, Monaco и Node.js для MCP, агента Конфигуратора и контроля файлов. В готовом архиве есть Node.js. Electron доступен отдельно для контрольных прогонов.

## Быстрый запуск

Из корня репозитория с Rust, Cargo, целью wasm32-unknown-unknown, Python и Node.js 24.14.0. В Linux нужны также заголовки GTK и WebKitGTK. Укажите путь своей рабочей области вместо WORKSPACE. Первый запуск собирает ядро, подготавливает файлы редактора и собирает окно. При следующих запусках Cargo пересобирает только изменившиеся компоненты.

```sh
npm ci --prefix ide --omit=dev --ignore-scripts
python -B scripts/run-rust.py WORKSPACE --prepare
python -B scripts/run-rust.py WORKSPACE
```

Для повторного запуска после изменения Python или веб-интерфейса добавьте `--no-build`. В отладочной сборке Ctrl+R (на macOS Cmd+R) перезагружает страницу. Перед перезагрузкой сохраните работу. После изменения `ide-core` используйте `--prepare`. Окно открывает указанную область, поэтому закройте её в установленной IDE перед обычным запуском. Для автоматических проверок используются отдельные временные проекты.

## Тесты реального окна

```sh
python -m pip install -r ci/requirements.txt
python -B scripts/run-rust.py WORKSPACE --smoke
python -B scripts/run-rust.py WORKSPACE --playwright
python -B scripts/run-rust.py WORKSPACE --playwright --inspect
```

- `--smoke` на всех трёх системах запускает нативное окно дважды. Сначала открывается папка с искусственной конфигурацией, затем файл модуля. Проверяются дерево метаданных, ввод BSL, отмена, форма и неизменность исходников.
- `--playwright` на Windows подключается к реальному WebView2 по CDP. Для проверки создан отдельный профиль с временным портом на 127.0.0.1. В штатном режиме и в release этот переключатель не активирует CDP. Тест вводит и сохраняет текст, проверяет файл, переключает страницу формы, перезагружает интерфейс через Ctrl+R, открывает меню отладки и имитирует сигнал ошибки. Проверка работы с настоящей 1С остаётся отдельной.
- `--inspect` останавливает тест перед закрытием окна. В Playwright Inspector можно проверить локаторы и выполнить команды. Для завершения нажмите Resume.
- Снимок и трасса находятся в `WORKSPACE/.metadata/BetterTools/releases/dev/rust-window.png` и `rust-window.zip`. Откройте трассу локально командой `python -m playwright show-trace ПУТЬ_К_ZIP`. При необходимости установите Chromium для Trace Viewer командой `python -m playwright install chromium`.

Сценарии с доступом к главному процессу Electron нельзя напрямую применять к Rust. В workflow Packages контрольная сборка с `--electron-reference` проходит существующие тесты Electron, а основной пакет распаковывается и устанавливается нативным стартером для проверки через `tests/check_native_ide.py`. Задача [#521](https://github.com/Xelgo/better-tools/issues/521) отслеживает управление встроенным WebKit на Linux и macOS. До проверки реальных сеансов отладки и всех окон на трёх ОС эта ветка остаётся экспериментальной.
