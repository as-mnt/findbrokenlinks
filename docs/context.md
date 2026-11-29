# Контекст реализации

Снимок проекта. Что построено, как это устроено, как расширять.

## Статус

- ✅ Все 7 контролей (включая `ANTIBOT_BLOCKED`) и 9 репортеров (`csv`, `tsv`, `json`, `jsonl`,
  `html`, `markdown`, `junit`, `sarif`, `grouped-json`)
- ✅ Async-краулер с воркер-пулом, token-bucket rate-limit, robots.txt, дедупликация по
  `final_url` после редиректов, страховка `--max-pages` против безграничных URL-пространств
- ✅ Защита от утечки extraction за пределы scope: при редиректе на чужой хост в режимах
  `internal` / `internal+external` тело не парсится (page mode сохраняет старое поведение)
- ✅ Content-type guard: HTMLExtractor не дёргается на не-HTML ответах (JS, CSS, JSON) —
  иначе bs4 интерпретирует JS-строковые литералы как настоящие `<a>`/`<img>` теги
- ✅ Honest-but-well-formed запросы: Fetcher шлёт `Accept` и `Accept-Language` рядом с
  идентифицирующим UA, что снимает большую часть WAF-false-positive (типа ras.ru)
- ✅ Anti-bot detection: распознаёт DataDome, PerimeterX, Cloudflare, Akamai, Imperva,
  DDoS-Guard и login-walls (401) — помечает как warning, а не error
- ✅ Ленивый baseline-404 probe на каждый внутренний хост
- ✅ Streaming-фетчер: бинарные ответы (PDF/архивы/видео) **не качаются вовсе**, текстовые
  читаются чанками до `--max-body-bytes` (default 1 MB); ловит только HTML/plaintext, не JS/CSS
- ✅ Streaming-отчёт: при выборе одного streamable формата (`csv` / `tsv` / `jsonl`) находки
  пишутся в файл **по мере появления** — можно `tail -f` во время обхода
- ✅ CLI с режимами `page` / `internal` / `internal+external`, выбором форматов,
  `--enable-checks` / `--disable-checks`; все числовые параметры валидируются argparse-валидаторами
- ✅ Soft-404 паттерны с 4 target'ами: `title` / `h1` / `body` / `raw` (нетронутый HTML)
- ✅ Fetcher классифицирует ошибки как `timeout` / `dns` / `ssl` / `ssl_chain` / `connect` / `network`
  (SSL-failures не валятся в общую "connect" корзину). Неполная цепочка (`ssl_chain`,
  сервер не прислал intermediate CA) **по умолчанию не блокирует обход**: запрос
  ретраится без верификации и страница обходится, но фиксируется как `NETWORK_ERROR`
  warning. `--insecure` / `-k` отключает верификацию полностью
- ✅ Plugin auto-discovery: новый check/reporter = файл с `@register`, `__init__.py` править не нужно
- ✅ Makefile с целями для setup / test / lint / типовых запусков (`run-jsonl`, `run-grouped`,
  `check` = CI gate, `package` = проверка wheel)
- ✅ 370 тестов (юнит + интеграционные на локальном Starlette и на статической фикстуре
  `tests/fixtures/site/`), все зелёные
- ✅ GitHub Actions CI (push и PR в `main`, раз в неделю по расписанию — на свежих зависимостях):
  Python 3.11/3.12/3.13 + ruff + **blocking** mypy + job `package`
  (build → `twine check --strict` → wheel в чистом venv → smoke-краул фикстуры)
- ✅ Пакет готов к PyPI (этап 1 `docs/roadmap.md`): версия в одном месте
  (`__version__`, pyproject читает её динамически), `--version`, PEP 639-лицензия,
  URL-ы проекта, `CHANGELOG.md`. 1.0.0 на PyPI с 2026-11-29 (тег `v1.0.0`, `v1` → он же)
- ✅ GitHub Action (этап 4 roadmap): composite `action.yml` в корне + модуль
  `findbrokenlinks.gha`; самопроверка `.github/workflows/action.yml` на ubuntu и macos.
  Документация — README, раздел «GitHub Action»: таблицы входов и выходов и три
  workflow, их сверяет с `action.yml` `tests/test_readme.py`. Тег `v1` ставит `release.yml`
- ✅ Опубликовано: https://github.com/as-mnt/findbrokenlinks

Размер кода: ~4080 LOC по `src/findbrokenlinks` + `tests/`.

## Раскладка файлов

