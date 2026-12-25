# Выпуск версий Фона

Документ описывает личный alpha-канал для macOS. Готовый ZIP устанавливается без Node.js; на другом Mac нужны Homebrew, Dia или Chrome и ручная установка unpacked-расширения.

## Схема версий

Используется числовой SemVer, совместимый с Chrome extension manifest:

- `0.1.0` — первая личная alpha;
- `0.1.1` — исправления без изменения протокола и состава данных;
- `0.2.0` — новые функции или заметные изменения поведения;
- `1.0.0` — первый стабильный выпуск после ручных проверок и решения вопросов подписи/распространения.

Канал `alpha` хранится в `release.json`, а не в суффиксе версии: Chromium не принимает версии вида `0.1.0-alpha.1`.

Одна команда синхронизирует версию в корневом и extension `package.json`, lockfile, manifest, Python-пакете и заголовке popup и нижней части настроек:

```bash
npm run version:set -- 0.1.1
npm run version:check
```

После `version:set` нужно отдельно описать изменения в README или changelog следующего выпуска.

## Состав артефакта

`npm run release` создаёт:

```text
release/
├── Fon-<version>-macos.zip
├── Fon-<version>-macos.zip.sha256
└── Fon-<version>-macos/
    ├── Install Fon.command
    ├── INSTALL.md
    ├── VERSION
    ├── release.json
    ├── manifest.sha256
    ├── installer/
    ├── launcher/Fon.app
    └── payload/
```

В ZIP входят собранное расширение, Python-сервис, скрипты запуска/настройки и установщик. Не входят `.env`, реальный токен, `.venv`, `node_modules`, модели, транскрипты, debug WAV и кэши. В собранном `config.js` остаётся placeholder, который установщик заменяет новым локальным токеном на целевом Mac.

`manifest.sha256` позволяет проверить файлы внутри распакованного bundle:

```bash
cd release/Fon-<version>-macos
shasum -a 256 -c manifest.sha256
```

`built_at` и SHA-256 относятся к конкретной сборке. Два запуска сборщика не обязаны давать одинаковый хеш ZIP.

## Обычный выпуск

1. Остановить рабочий сервис перед установкой поверх текущей версии; для самой сборки это не обязательно.
2. Установить новую версию и проверить синхронизацию.
3. Запустить полный релизный цикл:

```bash
npm run version:set -- 0.1.1
npm run release
```

`release` проверяет версии, запускает все unit/browser/Python-тесты, пересобирает расширение, проверяет отсутствие локального токена и запрещённых данных, создаёт ZIP и контрольные суммы.

`npm run release:fast` пропускает тесты и предназначен только для локальной отладки packaging. Передавать такой артефакт другому человеку не нужно.

## Автоматическая проверка установки

Эта проверка использует отдельные папки внутри игнорируемого `release/verify`, не скачивает модели и не меняет рабочую установку. Python-зависимости устанавливаются настоящие.

```bash
rm -rf release/verify
mkdir -p release/verify/unpacked release/verify/install
unzip -q release/Fon-<version>-macos.zip -d release/verify/unpacked

FON_INSTALL_CI=1 \
  "./release/verify/unpacked/Fon-<version>-macos/Install Fon.command" \
  --prefix "$PWD/release/verify/install/prefix" \
  --applications "$PWD/release/verify/install/Applications" \
  --skip-system-dependencies \
  --skip-running-check \
  --skip-models \
  --skip-browser
```

`--skip-running-check` нужен только для такого изолированного теста, если основной сервис уже занимает порт `8765`. В обычной установке флаг не используется.

Проверить запуск без моделей:

```bash
cd release/verify/install/prefix/app
FON_PORT=8877 FON_ASR_ENABLED=0 FON_LLM_ENABLED=0 \
  ../.venv/bin/python scripts/run_service.py
```

В другом терминале из той же папки:

```bash
FON_PORT=8877 ../.venv/bin/python scripts/smoke_session.py
```

После проверки остановить сервис через `Ctrl+C`. Затем повторить установщик с теми же путями и убедиться, что `.env`, токен и созданный вручную файл в `prefix/data` не изменились.

Эта проверка не заменяет установку на чистом физическом Mac с настоящими моделями, Dia/Chrome и живым созвоном.

## Обновление и откат

Обновление выполняется запуском `Install Fon.command` из нового ZIP:

- заменяется только `app` и launcher `Fon.app`;
- сохраняются `.env`, токен, `.venv`, модели, настройки расширения и транскрипты;
- путь `app/apps/extension/dist` остаётся постоянным, поэтому unpacked-расширение сохраняет ID;
- после установки нужно нажать Reload у расширения.

Автообновления пока нет. ZIP и `.zip.sha256` передаются вместе; перед установкой на другом Mac:

```bash
shasum -a 256 -c Fon-<version>-macos.zip.sha256
```

Для отката остановить сервис и запустить установщик из предыдущего сохранённого ZIP. Перед откатом через изменение формата данных нужно скопировать `~/Library/Application Support/Fon/data`; совместимость новых записей со старым кодом не гарантируется.

## Ручной release checklist

- чистая установка ZIP на другом Mac скачивает обе модели вне заменяемой папки `app`;
- `Fon.app` запускает сервис и не создаёт дубликат при повторном открытии;
- Load unpacked работает, после обновления ID и настройки расширения сохраняются;
- живой созвон даёт транскрипт и LLM-карточку;
- системный баннер подтверждён визуально именно в используемом браузере;
- ZIP не содержит секретов и личных записей, SHA-256 совпадает;
- версия в popup, настройках и `/health` совпадает с именем архива.

Подпись Developer ID, нотаризация, автоматические обновления, Native Messaging и публикация в Chrome Web Store не входят в текущий alpha-формат.
