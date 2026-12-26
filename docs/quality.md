# Качество Better Tools IDE

[История проверок](https://github.com/Xelgo/better-tools/actions/workflows/quality.yml) · [Конфигурация SonarQube](../ci/sonar-project.properties)

## Что проверяет GitHub

При push, pull request и ручном запуске выполняется [IDE Quality Gate](../.github/workflows/quality.yml). На Ubuntu запускаются Ruff, проверка синтаксиса JavaScript, сценарии локального сервера и браузерные проверки в Chromium. Тесты создают временные проекты и профили. Лицензия 1С, пользовательская база и выгрузка с диска разработчика для этого набора не нужны. Для pull request, `main` и ручного запуска те же серверные и браузерные тесты идут на macOS и Windows.

SonarQube Community Build 26.12 работает на временном сервере внутри runner. Сканер ждёт вердикта сервера. В [ci/sonar.py](../ci/sonar.py) заданы общие пороги для каждого проверяемого снимка, включая первый скан. Ошибка анализа, отсутствие обязательной метрики и неполный набор условий завершают проверку с ошибкой.

| Условие | Порог |
|---|---:|
| Замечания Sonar категории Bug | 0 |
| Общее покрытие Sonar | ≥ 30% |
| Доля дублирующихся строк | ≤ 1% |
| Python, строки и ветви по coverage.py | ≥ 27% |
| Строки загруженных сценариев интерфейса по c8 | ≥ 30% |

Первые три условия применяет SonarQube. Последние два проверяет [ci/check.py](../ci/check.py) до сканирования. В Sonar учитываются сервер Python и веб-интерфейс в `ZCode/packages/desktop/one-c`, адаптер Electron в `src/main/oneC`, стартер и мост `bsl-electron`. Код импортированной основы ZCode за пределами этих модулей, зависимости редактора и графические ресурсы бренда исключены. LCOV собирается с открытой страницы управляемой формы через Chromium Profiler. Sonar учитывает и файлы без покрытия, поэтому процент отличается от отчёта c8.

В каждом запуске GitHub Actions есть таблица в Summary. Артефакт `ide-quality-*` хранится 30 дней. В нём находятся `coverage.xml`, `lcov.info`, `sonar.md`, `sonar.json` с условиями, метриками и замечаниями. При сбое сценария формы сохраняется снимок экрана. Только push в main обновляет сводку и SVG в отдельной ветке `codex/quality-metrics`. В сводке есть ссылка на измеренный коммит. Если тесты прервались до анализа, она сохраняет последний доступный результат. Задание анализа имеет только право чтения. Публикацию выполняет отдельное задание без запуска кода из артефакта.

## Воспроизведение

Из корня репозитория в отдельном окружении с Python 3.14 и Node.js 24.14.0 выполните команды ниже. На Linux для новой машины добавьте `--with-deps` при установке Chromium.

```sh
python -m pip install -r ci/requirements.txt
npm ci --prefix ci --ignore-scripts --no-audit --no-fund
python -m playwright install --only-shell chromium
cd ZCode/packages/desktop/one-c
python vendor.py --download-grammar
cd ../../../..
python ci/check.py
```

На Ubuntu и Windows тесты идут параллельно в двух группах. Обе собирают модуль чтения на Rust. Группа `native` сравнивает его с реализациями на Python и JavaScript, собирает и проверяет стартер, проверяет прокси, хранение данных и часть сценариев IDE. На Windows тесты в Edge ждут, пока проверка прокси вернёт системные настройки. Остальные файлы проверяет группа `ide`. На macOS весь набор идёт на одной машине.

На каждой машине CI одновременно выполняются до трёх файлов. Первыми идут самые долгие по замерам на Ubuntu и Windows. Порядок задают списки `NATIVE` и `IDE` в `tests/run_ide.py`. Новые файлы `test_starter_*.py` попадают в `native`, остальные по умолчанию в `ide`.

Перед анализом SonarQube задание `IDE tests and SonarQube` проверяет, что каждый файл тестов на Ubuntu прошёл ровно в одной группе, и объединяет данные покрытия Python. Отчёт Chromium поступает из группы с `test_reader.py`.

Локально `python ci/check.py` по-прежнему выполняет все проверки из примера выше. Команда `python tests/run_ide.py` запускает только `tests/ide`. Каждый файл идёт в своём процессе. По умолчанию число процессов равно числу ядер. Его можно изменить через `BT_TEST_JOBS`, а группу выбрать через `BT_TEST_SHARD`. Один файл запускает команда `python -m unittest discover -v -s tests/ide -p test_reader.py`.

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

Git-сценариям нужен модуль `ZCode/packages/desktop/out/main/oneCGit.js`. Его собирает одна команда, после неё можно запускать проверки:

```sh
python -B packaging/git_worker.py
python -B tests/check_git_projects.py
python -B tests/check_git_publish.py
python -B tests/check_perspectives.py
```

Для сборки хватает пакетов, которые ставит `npm ci --prefix ci --ignore-scripts`: esbuild с исполняемым файлом для текущей системы и zod. Полная установка `ZCode` через pnpm не нужна. Версии в `ci/package.json` совпадают с `ZCode/pnpm-lock.yaml`, при обновлении меняйте их вместе. Ключ `--ignore-scripts` обязателен: скрипт установки esbuild заменяет обёртку на JavaScript, которую запускает сборка.