```
findbrokenlinks/
├── .github/workflows/ci.yml            # GitHub Actions: тесты + lint + package
├── .github/workflows/release.yml       # по тегу v*.*.*: verify → build → TestPyPI → PyPI → release
├── .github/workflows/action.yml        # самопроверка action-а: uses: ./ на фикстуре, ubuntu + macos
├── .github/workflows/check-site.yml    # ручной запуск (workflow_dispatch): проверить любой сайт
├── action.yml                          # composite GitHub Action: только установка, логика в gha.py
├── .gitignore
├── CHANGELOG.md                        # Keep a Changelog; секция версии — заметки GitHub Release
├── LICENSE                             # MIT
├── Makefile                            # setup / test / check / package / run-* / clean
├── README.md                           # он же long description на PyPI: только абсолютные ссылки
├── pyproject.toml                      # version динамически из __version__
├── docs/
│   ├── task.md                         # исходная задача и Q&A
│   ├── plan.md                         # одобренный план — день 0, snapshot (не актуален)
│   ├── roadmap.md                      # план 1.0.0: PyPI + GitHub Action, этапы 0–6
│   └── context.md                      # этот файл
├── scripts/
│   ├── check_site_args.py              # форма check-site.yml → `args` action-а
│   ├── release.py                      # проверки релиза: тег ↔ __version__, CHANGELOG, vN
│   └── smoke-wheel.sh                  # wheel → чистый venv → --version, паттерны, краул фикстуры
├── src/findbrokenlinks/
│   ├── __init__.py                     # __version__ — единственный источник версии
│   ├── __main__.py                     # python -m findbrokenlinks
│   ├── cli.py                          # argparse + Config + batch/streaming пути
│   ├── gha.py                          # шаг GitHub Action: входы → краул → outputs/сводка/аннотации
│   ├── config.py                       # dataclass Config
│   ├── models.py                       # LinkRef / FetchResult / Issue / Finding
│   ├── crawler.py                      # async фронтир + воркеры + probe + on_finding
│   ├── fetcher.py                      # httpx streaming, классификация ошибок, body cap
│   ├── rate_limiter.py                 # token bucket, NoopLimiter
│   ├── robots.py                       # async-обёртка над urllib.robotparser
│   ├── scope.py                        # нормализация URL и фильтр по режиму
│   ├── targets.py                      # цель = final_url: группировка, запись группы, описание
│   ├── extractors/
│   │   ├── base.py                     # ABC Extractor
│   │   └── html.py                     # bs4: <a>/<img>/<script>/<link> + <base href>
│   ├── checks/                         # ← точка расширения (auto-discovery)
│   │   ├── base.py                     # Check ABC + REGISTRY + @register + active_checks
│   │   ├── http_status.py
│   │   ├── network_error.py
│   │   ├── redirect_to_home.py
│   │   ├── redirect_chain.py
│   │   ├── soft_404_pattern.py         # + load_patterns(extra)
│   │   ├── soft_404_probe.py
│   │   └── antibot.py                  # DataDome / PerimeterX / Cloudflare / Akamai / 401 login-wall
│   ├── reporters/                      # ← точка расширения (auto-discovery)
│   │   ├── base.py                     # Reporter ABC + REGISTRY + streaming API
│   │   ├── csv_reporter.py             # streaming
│   │   ├── tsv_reporter.py             # streaming
│   │   ├── json_reporter.py            # batch
│   │   ├── jsonlines_reporter.py       # streaming (NDJSON)
│   │   ├── html_reporter.py            # batch (группировка по source_page)
│   │   ├── markdown_reporter.py        # batch
│   │   ├── junit_reporter.py           # batch
│   │   ├── sarif_reporter.py           # batch — результат на правило + цель, якорь, отпечаток
│   │   └── grouped_json_reporter.py    # batch — агрегирует findings по final_url (targets.py)
│   └── patterns/builtin.yaml           # 12 soft-404 паттернов (RU/EN, WP/Drupal/Bitrix/…)
└── tests/
    ├── conftest.py                     # Starlette fake-server (uvicorn в потоке) + fixture_site
    ├── fixtures/
    │   ├── README.md                   # контракт: ровно одна битая ссылка
    │   └── site/                       # index.html → about.html, logo.png, missing.html (404)
    ├── test_scope.py
    ├── test_extractor.py
    ├── test_checks.py
    ├── test_reporters.py
    ├── test_sarif.py                   # SARIF: правило+цель, отпечаток, якорь, тексты правил
    ├── test_fetcher_streaming.py       # PDF не качается, HTML обрезается по cap
    ├── test_streaming.py               # on_finding callback + JSONL + CLI streaming
    ├── test_extension.py               # доказывает расширяемость через @register
    ├── test_autodiscover.py            # plugin auto-discovery: новый файл подхватывается
    ├── test_cycles.py                  # link-цикл / self-loop / redirect loop
    ├── test_max_pages.py               # --max-pages ограничивает enqueue
    ├── test_scope_leak.py              # extract не уходит на чужой хост при редиректе
    ├── test_cli_validation.py          # числовые границы CLI-флагов
    ├── test_fetcher_headers.py         # Accept/Accept-Language шлются
    ├── test_fetcher_error_classification.py  # SSL/DNS/timeout/connect различаются
    ├── test_antibot.py                 # детектор WAF-блокировок и login-walls
    ├── test_grouped_reporter.py        # grouped-json: aggregation/sort/sample-cap
    ├── test_content_type_guard.py      # не парсим JS/CSS как HTML
    ├── test_fetcher_ssl_chain_fallback.py  # неполная цепочка: ретрай без верификации
    ├── test_output_templates.py        # {host}/{date}/… в -o и --output-dir
    ├── test_sitemap.py                 # sitemap через Fetcher, его URL дают findings
    ├── test_version.py                 # --version == __version__ == metadata
    ├── test_release_script.py          # scripts/release.py: какие теги можно выпускать
    ├── test_check_site.py              # форма check-site.yml ↔ опции и умолчания CLI
    ├── test_exit_codes.py              # 0/1/2/3 и --fail-on, batch и streaming
    ├── test_gha.py                     # action: связка action.yml ↔ gha, входы, коды, сводка
    ├── test_readme.py                  # раздел README «GitHub Action» ↔ action.yml
    ├── test_fixture_site.py            # краул tests/fixtures/site → ровно одна ошибка
    └── test_crawler_integration.py     # end-to-end по локальному серверу
```

## Архитектура и потоки данных

```
       ┌──────────┐
seed → │  Config  │
       └────┬─────┘
            ▼
   ┌─────────────────┐         ┌──────────┐
   │     Crawler     │◄────────┤  Scope   │ filter (mode/host)
   │ (worker pool)   │         └──────────┘
   └──┬──────────────┘
      │ ──► Fetcher ──► httpx.AsyncClient.stream() — rate-limited, robots-aware
      │      │           (бинарные ответы не читаются; текст до max_body_bytes)
      │      ▼
      │   FetchResult ──► state.register_fetch() ──► flush pending LinkRefs ──┐
      │      │                                                                │
      │      ▼                                                                │
      │   HTMLExtractor (если расширяем + текстовый body)                     │
      │      │                                                                │
      │      ▼                                                                │
      │   LinkRef ──► state.register_link() ──► если target уже зафетчен ──► [Check].evaluate()
      │                                          иначе → pending_links                │
      │                                                                               ▼
      └─► queue.put(новые URL)                                              Issue? → Finding
                                                                                     │
                                                                       ┌─────────────┴───────────┐
                                                                       ▼                         ▼
                                                          state.findings (для batch)    on_finding(finding)
                                                                       │                         │
                                                                       ▼                         ▼
                                                          Reporter.render() (HTML/MD/…)  Reporter.stream_append()
                                                                                          (CSV/TSV/JSONL → файл)
```

**Ключевые инварианты:**

- Тело принадлежит `final_url`, а не запрошенному `url` — атрибутируем ссылки `final_url` и
  дедуплицируем через `extracted_from`, чтобы одну и ту же страницу, доступную разными путями,
  не парсить дважды.
- `pending_links[target_url]` копит LinkRef'ы, чьи цели ещё не зафетчены. При завершении
  фетча — все накопленные ссылки немедленно прогоняются через контроли и эмитятся.
- `on_finding` — sync-callback; стриминговый репортер пишет в файл с `flush()` после каждой
  находки, поэтому `tail -f` видит данные сразу.
- Исключение при обработке одного URL (в `_worker`) или в `on_finding` не останавливает
  обход: логируется, обход идёт дальше, а строка `"<url>: <Exc>: <msg>"` попадает в
  `internal_errors` (необязательный параметр `crawl()`). CLI по непустому списку
  выходит с кодом 3 — отчёт с дырами.

