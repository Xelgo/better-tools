# Качество Better Tools IDE

[История проверок](https://github.com/Xelgo/better-tools/actions/workflows/quality.yml) · [Конфигурация SonarQube](../ci/sonar-project.properties)

## Что проверяет GitHub

При push, pull request и ручном запуске выполняется [IDE Quality Gate](../.github/workflows/quality.yml). На Ubuntu запускаются Ruff, проверка синтаксиса JavaScript, сценарии локального сервера и браузерные проверки в Chromium. Тесты создают временные проекты и профили. Лицензия 1С, пользовательская база и выгрузка с диска разработчика для этого набора не нужны. Для pull request, `main` и ручного запуска те же серверные и браузерные тесты идут на macOS и Windows.

Тесты прокси на macOS хранят пароль в связке ключей. Задание создаёт для них отдельную временную связку в `$RUNNER_TEMP`, делает её связкой по умолчанию и единственной в списке, поэтому связка ключей машины и её запрос в тестах не участвуют. На своём Mac связку ключей можно не трогать: `python tests/run_ide.py --skip-proxy` пропускает файл тестов прокси.

SonarQube Community Build 26.12 работает на временном сервере внутри runner. Сканер ждёт вердикта сервера. В [ci/sonar.py](../ci/sonar.py) заданы общие пороги для каждого проверяемого снимка, включая первый скан. Ошибка анализа, отсутствие обязательной метрики и неполный набор условий завершают проверку с ошибкой.

| Условие | Порог |
|---|---:|
| Замечания Sonar категории Bug | 0 |
| Общее покрытие Sonar | ≥ 30% |
| Доля дублирующихся строк | ≤ 1% |
| Python, строки и ветви по coverage.py | ≥ 27% |
| Строки загруженных сценариев интерфейса по c8 | ≥ 30% |

Первые три условия применяет SonarQube. Последние два проверяет [ci/check.py](../ci/check.py) до сканирования. В Sonar учитываются сервер Python и веб-интерфейс в `ide/packages/desktop/one-c`, адаптер Electron в `src/main/oneC`, стартер и мост `bsl-electron`. Код импортированной основы ZCode за пределами этих модулей, зависимости редактора и графические ресурсы бренда исключены. LCOV собирается с открытой страницы управляемой формы через Chromium Profiler. Sonar учитывает и файлы без покрытия, поэтому процент отличается от отчёта c8.

В каждом запуске GitHub Actions есть таблица в Summary. Артефакт `ide-quality-*` хранится 30 дней. В нём находятся `coverage.xml`, `lcov.info`, `sonar.md`, `sonar.json` с условиями, метриками и замечаниями. При сбое сценария формы сохраняется снимок экрана. Только push в main обновляет сводку и SVG в отдельной ветке `codex/quality-metrics`. В сводке есть ссылка на измеренный коммит. Если тесты прервались до анализа, она сохраняет последний доступный результат. Задание анализа имеет только право чтения. Публикацию выполняет отдельное задание без запуска кода из артефакта.

## Воспроизведение

Из корня репозитория в отдельном окружении с Python 3.14 и Node.js 24.14.0 выполните команды ниже. На Linux для новой машины добавьте `--with-deps` при установке Chromium.

```sh
python -m pip install -r ci/requirements.txt
npm ci --prefix ci --ignore-scripts --no-audit --no-fund
python -m playwright install --only-shell chromium
cd ide/packages/desktop/one-c
python vendor.py --download-grammar
cd ../../../..
python ci/check.py
```

Файлы `tests/ide` идут одновременно, каждый в своём процессе. Без остальных проверок их запускает `python tests/run_ide.py`. Число процессов равно числу ядер, другое задаёт переменная `BT_TEST_JOBS`. Один файл: `python -m unittest discover -v -s tests/ide -p test_reader.py`.

На Windows GitHub Actions делит тесты IDE на два параллельных задания. Чтобы повторить одну часть, запустите `python tests/run_ide.py --windows-part 1` или `python tests/run_ide.py --windows-part 2`. Без параметра скрипт запускает все файлы. Оба задания собирают ядро Rust и проверяют, что IDE его загрузила, а файлы `tree_search.wasm` и `bt_source_watch.exe` установлены. Только первое задание собирает нативный стартер, сравнивает результаты Rust с Python и JavaScript и запускает `tests/check_storage.py`.

Загрузчик проверяет контрольные суммы пакетов и расширения 1C Syntax. Без флага сохранён прежний режим с локальным расширением VS Code. Каталог `reports/` исключён из Git. Точный запуск Sonar выполняется через **Run workflow**. Скрипт `ci/sonar.sh` рассчитан на одноразовый Linux runner, меняет лимиты для Elasticsearch и требует Java 25.

## Браузерные сценарии на чистом checkout

Эти сценарии не входят в `ci/check.py`. Их запускают отдельно из корня репозитория после установки из предыдущего раздела. Нужен Git. Проекты, репозитории и профили сценарии создают во временных каталогах, снимки экрана сохраняют в `.tools/`. В Windows открывается Edge, в других системах Chromium из Playwright.

```sh
python -B tests/check.py
python -B tests/check_definition.py
python -B tests/check_module_structure.py
python -B tests/check_edit.py
python -B tests/check_search_completion.py
```

Первые четыре сценария без аргумента работают на выгрузке из [tests/clean_dump.py](../tests/clean_dump.py). Чтобы проверить свою выгрузку, передайте её каталог: `python -B tests/check_edit.py "C:\Projects\Demo\cf"`. В ней нужны документ `СчетНаОплатуПокупателю`, справочник `Валюты` и другие объекты, к которым сценарий обращается по имени. `check.py` принимает и адрес запущенного сервера, например `http://127.0.0.1:8741`. `check_edit.py` правит копию выгрузки, `check_definition.py` и `check_module_structure.py` блокируют запись модулей.

Для Git нужен исполняемый файл bt_git. Его вместе с ядром собирает команда ниже. Укажите существующий WORKSPACE.

```sh
python -B ide-core/build.py WORKSPACE
python -B tests/check_git_projects.py
python -B tests/check_git_publish.py
python -B tests/check_perspectives.py
```

Для запуска интерфейсных тестов см. [проверки RUST_BUILD](rust-build.md).
