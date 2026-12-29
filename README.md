# Better Tools

Среда разработки для 1С:Предприятия. В Better Tools можно редактировать модули BSL, формы и метаданные, сравнивать исходники с информационной базой и запускать отладку.

[Группа обсуждения в Telegram](https://t.me/BetterTools_1c)

## Запуск

Открываете Better Tools впервые? Пройдите [первые шаги](docs/first-steps.md): от установки до остановки своего кода в отладчике.

Для Windows x64 скачайте [Better Tools Starter](https://github.com/Xelgo/better-tools/releases/latest), распакуйте ZIP и запустите `Better Tools Starter.exe`. Откройте **Настройки**, нажмите **Проверить обновления** и в окне **Версии** установите IDE. Если на компьютере нет Python 3.11 или новее, стартер предложит [установить его в профиль](docs/starter.md#установка-python) без прав администратора. Начиная с версии 1.1.5 стартер скачивает IDE и обновления без входа в GitHub и без GitHub CLI.

Для Linux x64 и Mac с Apple Silicon есть бета-версия: [как установить](docs/starter.md#linux).

Ещё до установки IDE и создания рабочей области можно [скачать BSL Analyzer](docs/starter.md#bsl-analyzer). В настройках стартера нажмите **Скачать** в строке **BSL Analyzer**. Файл будет доступен во всех рабочих областях профиля.

Выберите рабочую область или создайте новую. В **Навигаторе** откройте проект из Git или импортируйте конфигурацию из базы.

Команда `cargo run` в папке `starter/native` запускает стартер из исходников. Он открывает только установленную IDE. Чтобы открыть IDE из исходников, соберите её и выполните в корне репозитория `py starter/workspace.py start "Путь к рабочей области" --enable`.

[Первые шаги](docs/first-steps.md) · [Установка и сборка](docs/starter.md) · [Руководство пользователя](docs/guide.md) · [Настройка MCP](docs/guide.md#рабочая-область-и-mcp-для-агента)

## Синхронизация IDE с базой 1С

Видео о работе с информационной базой можно посмотреть на любой из двух площадок.

[**YouTube**](https://www.youtube.com/watch?v=sTx9H8XTOJs) · [**Rutube**](https://rutube.ru/video/6d55b4a9ae1bfeacba8791f54b440af2/)

## Публикация на Инфостарте

[![Инфостарт](https://infostart.ru/bitrix/templates/sandbox_empty/assets/tpl/abo/img/logo.svg)](https://infostart.ru/1c/articles/2886609/)

[Статья о Better Tools на Инфостарте](https://infostart.ru/1c/articles/2886609/)

## Как предложить изменения

Внесите изменения в отдельной ветке и откройте Pull Request в `main`. Опишите, что изменили и как проверили результат.

## Компоненты и лицензии

Better Tools использует [ZCode](https://github.com/zai-org/ZCode) от Z.AI ([Apache-2.0](ZCode/LICENSE)). Подсказки и диагностику кода предоставляет [BSL Analyzer 0.4.10](https://github.com/itrous/bsl-analyzer/tree/v0.4.10) ([MIT](licenses/BSL-Analyzer/LICENSE-MIT)).

Благодарим [alonehobo](https://github.com/alonehobo), автора [BslEdit](https://github.com/alonehobo/BslEdit), за разрешение использовать отдельные фрагменты кода BslEdit в Better Tools.

[Исходные проекты, изменения и лицензии](licenses/README.md)