### Применяемые паттерны

- **Strategy + Registry** — `Check` и `Reporter` (`@register` декоратор → словарь `REGISTRY`)
- **Producer–Consumer** — `asyncio.Queue` + N воркеров
- **Composite** — паттерны soft-404 (встроенные + пользовательский YAML)
- **Factory** — `get_reporter(name)` по строке формата
- **Pipeline** — `Fetcher → Extractor → Checks → Reporter`
- **Observer** — `on_finding` callback для стриминговой записи отчёта

## Streaming vs batch: какой репортер какой

| Формат | Streaming | Почему |
|---|---|---|
| `csv` | ✅ | Header + строка на находку — независимые единицы |
| `tsv` | ✅ | То же, с табами |
| `jsonl` | ✅ | Newline-delimited JSON — одна находка = одна строка |
| `json` | ❌ | Единый документ с `summary` и массивом — нужны все находки |
| `html` | ❌ | Группировка по `source_page`, нужны все |
| `markdown` | ❌ | То же |
| `junit` | ❌ | Агрегированные `<testsuite tests=N failures=N>`; без находок `info` (`without_info`) |
| `sarif` | ❌ | Единый run-объект; без находок `info` (`without_info`) |
| `grouped-json` | ❌ | Aggregation по `final_url` требует знания всех findings |

CLI автоматически выбирает streaming-путь, если выбран **один** streamable формат. Multi-format
(`--format csv,html`) всегда идёт по batch-пути.

## Как добавить новый контроль

Никаких правок ядра. Создать файл `src/findbrokenlinks/checks/my_check.py`:

```python
from findbrokenlinks.checks.base import Check, CheckContext, register
from findbrokenlinks.models import FetchResult, Issue, LinkRef


@register
class MyCheck(Check):
    code = "MY_CODE"
    severity = "warning"  # или "error" / "info"

    def evaluate(self, link: LinkRef, fetch: FetchResult, ctx: CheckContext) -> Issue | None:
        if ...:
            return Issue(self.code, self.severity, "human-readable message", {"k": "v"})
        return None
```

Необязательные `title`, `description`, `help` (строки-атрибуты класса) — тексты правила в
SARIF: Code Scanning показывает их рядом с алертом. Без них правило называется кодом.

Файла в `checks/` достаточно — `__init__.py` сам подтягивает все submodules через
`pkgutil.iter_modules` (auto-discovery). Готово — контроль участвует во всех обходах,
включается/отключается через `--enable-checks` / `--disable-checks`.

Тест расширяемости: `tests/test_extension.py` показывает, что регистрация и работа
проходят без правок ядра.

## Как добавить новый формат отчёта

`src/findbrokenlinks/reporters/my_reporter.py`:

```python
from findbrokenlinks.models import Finding
from findbrokenlinks.reporters.base import Reporter, register


@register
class MyReporter(Reporter):
    name = "myfmt"
    file_ext = "myx"

    def render(self, findings: list[Finding]) -> str:
        ...
```

`reporters/__init__.py` тоже auto-discoverit submodules — править его не нужно. CLI
автоматически примет `--format myfmt`. Настройки запуска доступны как `self.config`
(`Config`, или `None`, если репортер создан без него, как в тестах): так SARIF получает
`--sarif-anchor`. Свой `__init__` может принимать `config` или не принимать ничего:
`get_reporter` смотрит на сигнатуру и во втором случае присваивает `config` после создания.

### Стриминговый репортер (опционально)

Если формат может писать инкрементально (по находке), выставить
`streaming: ClassVar[bool] = True` и реализовать `stream_start(out)`,
`stream_append(finding, out)`, `stream_finish(out)`. CLI автоматически
переключится на потоковую запись, если выбран один такой формат.

Примеры: `csv_reporter.py`, `tsv_reporter.py`, `jsonlines_reporter.py`. Стандартный паттерн —
писать в `out` и сразу делать `out.flush()`, чтобы внешний наблюдатель (`tail -f`) видел данные.

## Как добавить пользовательские soft-404 паттерны

YAML того же формата, что `patterns/builtin.yaml`:

```yaml
- name: my_cms_404
  target: title           # title | h1 | body
  regex: '(?i)not here'
```

Передаётся через `--patterns path/to/my.yaml`. Паттерны объединяются с встроенными
(Composite).

## CLI: справка

```
findbrokenlinks <URL> [options]      URL: http:// или https:// с хостом (порт 1–65535), иначе exit 2

Scope:
  --mode {page,internal,internal+external}   default: internal+external
  --depth N                                  default: 0 (unlimited)
  --max-pages N                              default: 10000 (0 = unlimited);
                                             страховка от безграничных URL-пространств
                                             (session-id, календари, search-facets)
  --use-sitemap                              подсасывать /sitemap.xml в очередь

Network:
  --rate-limit RPS               default: 5
  --concurrency N                default: 10
  --timeout SECONDS              default: 15
  --max-redirects N              default: 10
  --max-body-bytes N             default: 1048576 (1 MB) — cap на текстовые тела;
                                 бинарные ответы (PDF, изображения, архивы) не качаются вовсе
  --user-agent UA                default: findbrokenlinks/<версия> (+https://github.com/as-mnt/findbrokenlinks)
  --ignore-robots
  --insecure, -k                 отключить проверку TLS-сертификата (как curl -k).
                                 По умолчанию неполная цепочка (нет intermediate CA)
                                 и так не блокирует обход — ретрай без верификации +
                                 NETWORK_ERROR warning. Флаг нужен для прочих SSL-проблем
                                 (просрочка, self-signed, чужой хост): подавляет ssl/ssl_chain

Checks:
  --enable-checks code1,code2
  --disable-checks code1,code2
  --redirect-chain-threshold N   default: 3
  --patterns PATH                user yaml для soft-404; файл должен существовать и
                                 загружаться (проверяется при разборе аргументов → exit 2)
  --no-soft404-probe
  --fail-on {error,warning,never}
                                 с какого severity код выхода 1; default error,
                                 never — всегда 0 (кроме 2 и 3)

Output:
  --format fmt[,fmt...]          csv|tsv|json|jsonl|html|markdown|junit|sarif|grouped-json
                                 streaming: csv, tsv, jsonl — пишут по мере обхода
  --output PATH, -o PATH         default: stdout (один формат). Поддерживает шаблоны
                                 {host}, {date}, {time}, {ts}, {format}, {ext}
  --output-dir DIR               для нескольких форматов; default
                                 reports/{host}_{date}_{time}/. Файлы внутри
                                 называются {format}.{ext} (без коллизий json vs jsonl)
  --sarif-anchor PATH            sarif: все результаты на строку 1 этого файла репо
                                 (путь от корня, напр. mkdocs.yml); нужно для
                                 GitHub Code Scanning, URL-локации он отвергает

Misc:
  -v / --verbose
  --log-file PATH
  --version                      напечатать "findbrokenlinks X.Y.Z" и выйти
```

Коды выхода (константы `EXIT_*` в `cli.py`):

| Код | Когда |
|---|---|
| `0` | нет находок на пороге `--fail-on` и выше |
| `1` | есть находка на пороге `--fail-on` или выше |
| `2` | ошибка аргументов: argparse (в том числе стартовый URL не `http(s)://` с хостом или с портом вне 1–65535), `UsageError` (неизвестный формат, неизвестный плейсхолдер или кривой шаблон в `-o` / `--output-dir`), битый `--patterns`, `--log-file`, который не открыть |
| `3` | необработанное исключение в `main` (traceback в stderr) или непустой `internal_errors` после обхода; отчёт при этом записан, но неполный |

`3` важнее `1`. Порог считается одной функцией `_fails()` для batch- и streaming-пути.

## GitHub Action

Composite action в корне (`action.yml`). В YAML только установка, вся логика —
`src/findbrokenlinks/gha.py`, тесты — `tests/test_gha.py`.

Шаги `action.yml`:

1. `actions/setup-python` с `update-environment: false`: Python и PATH job-а
   пользователя не трогаются, action берёт `python-path` из outputs.
2. venv в `$RUNNER_TEMP/findbrokenlinks-venv` (`--clear`, каждый вызов с нуля),
   `pip install "$GITHUB_ACTION_PATH"` — ставится ровно та версия, на которую указывает
   `@v1` / `@sha`. На Windows шаг сразу падает с понятной ошибкой: путь `bin/python`
   и самопроверка есть только для Linux и macOS.
3. `python -I -m findbrokenlinks.gha`. `-I` обязателен: рабочий каталог — репо
   пользователя, и `python -m` без него импортирует оттуда, например, `yaml.py` вместо
   PyYAML (проверено). Относительные `output-dir` и `--patterns` считаются от него же.

Что делает `gha.run()`:

- Входы читает из `INPUT_*`. Composite action их сам не получает, поэтому `action.yml`
  передаёт каждый вход через `env:` и никогда через `${{ }}` внутри `run:`, иначе был бы
  script injection. Пустой вход означает значение по умолчанию (`DEFAULTS`). Тест сверяет
  входы, умолчания и outputs `action.yml` с модулем.
- Собирает argv CLI: `grouped-json` и `sarif` пишутся всегда, вход `formats` добавляет
  форматы, `args` разбирается `shlex.split`, URL — после `--`. Опции, которые задаёт
  вход (`--format`, `-o`, `--output-dir`, `--mode`, `--fail-on`, `--sarif-anchor`), в
  `args` запрещены. Их
  ищет парсер самого CLI, поэтому сокращения argparse (`--form`) тоже ловятся. `--help` и
  `--version` запрещены: шаг прошёл бы без обхода. Всё это exit 2.
- Без `output-dir` каждый запуск пишет в новый каталог `$RUNNER_TEMP/findbrokenlinks/<host>`,
  затем `<host>-2`, `-3`… — первый, которого ещё нет (`_new_default_dir`). Два запуска в
  одной job не смешивают и не стирают отчёты друг друга; путь — в output `report-dir`.
  Шаги job идут последовательно, `RUNNER_TEMP` раннер очищает на каждую job.
- Плейсхолдеры в `output-dir` разворачивает сам, чтобы знать итоговый путь для outputs.
  CLI разворачивает `--output-dir` ещё раз, поэтому фигурные скобки удваиваются.
- Перед обходом удаляет из `output-dir` отчёты всех форматов (`{format}.{ext}` по реестру
  репортеров) и `summary.md`, а не только те, что запишет этот запуск; остальные файлы
  не трогает. Иначе при падении краулера outputs и SARIF взялись бы из отчёта прошлого
  запуска, а формат, которого нет в этом запуске (два запуска в одной job с одним
  каталогом), попал бы в артефакт из `report-dir`.
- Запускает `cli.main(argv)` в том же процессе; `SystemExit` от argparse — код 2.
- Outputs, сводку и аннотации строит из `grouped-json`. *Находка* — ссылка на странице,
  *цель* — различный `final_url` (группа). `errors` / `warnings` — находки по severity,
  `broken-targets` — цели с ошибкой. Если отчёта нет (код 2 или падение), эти три
  outputs пустые, а не `0`. Итоги по контролям точные благодаря `issue_code_counts`
  в группах.
- Сводка (`$GITHUB_STEP_SUMMARY` и всегда `summary.md` в `report-dir`): вердикт по коду
  выхода, таблица находок и целей по severity, таблица по контролям, топ-20 целей (ошибки
  первыми, затем по числу ссылок) с выборкой страниц и «linked as» для редиректов. Размер
  ограничен построением: 20 целей, по 3 примера, URL до 200 символов. Лимит GitHub —
  1 MiB на шаг: при превышении сводка не загружается, шаг не падает. URL в markdown — code
  span, а `` ` ``, `|` и пробелы в нём percent-encoded.
- Аннотации: `::error` / `::warning` для первых `max-annotations` целей (по умолчанию 10),
  info не аннотируется. GitHub оставляет на шаг первые 10 аннотаций каждого уровня и 50
  на job, остальные молча выбрасывает: в логе они видны, аннотациями — нет. Это нигде не
  документировано, измерено спайком (этап 4 roadmap). Поэтому каждого уровня не больше
  10 (`GITHUB_ANNOTATIONS_PER_LEVEL`), и `max-annotations` больше 20 ничего не меняет.
  Если целей больше, добавляется `::notice`, сколько осталось.
  Экранирование — как в `@actions/core`: перевод строки в URL с чужого сайта не начнёт
  новую workflow-команду.
- Код выхода — код CLI. Сбой самого `gha` после обхода — 3, а не 1: необработанное
  исключение Python дало бы 1, то есть «нашлись битые ссылки».

- SARIF привязан к `--sarif-anchor`: вход `sarif-anchor` или, по умолчанию, файл
  workflow, который запустил action (`GITHUB_WORKFLOW_REF` минус `GITHUB_REPOSITORY/`).
  Этот файл есть в репо на анализируемом коммите — якорь обязан там быть. Если workflow
  не из этого репо, якоря нет и печатается `::warning`: такой SARIF Code Scanning
  отвергнет.

SARIF action не загружает: для этого нужны `security-events: write`, а в приватных
репо ещё и GitHub Code Security.

`.github/workflows/check-site.yml` — проверка любого сайта вручную: Actions → «Check a
site» → «Run workflow» или `gh workflow run check-site.yml -f url=… -f depth=2`. В форме
21 поле (GitHub разрешает 25): `url`, `mode`, `fail-on` (по умолчанию `never`, не `error`:
проверка чужого сайта не должна валить запуск), все опции обхода со значениями CLI по
умолчанию (числа — `number`, флаги — `boolean`), `formats` (`html,csv`) и `args` для
остального. Пустые `user-agent`, `enable-checks`, `disable-checks` — значение CLI (в
User-Agent версия, вписывать её в форму нельзя). Форма уходит в
`scripts/check_site_args.py` одним JSON в env (`toJSON(inputs)`), в скрипт ничего не
подставляется; он собирает `args` через `shlex.join`, пустое поле — опции нет (так и при
запуске без формы), перевод строки в значении — ошибка: иначе он задал бы ещё один output.
`tests/test_check_site.py`: аргументы из значений формы по умолчанию argparse разбирает
ровно в свои умолчания; каждая опция CLI — поле формы или в списке исключённых с причиной
(`-o`, `--output-dir`, `--sarif-anchor`, `--log-file`, `--patterns`). Отчёты (`grouped-json`,
`sarif` и `formats`) — артефакт `findbrokenlinks-report`. SARIF в Code Scanning этого репо
не грузится: алертам про чужие сайты там не место.

## SARIF и GitHub Code Scanning

`reporters/sarif_reporter.py`, тесты — `tests/test_sarif.py`. Почему так — этап 0 и 5
`docs/roadmap.md`.

- **Результат — на пару правило + цель** (`final_url`, `targets.py` — тот же ключ, что у
  `grouped-json` и outputs action-а). Битая ссылка в футере сайта на 7800 страниц —
  один алерт. Уровень — худший у находок этого правила, сообщение — `describe_target()`
  (тот же текст, что в аннотациях action-а) только по issues этого правила. Счётчики и
  выборка страниц — в сообщении и `properties`. Code Scanning держит до 25 000
  результатов на run; сверх этого оставляет 5 000 по severity.
- **Локация.** С `--sarif-anchor PATH` — строка 1 этого файла, цель — в
  `logicalLocations`, `relatedLocations` нет: Code Scanning требует у каждой
  `physicalLocation`, а все они указывали бы на ту же строку. Без якоря — первая
  страница-источник, остальные из выборки в `relatedLocations`; для других потребителей
  SARIF, Code Scanning такой файл отвергнет целиком (URL в `artifactLocation`).
- **Отпечаток** — `partialFingerprints.primaryLocationLineHash` = sha256 от
  `findbrokenlinks/v1`, правила и цели. Другие ключи Code Scanning игнорирует; без этого
  `upload-sarif` хеширует строку якоря, и её правка переоткрыла бы все алерты.
  Сообщение, страницы и якорь в отпечаток не входят — тесты это проверяют (и ловят
  мутации). `upload-sarif` на каждый результат пишет warning «found existing
  inconsistent fingerprint value»: это ожидаемо, наш отпечаток он оставляет.
- **Правила** — все зарегистрированные контроли: `shortDescription` / `fullDescription` /
  `help` из `title` / `description` / `help` класса (до 1024 символов), `helpUri` — раздел
  README «Built-in checks». `driver.version` = `__version__`, `informationUri` — репо.
- **Проверено загрузкой** (спайк этапа 5): Code Scanning принимает этот SARIF, алерт
  несёт тексты правила, переживает правку строки якоря и смену сообщения. Якорь на файл,
  которого нет в репо, тоже принимается: алерт показывает `путь:1`.

## Релизный процесс

`.github/workflows/release.yml` запускается push-ем тега `v*.*.*`. Всё, что решает,
можно ли выпускать, — в `scripts/release.py` (тесты: `tests/test_release_script.py`);
в YAML только связка шагов. Загрузка — trusted publishing (OIDC), токенов в секретах нет.

**Кандидат** (`vX.Y.ZrcN`, также `aN`/`bN`) — репетиция, уходит только на TestPyPI:

```bash
# src/findbrokenlinks/__init__.py: __version__ = "1.0.0rc1"; коммит в main
git tag v1.0.0rc1 && git push origin v1.0.0rc1
```

**Стабильная версия** (`vX.Y.Z`): в `__init__.py` `__version__ = "X.Y.Z"`, в
`CHANGELOG.md` `## [Unreleased]` → `## [X.Y.Z] - YYYY-MM-DD`, коммит в `main`, тег,
push. После TestPyPI job `pypi` ждёт подтверждения владельца в Actions (environment
`pypi` с required reviewer), потом GitHub Release с секцией CHANGELOG и файлами
`dist/`, потом плавающий тег `vN` переставляется на релиз (для `>= 1.0.0`).

Что проверяется до любой загрузки (job `verify`, затем `build`):

| Проверка | Зачем |
|---|---|
| тег = `v` + `__version__`, канонический PEP 440 (`X.Y.Z` / `X.Y.ZrcN`) | тег, версия и имена файлов в `dist/` — одна строка |
| тегированный коммит есть в `main` | не выпускать из случайной ветки |
| для стабильной — непустая секция `## [X.Y.Z]` в CHANGELOG | иначе GitHub Release упал бы уже после загрузки на PyPI |
| у environment `pypi` есть required reviewer (для кандидата — только warning) | job с несуществующим environment создаёт его без защиты, и загрузка ушла бы без подтверждения |
| `twine check --strict`, в `dist/` ровно sdist + wheel этой версии | на PyPI не перезалить |
| `scripts/smoke-wheel.sh` на этом же wheel | загружается ровно проверенный файл (артефакт `dist`) |

Проверить кандидата с TestPyPI — взять оттуда только сам wheel (зависимости с
TestPyPI не брать: там их может выложить кто угодно), и прогнать smoke:
`pip download --no-deps --only-binary :all: -i https://test.pypi.org/simple/ -d /tmp/rc
findbrokenlinks==1.0.0rc1 && scripts/smoke-wheel.sh /tmp/rc`.

Одна и та же версия на PyPI и TestPyPI второй раз не принимается: каждая репетиция —
новый `rcN`. Для TestPyPI стоит `skip-existing`, чтобы перезапуск стабильного релиза
(если упал более поздний job) прошёл мимо уже загруженной версии.

Однократная настройка (владелец): «pending publisher» на PyPI и TestPyPI (владелец
`as-mnt`, репо `findbrokenlinks`, workflow `release.yml`, environment `pypi` /
`testpypi`) и environments `pypi` (required reviewer) и `testpypi` в настройках репо.

## Команды Makefile

| Цель | Назначение |
|---|---|
| `make help` | Список целей |
| `make install` / `install-dev` | venv + runtime / +dev зависимости |
| `make test` / `test-unit` / `test-integration` | Тесты |
| `make lint` / `typecheck` | ruff / mypy (`src`, `tests`, `scripts`) |
| `make check` | **lint + typecheck + test одной командой** — повторяет CI-пайплайн локально, запускать перед `git push` |
| `make package` | То же, что CI-job `package`: sdist + wheel в `dist/`, `twine check --strict`, `scripts/smoke-wheel.sh` (нужна сеть) |
| `make run URL=…` | Дефолтный обход |
| `make run-page URL=…` | Только одна страница |
| `make run-internal URL=…` | Только внутренние |
| `make run-all URL=…` | Internal + проверка внешних |
| `make run-html URL=…` | HTML-отчёт (batch — пишется в конце) |
| `make run-json URL=…` | JSON-отчёт (batch — пишется в конце) |
| `make run-jsonl URL=…` | **Streaming JSONL** — `tail -f`-able во время обхода |
| `make run-grouped URL=…` | Сгруппированный по `final_url` JSON — компактный отчёт для больших сайтов |
| `make run-multi URL=…` | csv/json/html/markdown одновременно |
| `make smoke` | Быстрая проверка example.com |
| `make clean` | Снести venv, кеши, `build/`, `dist/`, отчёты |

Override-переменные: `URL=…`, `RATE=…`, `OUT_DIR=…`, `FLAGS=…` (доп. флаги в любой
run-таргет, напр. `make run-json URL=https://site FLAGS=--insecure`).

## История изменений после v0.1

- **Streaming fetcher + `--max-body-bytes`** (`706441d`) — `httpx.stream()` вместо `get()`;
  бинарные тела не качаются, текстовые читаются чанками с верхней границей.
- **Streaming report** (`d453d1b`) — `on_finding` callback в `crawl()`; streaming API у
  `Reporter`; новый формат `jsonl`; CLI авто-стримит для одного streamable формата.
- **Makefile run-jsonl** (`37f8a62`) — отдельный таргет для стриминга JSONL, с пояснением в
  комментарии когда выбирать его вместо `run-json`.
- **Cycle tests + `--max-pages`** — тесты `tests/test_cycles.py` фиксируют корректную
  обработку link-циклов / self-loop / redirect-loop. Добавлен `--max-pages` (default 10000)
  как safety net против безграничных URL-пространств; работает на уровне `enqueue()`.
- **Scope leak fix** — в режимах `internal` / `internal+external` краулер не парсит body,
  если `fetch.final_url` после редиректа оказался на чужом хосте. Раньше: решение
  `extract=True` принималось по URL запроса, тело же бралось у `final_url` — внешний редирект
  приводил к парсингу чужого контента. `tests/test_scope_leak.py` ловит регрессию.
- **Soft-404 raw target** — добавлен 4-й target `raw` (нетронутый HTML body) для паттернов,
  чьи сигнатуры живут в разметке: CSS-классы, server-signature, конкретные комбинации тегов.
  `nginx_default_404` и `tilda_404` переключены на `raw` — раньше они искали HTML в тексте
  после `BeautifulSoup.get_text()` и никогда не срабатывали. `load_patterns()` теперь валидирует
  `target` против `VALID_TARGETS = {'title', 'h1', 'body', 'raw'}` и падает с понятной ошибкой
  при опечатках в пользовательском YAML.
- **CLI numeric validation** — `--timeout`, `--concurrency`, `--max-body-bytes`,
  `--redirect-chain-threshold` теперь требуют `> 0`; `--depth`, `--max-pages`,
  `--rate-limit`, `--max-redirects` — `>= 0` (0 = unlimited / "не следовать"). Раньше
  отрицательные/нулевые значения молча принимались и приводили к неочевидному поведению
  (например, `--concurrency 0` маскировалось через `max(1, …)` в crawler'е).
  Валидация на уровне argparse — невалидные значения дают чистый exit 2 со ссылкой на флаг.
- **Drop unused runtime deps `jinja2` и `rich`** — оба фигурировали в плане (Jinja2 для
  HTML/MD-шаблонов, rich для прогресс-бара), но в реализации не использованы: HTML/Markdown
  репортеры собраны вручную через `html.escape` + f-strings, прогресс идёт через stdlib
  `logging`. Удалены из `pyproject.toml`. `plan.md` оставлен как исторический срез.
- **Plugin auto-discovery** — `checks/__init__.py` и `reporters/__init__.py` теперь
  обходят свои подмодули через `pkgutil.iter_modules` и импортируют их по одному. Раньше
  каждый новый плагин требовал ручного добавления строки в `__init__.py` — иначе
  `@register` не выполнялся. Теперь достаточно положить файл с декоратором в каталог.
  Тесты в `tests/test_autodiscover.py` подтверждают: синтетический check / reporter,
  записанный в каталог при тесте, подхватывается без правок ядра.
- **mypy CI-blocking** (`bd70494`) — исправлены 13 ошибок типизации: `Check.severity`
  типизирован как `Literal` (через alias `Severity`), доступ к bs4-атрибутам прикрыт
  `isinstance(value, str)` гардами через helper'ы `_str_attr` / `_first_rel`, добавлен
  `types-PyYAML` в dev-deps. `continue-on-error: true` снят с mypy-jobа в CI.
- **`make check`** (`685e0d2`) — агрегирующая цель `lint → typecheck → test`,
  зеркалит `.github/workflows/ci.yml`. Запускается локально перед push.
- **README/code alignment для `REDIRECT_CHAIN`** (`976c88f`) — README говорил `>`,
  код всегда работал на `>=`. Поправлен README + добавлен boundary-тест, пинающий
  `hops == threshold` как positive, `hops == threshold - 1` как negative.
- **Accept / Accept-Language headers** (`63bd735`) — Fetcher теперь отправляет
  стандартные `Accept` и `Accept-Language` помимо `User-Agent`. На реальном обходе
  `poi.dvo.ru` ссылка на ras.ru давала 7812 false-positive HTTP 403 — WAF ASP.NET
  возвращал 403 на минимальный запрос. UA остался прежним, спуфинга нет.
- **Reporter `grouped-json`** — новый batch-формат, схлопывает находки по `final_url`.
  Одна записть на уникальный целевой URL: `occurrences`, `distinct_source_pages`,
  `distinct_link_urls`, sample страниц-источников. На реальном отчёте дало 96.8%
  сжатие (80 MB → 2.4 MB). Plugin auto-discovery подхватил без правок ядра.
- **Check `ANTIBOT_BLOCKED`** — на реальном обходе tass.ru возвращал 403 от PerimeterX
  WAF, выглядел как сломанная ссылка. Новый чек ловит WAF-сигнатуры по заголовкам
  (`x-datadome-cid`, `x-sp-crid`, `x-sucuri-block`) и телу (Cloudflare interstitial,
  Imperva incident-id, generic "not a bot" / captcha-текст). Severity `warning` —
  это не сломано, это блок. `HTTP_ERROR` продолжает срабатывать параллельно,
  пользователь сам решает что фильтровать. Триггерится только на 4xx/5xx, чтобы
  слово "bot" в нормальной 200-странице не давало false positive.
- **Antibot extended coverage** (`0e511f2`) — `html.unescape()` перед body-matching ловит
  Akamai с entity-encoded "Reference&#32;&#35;..." (mdpi.com); `_Signature.header_value_re`
  ловит DDoS-Guard через `Server: ddos-guard`; добавлен `cf-mitigated` для Cloudflare.
  На реальном отчёте: 79/80 топ-403-групп распознаны как antibot.
- **SSL error classification** (`57d5092`) — `httpx.ConnectError` с упоминанием
  "ssl"/"certificate" в сообщении теперь даёт `error="ssl"`, а не `"connect"`.
  Российские госсайты с национальным CA (minobrnauki.gov.ru) больше не выглядят как
  "не отвечают вообще".
- **Login wall (401)** (`81b6d1e`) — `_Signature.status_codes` + fallback-сигнатура
  для bare 401 → `vendor="login_wall"`. Vendor-specific матчи (DataDome/PerimeterX
  с тем же 401) выигрывают первыми. 113 findings в реальном отчёте переехали из
  error в warning.
- **Content-type guard на extraction** (`a90e657`) — `_TEXT_TYPES` сужен до HTML/plaintext,
  и в `crawler._process()` добавлен `_is_html_content_type()` перед HTMLExtractor.
  Раньше Drupal-агрегированные JS-бандлы парсились как HTML, и bs4 интерпретировал
  JS-строковые литералы (`'<img src="'+png+'"/>'`) как настоящие теги — это давало
  фантомные "template-bug" findings.
- **Incomplete-chain recovery по умолчанию + `--insecure`** — раньше сайт с неполной
  цепочкой (сервер шлёт leaf без intermediate CA, напр. spectrumit.ru) валил весь
  обход: seed получал `error="ssl_chain"`, ссылок ноль, exit code 1, `make` печатал
  `Error 1`. Теперь `Fetcher` держит второй, verification-disabled клиент и при
  ошибке **именно `ssl_chain`** ретраит запрос через него; успех → страница
  обходится, `FetchResult.tls_warning="ssl_chain"`, `NetworkErrorCheck` выдаёт
  **warning** вместо error. Прочие SSL-ошибки (`ssl`: просрочка/self-signed/чужой
  хост) не ретраятся и остаются error. Новый CLI-флаг `--insecure` / `-k` отключает
  верификацию полностью (как `curl -k`) для случаев, которые дефолтное восстановление
  не покрывает. Makefile получил `FLAGS=…` для проброса. Тесты:
  `tests/test_fetcher_ssl_chain_fallback.py` (4), warning-кейс в `test_checks.py`,
  проброс флага в `test_cli_validation.py`.

- **Пакет для PyPI, этап 1 roadmap** (`589ae78`, `7f80a63`, `3b39bb6`, `6471b5a`,
  `f7a048a`). Версия была записана дважды (pyproject и `__init__.py`) — теперь
  `dynamic = ["version"]` из `__version__`, плюс `--version` и тест, что
  `--version` == `__version__` == metadata установленного пакета. PEP 639-лицензия
  (`setuptools>=77`), URL-ы, classifiers; мёртвые `templates/*.j2` убраны из
  `package-data`. Фикстура `tests/fixtures/site/` с ровно одной битой ссылкой
  (`about.html` ссылается домой через `./`: явный `index.html` задваивает находки,
  потому что `/` и `/index.html` обходятся как разные страницы). CI-job `package` и
  `make package`: wheel ставится в чистый venv вне дерева исходников, проверяются
  `--version`, загрузка встроенных паттернов (отдельно, потому что `load_patterns()`
  молча пропускает отсутствующий `builtin.yaml`) и краул фикстуры. Actions подняты до
  `checkout@v7` / `setup-python@v7` (Node 24). README: абсолютные ссылки (он же
  страница PyPI), установка через `pipx`/`pip` из GitHub до выхода на PyPI, пример CI
  больше не делает `pip install -e .` в чужом репо. `CHANGELOG.md`.
- **`--patterns` проверяет путь** — `load_patterns()` пропускает несуществующие файлы
  (`if not p.exists(): continue`), поэтому опечатка в имени пользовательского YAML
  молча выкидывала его паттерны. Теперь argparse-валидатор `_existing_file`: нет файла
  или это каталог → exit 2 со ссылкой на флаг. Тесты в `test_cli_validation.py`.

- **Релизный пайплайн, этап 2 roadmap** — `release.yml` + `scripts/release.py`
  (см. «Релизный процесс»). `scripts/` теперь тоже под ruff и mypy (Makefile и CI).
  `release.yml` проверен `actionlint` (с shellcheck) и живым прогоном на теге
  `v1.0.0rc1`: пакет на TestPyPI, на PyPI ничего, wheel совпадает с проверенным
  артефактом. Ветки `pypi` / `github-release` / `major-tag` впервые пойдут на `v1.0.0`.

- **Коды выхода и `--fail-on`, этап 3 roadmap.** `--fail-on {error,warning,never}`
  (default `error` — прежнее поведение). Контракт 0/1/2/3. Неизвестный формат и
  неизвестный плейсхолдер в `-o` раньше выходили через `SystemExit("…")` — это код
  **1**, то же, что «нашлись битые ссылки»; теперь `UsageError` → `parser.error` → 2.
  Битый `--patterns` раньше падал только внутри обхода; теперь проверяется при разборе
  аргументов → 2. Краулер глушил исключения по одному URL (`_worker`) и в
  `on_finding` — баг мог тихо укоротить отчёт при exit 0; теперь они собираются в
  `internal_errors` и дают 3. Ранги severity — общая константа `SEVERITY_RANK` в
  `models.py`. Тесты: `tests/test_exit_codes.py` (каждый код в обоих путях, порог ×
  severity, реальный баг в воркере на фикстуре), содержимое `--patterns` в
  `test_cli_validation.py`.

- **GitHub Action, этап 4 roadmap** — `action.yml` + `findbrokenlinks.gha` (см. раздел
  «GitHub Action») и самопроверка `.github/workflows/action.yml`: фикстура через
  `python -m http.server`, два вызова `uses: ./` (`fail-on: error` должен упасть,
  `never` — пройти), проверка outputs, `summary.md` и SARIF, на ubuntu и macos.
  `grouped-json` получил `issue_code_counts` в группах: без него итоги по контролям
  в сводке были бы только оценкой сверху. Имя файла отчёта `{format}.{ext}` вынесено в
  `cli.report_file_name()`, им пользуются CLI и `gha`.
- **SARIF для Code Scanning, этап 5 roadmap** — см. раздел «SARIF и GitHub Code
  Scanning». `--sarif-anchor`, результат на правило + цель, свой
  `primaryLocationLineHash`, тексты правил (`title` / `description` / `help` у `Check`),
  `driver.version`, настоящий `informationUri`. Группировка по цели вынесена в
  `targets.py`: `grouped-json`, SARIF и `gha` берут оттуда ключ и запись группы. Репортеры
  получают `Config` (`get_reporter(name, config)`). User-Agent по умолчанию —
  `findbrokenlinks/<версия> (+https://github.com/as-mnt/findbrokenlinks)`, одна константа
  `DEFAULT_USER_AGENT` для CLI и `Config` (решение 8).
- **Стартовый URL проверяется** — argparse-валидатор `_http_url`: нужна схема `http` /
  `https` и хост, порт (если есть) — число 1–65535, иначе exit 2; без схемы сообщение подсказывает `https://…`. Раньше
  `docs.example.org` или `ftp://…` обходились как одна находка `NETWORK_ERROR`: exit 1,
  а с `--fail-on never` — зелёный job, в котором ничего не проверено. В action это
  вход `url`. Тесты в `test_cli_validation.py` и `test_gha.py`.
- **`SOFT_404_PROBE` на сайтах «одна страница на любой адрес»** — проба (`_ensure_probe`)
  вслед за случайным адресом запрашивает главную хоста. Если тела совпали
  (`body_matches`), у эталона `compare_body=False`: тела на этом хосте не сравниваются,
  остаётся сравнение `final_url`, и одна находка `info` (`tag="probe"`, ссылка — главная,
  `reason: home_matches_baseline`) идёт через `_CrawlState.emit`. Раньше на example.com
  (`/` 200 и 404 побайтно одинаковы) был warning на главной, на SPA — на каждой странице,
  на сайте с редиректом неизвестных адресов на `/` — на главной. Главная (`is_home`)
  не помечается, если запрос и конечный адрес на одном хосте: `https://old.site/`, который
  попал на страницу 404 другого хоста, — битая ссылка (ревью, замечание 4). Главная
  чужого хоста освобождена, если пришла туда же, куда главная хоста эталона
  (`home_final_url`, его запоминает проба): `www.`-алиас на сайте, где неизвестные адреса
  ведут на `/` (проверка исправлений ревью, решение 22). Сравниваем с главной, а не со стартовой страницей: стартовой
  может быть как раз удалённая страница, и у других внутренних хостов её нет; цена —
  один запрос на хост. С отключённым `SOFT_404_PROBE` проба больше не шлёт запросов
  (`probe_wanted`). Тесты: `tests/test_soft404_probe_crawl.py` (фикстура `serve_app`),
  юнит в `test_checks.py`.
- **Второе ревью 2026-11-28** (диапазон `c7a89d0~1..f12ebd4`) — неверный ввод даёт
  код 2, а не 1 или 3: кривой шаблон пути (`_expand_template` ловит все ошибки
  `str.format`), неразбираемый URL в action (`_host_from_url`), `max-annotations: ²`
  (`_count` — только ASCII-цифры), `--log-file`, который не открыть (`_setup_logging`
  вне `try … except Exception`). `output-dir` с `}` без `{`: `Inputs.argv` удваивает
  скобки, только если в пути есть `{` — ровно когда CLI шаблон разворачивает.
  `SOFT_404_PROBE`: главная освобождена, если запрос и конечный адрес на одном хосте или
  она пришла туда же, куда главная хоста эталона (алиас, решение 22). Гонка пробы: хост помечается проверенным после пробы (`_probe_host` в `try …
  finally`), остальные воркеры ждут блокировку. `--sarif-anchor` отвергает `.`, `./`,
  путь с `/` на конце и `\`. Собственные `::warning` action-а в шаге (`printed`)
  вычитаются из лимита аннотаций. `get_reporter` создаёт репортер без аргументов, если
  его `__init__` их не принимает.
- **Форма `check-site.yml` со всеми опциями** — см. раздел «GitHub Action». У самого
  action-а для 1.0 отдельных входов на каждую опцию нет, остальное — через `args`
  (решение 21).
- **Документация и 1.0.0, этап 6 roadmap.** README: установка с PyPI, бейдж PyPI, раздел
  «GitHub Action» после «Quick start» — входы, выходы, три workflow (сайт по расписанию,
  сайт mkdocs в том же job, алерты в Code Scanning). `tests/test_readme.py`: таблицы — ровно
  входы и выходы `action.yml` с его умолчаниями, примеры разбираются и используют только
  их. `__version__ = "1.0.0"`, CHANGELOG `[1.0.0]`.

## Что осталось вне первой итерации

Намеренно не вошло — добавить, если потребуется:

- JS-рендеринг через Playwright (отказались на этапе планирования)
- Meta-refresh / JS-redirect детекция
- Возобновляемый обход (persist queue → disk)
- Авторизация (cookie / basic / OAuth)
- Параллельная проверка нескольких сайтов в одном запуске
- Прогресс-метрика (scanned / found) в реальном времени — пока пишем httpx-логи в stderr
