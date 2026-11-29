# Roadmap: GitHub Action и PyPI

Составлен 2026-11-28. Цель — чтобы findbrokenlinks можно было поставить одной командой
и подключить в чужой CI одной строкой:

```bash
pipx install findbrokenlinks
```

```yaml
- uses: as-mnt/findbrokenlinks@v1
  with:
    url: https://docs.example.org
```

## Готово, когда

- `pipx install findbrokenlinks` ставит пакет с PyPI, `findbrokenlinks --version` печатает
  версию релиза.
- `uses: as-mnt/findbrokenlinks@<ref>` — не `uses: ./`, action скачивается так же, как у
  пользователя — пишет сводку в job, валит job на битой ссылке, а SARIF после
  `upload-sarif` даёт алерты в Code Scanning; три примера из README работают как есть.
  Проверяется в этом репо на временной ветке до тега `v1.0.0`, после релиза — один
  прогон с `@v1` (решения 15, 16).
- Релиз — это `git tag vX.Y.Z && git push origin vX.Y.Z` и одно подтверждение в
  environment `pypi`. Без токенов в секретах.

## Что нашлось при разборе (2026-11-28)

- Имя `findbrokenlinks` свободно на PyPI и TestPyPI.
- Тегов нет. Версия `0.1.0` записана дважды: в `pyproject.toml` и в `__init__.py`.
  Разойдутся при первом же релизе. Флага `--version` у CLI нет.
- `package-data` ссылается на `templates/*.html.j2` и `*.md.j2`, а каталога `templates/`
  нет: остаток плана дня 0, jinja2 в итоге не использован.
- В README относительные ссылки (`LICENSE`, `docs/*.md`): на странице PyPI они
  сломаются.
- Exit code `1` означает и «нашлись ошибки», и «упал сам краулер»: необработанное
  исключение Python тоже даёт `1`. В CI их не различить.
- SARIF: `informationUri` — заглушка `https://example.local/...`, нет `driver.version`,
  `shortDescription` правила совпадает с кодом. В `artifactLocation.uri` лежит URL
  страницы, и Code Scanning такую загрузку отвергает целиком (этап 0). Поэтому README
  обещал то, что не работает: «SARIF outputs slot into GitHub Code Scanning»
  (README:49) и «swap `--format junit` for `--format sarif` and upload via
  `github/codeql-action/upload-sarif`» (README:318). Исправлено в `c7a89d0`: README
  говорит, что загрузка пока не работает.
- `/` и `/index.html` обходятся как две разные страницы, и находки с главной
  задваиваются. Видно на фикстуре этапа 0: `about.html` ссылается на `index.html`.
- Одна битая ссылка в футере сайта на 7800 страниц даёт 7800 находок. В Code Scanning это
  7800 алертов. В `grouped-json` эта проблема уже решена, в SARIF ещё нет.
- `tests/fixtures/` пуст: для самопроверки Action нужен статический сайт-фикстура.

## Решения за владельцем

Принято 2026-11-28:

1. **Состав:** полный вариант — PyPI + TestPyPI + Action. Вариант «только GitHub Release
   + `pip install git+…`» отклонён: пакет нужен и вне GitHub, например в GitLab CI.
2. **Версии:** первый релиз сразу `1.0.0`, вместе с Action и плавающим тегом `v1`.
   Промежуточного `0.2.0` на PyPI нет. Релизный пайплайн обкатываем на кандидатах
   `1.0.0rcN`, они уходят только на TestPyPI (этап 2).
3. **Marketplace:** не листим. Action подключается через `uses:` без Marketplace.
   Правило «в репо action-а нет workflow-файлов» поэтому не мешает.
4. **Публикация на PyPI** — только после ручного подтверждения: required reviewer
   в environment `pypi`. Загруженную версию на PyPI нельзя перезалить.
5. **Группировка в SARIF — по умолчанию**, ключ цели — `final_url`, как в `grouped-json`
   и в выходе `broken-targets` (принято по итогам этапа 0). Почему:
   - одна битая ссылка в футере не должна давать 7800 алертов;
   - Code Scanning принимает до 25 000 результатов на run, а если их больше, оставляет
     только 5 000 по severity. На большом сайте без группировки данные молча теряются;
   - все алерты висят на одной строке файла-якоря, и различает их только сообщение;
   - меняющийся счётчик в сообщении идентичность алерта не ломает (прогон 5).

   Флаг для прежнего поведения — по желанию, необходимости в нём спайк не показал.
6. **`authors` в pyproject** остаётся «findbrokenlinks contributors», без имени.

Принято 2026-11-28, по итогам этапа 4:

7. **Стартовый URL проверяется в CLI:** не `http(s)://` с хостом — exit 2. Раньше опечатка
   вроде `url: docs.example.org` давала одну находку `NETWORK_ERROR`, а с
   `fail-on: never` — зелёный job без проверки. Сделано в `165e029`.
8. **User-Agent по умолчанию** `findbrokenlinks/0.1 (+https://example.local)` меняется на
   `findbrokenlinks/<версия> (+https://github.com/as-mnt/findbrokenlinks)` до 1.0, на
   этапе 5 вместе с `informationUri`. С action-ом эта строка попадает в логи чужих
   серверов.
9. **Версии внутри `action.yml` для 1.0 не закрепляем:** `actions/setup-python@v7` по
   major-тегу, как в CI; зависимости пакета — диапазонами из `pyproject.toml`. Пин по SHA
   и Dependabot — возможное улучшение после 1.0.
10. **Windows-раннеры в 1.0 не поддерживаются:** action сразу падает с понятной ошибкой.
11. **Уровень аннотации — severity находки, а не порог `fail-on`.** С `fail-on: never`
    ошибка остаётся `::error`, хотя job зелёный: порог решает только код выхода.

Принято 2026-11-28, по итогам этапа 5:

12. **SARIF без `--sarif-anchor` — вариант A:** локации остаются URL-ами (первая
    страница-источник и `relatedLocations`) для других потребителей SARIF. Code Scanning
    такой файл отвергнет, README так и пишет. Вариант B (exit 2 без якоря) не выбран.
13. **`help.markdown` в правилах до 1.0 не делаем:** есть `help.text` и `helpUri`.

Принято 2026-11-28, перед этапом 6:

14. **Ложное срабатывание `SOFT_404_PROBE` исправляется до 1.0.** Найдено ручным
    прогоном `check-site.yml` на example.com
    ([прогон](https://github.com/as-mnt/findbrokenlinks/actions/runs/46120793738)): `/`
    (200) и любой несуществующий путь (404) отдают побайтно одну страницу, и главная
    получала warning; на SPA — каждая страница. Сделано: проба запрашивает и главную
    хоста; если тела совпали, тела на хосте не сравниваются, вместо warning — одна
    находка `info` на главной. Отклонение от предложенного «сравнивать со стартовой
    страницей и выключать пробу»: сравниваем с главной (стартовая может быть удалённой
    страницей, у других хостов её нет), а сравнение редиректа (`final_url_match`)
    остаётся — иначе на сайтах с редиректом неизвестных адресов на `/` пропали бы
    настоящие срабатывания. Главная не помечается никогда.
15. **Отдельного тестового репо нет.** Action проверяется в этом репо на временной
    ветке, как спайк этапа 5: `uses: as-mnt/findbrokenlinks@<ref>` вместо `uses: ./`
    (GitHub скачивает архив action-а в свою папку без `.git`, рабочая папка — не код
    action-а), три примера из README как есть, `upload-sarif`. Потом ветка и анализы
    Code Scanning удаляются. Чистая вкладка Security без уборки через API не стоит
    публичного репо.
16. **Проверка — до тега `v1.0.0`.** Action ставит пакет из своего кода, PyPI ему не
    нужен. Ошибка, найденная до тега, стоит коммита, после — версии 1.0.1: загруженную
    версию не перезалить (решение 4). После релиза — один прогон с `@v1`: тег `v1`
    ставит job `major-tag`.

Принято 2026-11-28, по итогам ревью:

17. **Каталог отчётов action-а по умолчанию — свой на каждый запуск:**
    `$RUNNER_TEMP/findbrokenlinks/<host>`, затем `<host>-2`, … (первый несуществующий).
    Замечание ревью: второй запуск в той же job с общим каталогом оставлял в артефакте
    отчёты первого. Очистка всех форматов перед запуском (`09daecc`) это исправила, но
    тогда второй запуск стирал отчёты первого. Путь по умолчанию меняем до 1.0: потом
    смена сломала бы тех, кто вписал его в workflow. Каталог из `output-dir` по-прежнему
    очищается от отчётов перед запуском.

Принято 2026-11-29, по итогам второго ревью (`c7a89d0~1..f12ebd4`):

18. **Находки `info` не попадают в `junit` и `sarif`** (замечание 13, вариант а). Там
    каждая запись требует исправления: проваленный тест, хотя код выхода 0, и алерт в
    Code Scanning, который нечем закрыть. Единственная такая находка — заметка
    `SOFT_404_PROBE` «содержимое на хосте не сравнивается». В json, jsonl, csv, tsv,
    html, markdown, `grouped-json` и сводке action-а она остаётся.
19. **`output-dir: .` не защищаем, а описываем** (замечание 10, вариант а): у каталога
    по умолчанию свой каталог на каждый запуск (решение 17), а в заданном каталоге
    файлы с именами отчётов и `summary.md` удаляются перед запуском. Описано у входа в
    `action.yml`, в README — на этапе 6. Вести список записанных файлов не стали.
20. **Сдвиг `vN` через `GITHUB_TOKEN` работает и поверх изменённых workflow**
    (замечание 5, вариант а: проверено). Временная ветка `spike/major-tag`, workflow с
    теми же двумя командами, что у job `major-tag` в `release.yml` (`git tag --force`,
    `git push --force`, `contents: write`):
    [прогон 1](https://github.com/as-mnt/findbrokenlinks/actions/runs/46174544443) —
    коммит добавляет workflow-файл, тег создан (`[new tag]`);
    [прогон 2](https://github.com/as-mnt/findbrokenlinks/actions/runs/46174587079) —
    коммит меняет workflow-файл, тег сдвинут (`+ d9c4896...33f8515 (forced update)`).
    Запрет без права `workflows` касается новых коммитов с изменёнными workflow, а не
    ref-а на коммит, который уже в репо; на релизе тег ставится на коммит из `main`,
    запушенный владельцем, — тот же случай. Токен GitHub App или PAT не нужен. Тег и
    ветка удалены, прогоны остались.

Принято 2026-11-29, предложение владельца:

21. **Форма ручного запуска `check-site.yml` — со всеми опциями обхода** и значениями CLI
    по умолчанию (21 поле, у GitHub лимит 25 с декабря 2025); `fail-on` по умолчанию
    `never`. Значения сверяет `tests/test_check_site.py`. **У action-а отдельных входов
    на каждую опцию для 1.0 нет:** после 1.0 вход — часть API, добавить его позже можно
    без поломок, убрать — нельзя. Остальные опции — через `args`, как раньше.

Принято 2026-11-29, по итогам проверки исправлений второго ревью:

22. **Главная другого хоста освобождается, если приходит туда же, куда главная хоста
    эталона** (вариант а). Исправление замечания 4 (`3fecc05`) освобождало только главную
    своего хоста, и на сайте, где неизвестные адреса ведут на `/`, ссылка на
    `https://www.site.com/` → `https://site.com/` стала ложным срабатыванием: её конечный
    адрес совпадает с эталоном. Теперь проба запоминает, куда попала главная
    (`Baseline404.home_final_url`), и такие ссылки — алиасы главной — не помечаются;
    `https://old.site.com/` → `https://site.com/not-found` по-прежнему помечается.
    Варианты «вернуть освобождение по любому хосту» и «оставить» не выбраны.

Принято 2026-11-29, перед этапом 6:

23. **Этап 6 — в ветке `release-1.0.0` и PR в `main`**, PR открываю я (`gh pr create`),
    `main` до конца ревью не трогается. PR — последнее ревью перед тегом; что в нём не
    просмотрено после второго ревью — `c2fcc31..release-1.0.0`: форма `check-site.yml`,
    решение 22 и сам этап 6. Кандидата `1.0.0rc2` не будет: тег обязан быть в `main`, а
    `release.yml` уже прошёл репетицию на `v1.0.0rc1`.

## Этап 0. Спайк SARIF (≈30 мин)

В отдельной ветке загрузить через `github/codeql-action/upload-sarif` текущий SARIF
с краула фикстуры и посмотреть:

- примет ли Code Scanning `https://` в `artifactLocation.uri` или отвергнет загрузку;
- как выглядит алерт, если принял;
- стабильны ли алерты между двумя прогонами (без своих `partialFingerprints`).

Если не принял или выглядит плохо, план на этап 5: результаты крепятся к файлу
репозитория из `--sarif-anchor PATH` (например `mkdocs.yml`), URL уходит в `message` и
`logicalLocations`.

### Результаты (2026-11-28)

Ветка `spike/sarif`, workflow `sarif-spike.yml`, `github/codeql-action/upload-sarif@v4`
(4.39.5), пять прогонов. Фикстура: две страницы ссылаются на отсутствующую
`missing.html`, одна — на закрытый порт (`NETWORK_ERROR`). Варианты одного и того же
краула загружались под разными `category`. Вариант `anchor` — запасной план:
`artifactLocation.uri: README.md`, `region.startLine: 1`, URL в `message`.

1. **Code Scanning отвергает загрузку целиком, если в `artifactLocation.uri` стоит
   `http://` или `https://`.** Анализ создаётся с `results_count: 0` и ошибкой
   `SARIF URI scheme "https" did not match the checkout URI scheme "file"` на каждый
   результат, шаг `upload-sarif` падает. Документация: «If there is a mismatch between
   the URI scheme for the source root and one or more of the absolute URIs, the upload
   is rejected». Текущий SARIF в Code Scanning не загрузить.
2. **Запасной план работает.** Каждому результату — свой алерт. В заголовке алерта
   стоит `shortDescription` правила (сейчас голый код `HTTP_ERROR`). Ниже — сниппет
   строки 1 якоря и наше сообщение. `full_description`, `help`, `tool.version` пустые.
3. **Собственные ключи в `partialFingerprints` игнорируются.** Code Scanning учитывает
   только `primaryLocationLineHash` (документация: «Code scanning only uses the
   `primaryLocationLineHash`»). Если ключа нет, `upload-sarif` считает его по тексту
   строки якоря. Ключ `findbrokenlinks/v1` ни на что не повлиял: варианты с ним и без
   него делили одни и те же алерты.
4. **Без своего `primaryLocationLineHash` алерты стабильны, только пока не меняется
   строка якоря.** Новый коммит без правок даёт те же номера (прогон 2). Результаты на
   одной строке не схлопываются, сервер различает их по чему-то ещё. Правка строки 1
   `README.md` закрыла все алерты и открыла их заново под новыми номерами (прогон 3).
5. **Со своим хешем в `primaryLocationLineHash` алерты стабильны.** После правки строки
   якоря и смены текста всех сообщений номера сохранились, а сообщение обновилось на
   месте. Алерт по убранной ссылке перешёл в `fixed`, новых алертов нет (прогон 5).

Прогоны:
[1](https://github.com/as-mnt/findbrokenlinks/actions/runs/46100995269) — отказ
http/https и первый anchor;
[2](https://github.com/as-mnt/findbrokenlinks/actions/runs/46101166515) — стабильность;
[3](https://github.com/as-mnt/findbrokenlinks/actions/runs/46101336014) — правка якоря;
[4](https://github.com/as-mnt/findbrokenlinks/actions/runs/46101529477) — свой хеш, новая
база;
[5](https://github.com/as-mnt/findbrokenlinks/actions/runs/46101650699) — стабильность
своего хеша.

Ограничения из той же документации, важные для этапа 5: 25 000 результатов на run (при
превышении остаются 5 000 по severity), 10 MB на gzip-файл; из `locations` берётся
только первый элемент.

Не проверено:
- что будет, если якорного файла нет в репо;
- как алерт на `якорь:1` выглядит в PR. По документации алерт показывается в PR, только
  если его строки попали в diff.

## Этап 1. Пакет, готовый к PyPI (вечер)

- `pyproject.toml`:
  - `dynamic = ["version"]` из `findbrokenlinks.__version__` (один источник версии);
  - `readme = "README.md"`, `license = "MIT"` + `license-files` (PEP 639, поднять
    `setuptools>=77`);
  - `[project.urls]` (Homepage, Issues, Changelog), `classifiers`, `keywords`;
  - убрать мёртвые `templates/*.j2` из `package-data`.
- CLI: `--version`.
- README: абсолютные ссылки на GitHub вместо относительных, установка через
  `pip`/`pipx`, бейдж PyPI. Обещание загрузки SARIF в Code Scanning уже убрано
  (`c7a89d0`); вернуть пример загрузки на этапе 6, когда этап 5 её починит.
- `CHANGELOG.md` в формате Keep a Changelog, начиная с `0.1.0`.
- CI: job `package`: `python -m build` → `twine check --strict dist/*` → установка wheel
  в чистый venv → `findbrokenlinks --version` и smoke-краул фикстуры. Это ловит
  пропавшие в wheel `patterns/*.yaml`, чего editable-установка в текущем CI не видит.
  Версии actions поднять до работающих на Node 24: на `checkout@v4`, `setup-python@v5`,
  `upload-artifact@v4` раннер уже предупреждает, что Node 20 устарел (этап 0).
- Фикстура `tests/fixtures/site/`: `index.html` со ссылками на существующую страницу,
  отсутствующую страницу и картинку. Сервер — `python -m http.server`, без внешней сети.
  Заготовка есть в ветке `spike/sarif`. Явных ссылок на `index.html` не ставить: `/` и
  `/index.html` обходятся как разные страницы, и «ровно одна ошибка» превратится в две.
- Когда фикстура заберёт что нужно, удалить ветку `spike/sarif` и её анализы Code
  Scanning (15 тестовых алертов на этой ветке).

**Проверка:** `make check` зелёный; wheel из `dist/` ставится в пустой venv, и краул
фикстуры находит ровно одну ошибку.

### Статус (2026-11-28): сделано

Коммиты `589ae78` (метаданные, `--version`), `7f80a63` (фикстура), `3b39bb6` (job
`package`, `make package`, actions на Node 24), `6471b5a` (CHANGELOG), `f7a048a`
(README). Проверка выполнена:
- `make check` зелёный, 141 тест;
- job `package` в CI зелёный: twine `PASSED`, `findbrokenlinks 0.1.0`, 12 паттернов,
  ровно одна ошибка;
- wheel, из которого вырезан `builtin.yaml`, smoke-проверку не проходит (проверено
  локально).

Ветка `spike/sarif` и её 19 анализов в Code Scanning удалены. Прогоны в Actions
остались, ссылки из этапа 0 работают.

Что пошло не по плану:
- **Установка через PyPI и бейдж PyPI перенесены на этап 6.** До публикации они вели бы
  в никуда. Сейчас README ставит пакет через `pipx`/`pip install git+https://…` и
  прямо говорит, что на PyPI его ещё нет.
- **Встроенные паттерны проверяются отдельно.** `load_patterns()` молча пропускает
  отсутствующий `builtin.yaml`, поэтому краул фикстуры его пропажу не заметил бы.
  `scripts/smoke-wheel.sh` проверяет загрузку паттернов явно.
- **Исправлено отдельно, после этапа.** Тот же `continue` молча игнорировал
  несуществующий путь в `--patterns`. Теперь argparse-валидатор `_existing_file` даёт
  exit 2.
- **Попутно исправлено.** Пример CI в README делал `pip install -e .`, а в чужом
  workflow это ставит репо пользователя, а не findbrokenlinks.

## Этап 2. Релизный пайплайн и репетиция на TestPyPI (пара часов)

`.github/workflows/release.yml` на push тега `v*.*.*`. Тег кандидата (`v1.0.0rc1`,
версия по PEP 440) проходит только шаги 1–3: сборку и TestPyPI. Стабильный тег проходит
все шаги.

1. `verify`: тег совпадает с `__version__`, иначе стоп.
2. `build`: собрать один раз, `dist/` положить в артефакт.
3. `testpypi`: environment `testpypi`, `permissions: id-token: write`,
   `pypa/gh-action-pypi-publish` с `repository-url` TestPyPI.
4. `pypi`: `needs: testpypi`, environment `pypi` с ручным подтверждением владельцем, тот
   же action. Trusted publishing: токенов в секретах нет.
5. `github-release`: `gh release create` с файлами из `dist/` и секцией CHANGELOG.
6. `major-tag`: для стабильных релизов `>=1.0.0` передвинуть `vN` на новый тег.

Один раз руками (делает владелец, это его аккаунты):

- PyPI и TestPyPI → «pending publisher»: владелец `as-mnt`, репо `findbrokenlinks`,
  workflow `release.yml`, environment `pypi` / `testpypi`;
- в настройках репо создать environments `pypi` (required reviewer — владелец)
  и `testpypi`;
- по желанию — ruleset, защищающий теги `v*` от удаления и перезаписи (кроме `v1`).

**Проверка:** по тегу `v1.0.0rc1` пакет появился на TestPyPI, а на PyPI ничего не ушло.
В чистом окружении работает установка:

```bash
pip install -i https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ \
    findbrokenlinks==1.0.0rc1
```

Зависимости (httpx и прочие) берутся с настоящего PyPI: на TestPyPI их нет. Каждая
следующая репетиция — новый `rcN`, потому что TestPyPI тоже не даёт перезалить версию.

### Статус (2026-11-28): сделано, репетиция `v1.0.0rc1` прошла

`release.yml` + `scripts/release.py` (26 тестов), процесс описан в `docs/context.md`,
раздел «Релизный процесс». `actionlint` (с shellcheck) чистый. Живого прогона ещё не
было: он требует ручных шагов выше.

Сверх плана, всё до любой загрузки:
- версия только в канонической форме PEP 440 (`X.Y.Z`, `X.Y.Z{a,b,rc}N`), чтобы тег,
  `__version__` и имена файлов в `dist/` были одной строкой;
- тегированный коммит должен быть в `main`;
- для стабильной версии в CHANGELOG должна быть непустая секция `## [X.Y.Z]`, иначе
  GitHub Release упал бы уже после загрузки на PyPI;
- у environment `pypi` должен быть required reviewer. Job, который ссылается на
  несуществующий environment, создаёт его сам и без защиты, и загрузка ушла бы без
  подтверждения (решение 4). Для кандидата это только warning, поэтому репетиция
  покажет, что проверка работает;
- `build` прогоняет `scripts/smoke-wheel.sh` на том же wheel, что уходит в артефакт;
- для TestPyPI стоит `skip-existing`: перезапуск стабильного релиза после сбоя
  позднего job-а не застрянет на уже загруженной версии.

Ручные шаги выполнены 2026-11-28:
- pending publishers на PyPI и TestPyPI добавил владелец;
- environments созданы через API: `pypi` (required reviewer `as-mnt`, без *prevent
  self-review*) и `testpypi` (без reviewer). Оба разрешают деплой только с тегов
  `v*.*.*`, так что job из любой ветки ими не воспользуется. Смотреть:
  https://github.com/as-mnt/findbrokenlinks/settings/environments

Репетиция: `b4adc42` (`__version__ = "1.0.0rc1"`), тег `v1.0.0rc1`,
[прогон](https://github.com/as-mnt/findbrokenlinks/actions/runs/46108559458).
- `verify`, `build` и `testpypi` зелёные; `pypi`, `github-release` и `major-tag`
  пропущены, как и положено кандидату. В логе `verify` есть «environment 'pypi'
  requires a reviewer»: токен job-а правила environment читает.
- На TestPyPI есть `1.0.0rc1`, wheel и sdist. На PyPI пакета нет (404).
- Wheel с TestPyPI побайтно совпадает с артефактом CI, прошедшим smoke (sha256
  `ed9ce896…`). `scripts/smoke-wheel.sh` на скачанном wheel проходит: `--version`,
  12 паттернов, ровно одна ошибка.
- У wheel есть PEP 740 provenance: издатель GitHub `as-mnt/findbrokenlinks`,
  `release.yml`.

Проверка установки — не командой выше. С `-i test.pypi.org --extra-index-url pypi.org`
pip берёт каждую зависимость из того индекса, где версия выше. На TestPyPI кто угодно
может выложить `httpx` с завышенным номером, и его код выполнился бы при установке.
Безопасный вариант: с TestPyPI взять только сам wheel, зависимости ставить с PyPI.

```bash
pip download --no-deps --only-binary :all: -i https://test.pypi.org/simple/ \
    -d /tmp/rc findbrokenlinks==1.0.0rc1
scripts/smoke-wheel.sh /tmp/rc
```

Что ещё не запускалось вживую: `pypi`, `github-release`, `major-tag`. Первый раз они
выполнятся на `v1.0.0` (этап 6). Необратим там только `pypi`, и он ждёт подтверждения.
Если после него упадёт `github-release` или `major-tag`, хватит перезапустить упавшие
job-ы: загрузка на PyPI не повторяется.

Мелочь, исправлена после прогона: имя пропущенного job-а показывалось невычисленным
(`move ${{ … }}`), теперь оно статичное.

## Этап 3. Доработки CLI под CI (пара часов)

- `--fail-on {error,warning,never}`, по умолчанию `error`: нынешнее поведение не
  меняется. Работает и в streaming-пути (`_run_streaming`).
- Коды выхода: `0` — нет находок на пороге и выше; `1` — есть; `2` — ошибка аргументов
  (argparse уже так делает); `3` — внутренняя ошибка краулера (обернуть `main`).
- Тесты на каждый код выхода и на `--fail-on` в обоих путях: batch и streaming.

### Статус (2026-11-28): сделано

`--fail-on` и контракт 0/1/2/3 описаны в README («Exit codes») и `docs/context.md`.
Тесты: `tests/test_exit_codes.py` проверяет каждый код в обоих путях, порог для
каждого severity и настоящий баг в воркере на фикстуре; содержимое `--patterns` — в
`test_cli_validation.py`. Всего 209 тестов. Мутации «ошибка воркера не
записывается» и «`>=` → `>` в пороге» тесты ловят.

Отклонения от плана:
- **Обернуть `main` мало.** Краулер глушит исключения по одному URL (`_worker`,
  «worker must not die on a single URL») и в `on_finding`. Баг в контроле или
  экстракторе до `main` не доходил и молча укорачивал отчёт, а код выхода оставался
  0 или 1. Теперь такие сбои собираются в `crawl(…, internal_errors=…)`, обход идёт
  дальше, отчёт пишется, а CLI выходит с 3. Код 3 важнее 1.
- **Код 1 был занят не только находками.** Неизвестный `--format` и неизвестный
  плейсхолдер в `-o` выходили через `SystemExit("…")`, то есть с кодом 1, как «нашлись
  битые ссылки». Теперь это `UsageError`, и код 2.
- **Битый `--patterns`** (неизвестный `target`, нет `regex`, плохой regex, синтаксис
  YAML) раньше падал посреди обхода, а после обёртки дал бы 3. Теперь файл
  загружается при разборе аргументов, и это код 2.

Не сделано, возможное улучшение: недоступный путь `-o` / `--output-dir` выясняется
только при записи, после полного обхода (код 3). Проверка до старта сэкономила бы
обход.

## Этап 4. GitHub Action (вечер)

Composite action в корне репо (`action.yml`) плюс модуль `findbrokenlinks.gha` со всей
логикой. В YAML только установка, всё остальное — в Python, который покрыт pytest.

Шаги `action.yml`:

1. `actions/setup-python` с `update-environment: false`: не трогает PATH и Python
   пользовательского job-а, отдаёт `python-path`.
2. venv в `$RUNNER_TEMP`, `pip install "$GITHUB_ACTION_PATH"`. Ставится ровно та версия,
   на которую пользователь указал в `@v1` / `@sha`; PyPI на этом шаге не нужен.
3. `python -m findbrokenlinks.gha`: собирает argv, запускает краул, пишет outputs,
   сводку и аннотации, возвращает код выхода.

Входы передаются только через `env:`, без подстановки `${{ inputs.* }}` в `run:`, чтобы не
было script injection. Для `run`-шагов composite action `INPUT_*` сам не выставляет —
пробрасываем явно.

| Вход | По умолчанию | Что |
|---|---|---|
| `url` | — | стартовый URL (обязательный) |
| `mode` | `internal+external` | как `--mode` |
| `fail-on` | `error` | как `--fail-on` |
| `formats` | `''` | дополнительные форматы; `grouped-json` и `sarif` пишутся всегда |
| `args` | `''` | прочие флаги CLI, разбираются `shlex.split` |
| `output-dir` | новый `$RUNNER_TEMP/findbrokenlinks/<host>` на запуск (решение 17) | куда писать отчёты |
| `python-version` | `3.12` | Python для venv action-а |
| `summary` | `true` | писать сводку в `$GITHUB_STEP_SUMMARY` |
| `annotations` | `true` | печатать `::error` / `::warning` |
| `max-annotations` | `10` | сколько аннотаций выводить |

| Выход | Что |
|---|---|
| `exit-code` | код выхода CLI |
| `errors`, `warnings` | число находок по severity |
| `broken-targets` | число различных `final_url` с ошибкой |
| `report-dir`, `sarif-file` | пути для `upload-artifact` / `upload-sarif` |

- **Сводка** строится из `grouped-json`: итоги по контролям и топ-N битых целей с примерами
  страниц-источников. Размер ограничиваем: у `$GITHUB_STEP_SUMMARY` лимит 1 MiB на шаг.
- **Аннотации** — только топ-N по группам: GitHub показывает ограниченное число аннотаций
  на шаг (точный лимит проверить на этапе 4), остальное есть в сводке.
- **SARIF action сам не загружает**: для этого нужен `security-events: write`, а
  в приватных репо — ещё и GitHub Code Security. Пример загрузки — в README.
- **`category` для `upload-sarif`** в примерах — отдельная на каждый сайт, например
  `findbrokenlinks/<host>`. Новая загрузка закрывает алерты своей категории, которых в
  ней нет (этап 0, прогоны 3 и 5). Поэтому два сайта в одной категории закрывали бы
  алерты друг друга. Это вывод из наблюдений, отдельно не проверялось.

**Самопроверка:** `.github/workflows/action.yml` на PR: поднять фикстуру
`python -m http.server`, вызвать `uses: ./` и проверить:

- `errors == 1`, а шаг упал при `fail-on: error`;
- шаг зелёный при `fail-on: never`;
- сводка непустая, `sarif-file` существует.

Матрица `ubuntu-latest` и `macos-latest`.

### Статус (2026-11-28): сделано

`action.yml`, `src/findbrokenlinks/gha.py`, `.github/workflows/action.yml`,
`tests/test_gha.py` (60 тестов, всего 279). Как устроено — `docs/context.md`, раздел
«GitHub Action». Проверено локально:
- `make check` зелёный; `actionlint` 1.7.12 по workflow-файлам чистый; скрипты шагов
  `action.yml` (их `actionlint` не смотрит) чистые по `shellcheck`;
- шаг установки из `action.yml`, запущенный руками: venv, `pip install` каталога
  action-а, `findbrokenlinks 1.0.0rc1`; шаг `gha` на фикстуре: exit 1, одна
  аннотация, outputs и сводка как задумано;
- `python -m` из репо с `yaml.py` в корне импортирует его вместо PyYAML и падает; с `-I`
  (так в `action.yml`) — работает.

Отклонения от плана:
- **Выход `summary-file`** (`summary.md` в `report-dir`). Иначе самопроверке нечем
  проверить «сводка непустая»: `$GITHUB_STEP_SUMMARY` чужого шага из следующего шага не
  прочитать. Пригодится и для комментария в PR.
- **`grouped-json` получил `issue_code_counts`** в каждой группе. Из одного
  `issue_codes` итоги по контролям — только оценка сверху: в группе могут быть
  находки с разными кодами.
- **`args` не может задавать то, что задаёт вход** (`--format`, `-o`, `--output-dir`,
  `--mode`, `--fail-on`, в том числе сокращения argparse), и `--help` / `--version`:
  шаг прошёл бы без обхода. Exit 2.
- **Перед обходом из `output-dir` удаляются файлы этого запуска.** Иначе при падении
  краулера outputs и SARIF взялись бы из отчёта прошлого запуска в том же каталоге.
- **Сбой самого `gha` — код 3.** Необработанное исключение дало бы 1, то есть «нашлись
  битые ссылки».
- **Windows не поддерживается:** шаг установки сразу падает с понятной ошибкой.
- `output-dir` по умолчанию задаётся в модуле, а не выражением в `action.yml`.
  Документация не говорит, вычисляются ли `${{ }}` в `inputs.*.default`.

Самопроверка на раннерах (`a2d45ec`,
[прогон](https://github.com/as-mnt/findbrokenlinks/actions/runs/46114673438)) зелёная на
ubuntu и macos: вызов с `fail-on: error` упал (`outcome: failure`, `exit-code` 1,
`errors` 1, `warnings` 0, `broken-targets` 1), вызов с `never` прошёл (`exit-code` 0,
`errors` 1). Outputs упавшего шага с `continue-on-error` доступны. SARIF с одним
результатом, `summary.md` совпадает с локальным. Аннотация в run:
`findbrokenlinks: HTTP_ERROR (404)` — `…/missing.html: HTTP 404. Found on …/.` Без
файла API показывает её с `path: .github`. Вызов с `fail-on: never` тоже даёт
`::error`: уровень аннотации — severity находки, а не порог.

**Лимит аннотаций.** Документация GitHub его не называет: ни страница workflow commands,
ни Actions limits (проверено 2026-11-28). Спайк в ветке `spike/annotations`
([прогон](https://github.com/as-mnt/findbrokenlinks/actions/runs/46114727486)): job из
пяти шагов, в каждом по 15 `::error`, `::warning` и `::notice` с номерами, и второй job
с одним таким шагом. Через API check-run аннотаций:
- **на шаг — первые 10 каждого уровня**, номера `01..10`, остальные выброшены;
- **на job — первые 50**: шаг 1 дал 30, шаг 2 — 20 (обрезан посередине), шаги 3–5 — ничего;
- на run общего лимита не видно: второй job получил свои 30;
- выброшенные видны в логе как `##[error]…`, но аннотациями не становятся. Ни
  предупреждения, ни ошибки об этом нет.

Отсюда поправка после спайка: `gha` выводит не больше 10 аннотаций каждого уровня,
`max-annotations` больше 20 ничего не меняет (так и написано в `action.yml`), а
`::notice` «осталось N» считает честно. Ветка спайка удалена.

Про сводку документация есть: 1 MiB на шаг, при превышении она не загружается и
появляется error-аннотация, сам шаг не падает; в job показывается до 20 сводок шагов.
Сводка `gha` ограничена построением (20 целей, по 3 примера, URL до 200 символов); тест
на 300 целях с длинными URL — меньше 64 KiB.

После этапа, по решению 7: стартовый URL проверяется в CLI (`165e029`).

## Этап 5. SARIF для Code Scanning (пара часов)

По итогам этапа 0 (подробности — в его результатах):

- **Location:** `--sarif-anchor PATH`, файл репозитория (например `mkdocs.yml`). Все
  результаты крепятся к его строке 1 (`region.startLine: 1`), URL цели и страницы —
  в `message` и `logicalLocations`. URL в `artifactLocation.uri` Code Scanning
  отвергает. В action — вход `sarif-anchor`.
- **Отпечаток** пишется именно в ключ `partialFingerprints.primaryLocationLineHash`.
  Другие ключи Code Scanning игнорирует. Если этого ключа нет, `upload-sarif` хеширует
  строку якоря, и любая её правка переоткрывает все алерты. В отпечаток идут правило и
  цель. Страница-источник входит в отпечаток только без группировки, а текст сообщения
  не входит никогда.
- **Группировка по умолчанию** (решение 5) — один результат на пару `ruleId` +
  `final_url`. Страницы-источники — выборка в `relatedLocations` и счётчик в сообщении.
  Различные `link_url`, приведшие к этой цели, тоже в сообщении. Тот же ключ, что в
  `grouped-json` и `broken-targets` (этап 4), чтобы три места не расходились.
- `informationUri` → `https://github.com/as-mnt/findbrokenlinks`, `driver.version`; у
  правил человекочитаемые `shortDescription`, `fullDescription`, `help`.
- User-Agent по умолчанию — `findbrokenlinks/<версия> (+https://github.com/as-mnt/findbrokenlinks)`
  (решение 8).
- Открытый вопрос (решён, решение 12): что делать без `--sarif-anchor` — оставить
  нынешний вид для прочих потребителей SARIF или требовать флаг.
- Тесты: отпечаток не зависит от текста сообщения и от содержимого якоря; при
  группировке результатов не больше, чем различных целей.

### Статус (2026-11-28): сделано

Коммиты `7144706` (User-Agent), `277b5fe` (SARIF). `reporters/sarif_reporter.py`
переписан, `--sarif-anchor`, вход action-а `sarif-anchor`,
новый `src/findbrokenlinks/targets.py`, `tests/test_sarif.py` (14 тестов), всего 307. Как
устроено — `docs/context.md`, раздел «SARIF и GitHub Code Scanning». Проверено локально:
`make check` зелёный, `actionlint` чистый. Мутации «сообщение в отпечатке», «якорь в
отпечатке» и «результат на каждую находку» тесты ловят.

Отклонения от плана:
- **`relatedLocations` — только без якоря.** По документации у `location` обязательна
  `physicalLocation`, а связанные локации Code Scanning показывает ссылками из сообщения
  (`[text](id)`). С URL загрузку отвергнут, с якорем все ссылки вели бы на ту же строку 1.
  Поэтому с якорем выборка страниц — в сообщении и `properties`.
- **Результатов ровно столько, сколько пар правило + цель**, а не «не больше, чем
  целей»: на блок WAF срабатывают `HTTP_ERROR` и `ANTIBOT_BLOCKED`, это два алерта на
  одну цель. Тест проверяет именно это.
- **Якорь action-а по умолчанию — файл workflow, который его запустил**
  (`GITHUB_WORKFLOW_REF`). Он гарантированно есть в репо на анализируемом коммите. Если
  workflow не из этого репо, якоря нет, и печатается `::warning`.
- **Цель вынесена в `targets.py`**: ключ, запись группы и текст описания. Их берут
  `grouped-json`, SARIF и `gha`, так что сообщение алерта и аннотации совпадают.
- **Репортеры получают `Config`** (`get_reporter(name, config)`): так SARIF узнаёт якорь.
- User-Agent по умолчанию (решение 8) сделан здесь же. Флаг для прежнего, негруппового
  SARIF (решение 5, «по желанию») не делался.

Открытый вопрос «что без `--sarif-anchor`» решён вариантом A (решение 12).

Из документации Code Scanning (SARIF support, проверено 2026-11-28): `shortDescription`,
`fullDescription` и `help.text` правила обязательны, описания — до 1024 символов;
`help.markdown`, если есть, показывается вместо `help.text`; в заголовке алерта
показывается первое предложение сообщения. Не документировано: что будет с алертом, если
файла якоря нет в репо, и что будет, если заданы и `category`, и
`automationDetails.id`. Из логов этапа 0 (прогоны 4–5): на каждый результат со своим
хешем `upload-sarif` пишет warning «found existing inconsistent fingerprint value» и
оставляет наш хеш.

Самопроверка action-а на раннерах (`277b5fe`,
[прогон](https://github.com/as-mnt/findbrokenlinks/actions/runs/46118326466)): на ubuntu и
macos SARIF привязан к `.github/workflows/action.yml:1`, отпечаток одинаковый на обеих ОС.

**Загрузка вживую** — спайк в ветке `spike/sarif-v2`. Фикстура краулилась через
`uses: ./` (якорь по умолчанию — файл workflow) и CLI-ем с `--sarif-anchor
docs/no-such-file.md`, оба SARIF загружены `upload-sarif@v4` в разные категории.
[Прогон 1](https://github.com/as-mnt/findbrokenlinks/actions/runs/46118376362),
[прогон 2](https://github.com/as-mnt/findbrokenlinks/actions/runs/46118502511):
- **Новый SARIF принят.** Анализы `complete`, ошибок и предупреждений нет, по одному
  результату, 7 правил, `tool: findbrokenlinks 1.0.0rc1`. Алерт: правило `HTTP_ERROR`,
  severity `error`, заголовок «Link returns an HTTP error», полное описание, справка и
  `help_uri` — из `title` / `description` / `help`. Локация `.github/workflows/…:1`,
  сообщение `http://127.0.0.1:8000/missing.html: HTTP 404. Found on http://127.0.0.1:8000/.`
- **Якорь на несуществующий файл тоже принят:** алерт с локацией
  `docs/no-such-file.md:1`. `upload-sarif` в этом случае не пишет warning про отпечаток:
  хешировать нечего. Для существующего якоря warning «found existing inconsistent
  fingerprint value» есть, наш хеш остаётся.
- **Алерт держится.** Прогон 2 поменял строку 1 workflow-файла (якорь) и добавил вторую
  страницу со ссылкой на `missing.html`. Номера алертов те же (#16, #17), сообщение
  обновилось на месте («Found on 2 pages, e.g. …»), новых алертов нет.

Четыре анализа спайка удалены через API (`confirm_delete`), алерты #16 и #17 исчезли
вместе с ними, ветка удалена. Других анализов в репо не было и нет. Прогоны в Actions
остались, ссылки работают.

Не проверено: как алерт на `якорь:1` выглядит в PR. По документации он виден в PR,
только если строка попала в diff.

## Этап 6. Документация и 1.0.0 (час)

- README, раздел «GitHub Action», три примера:
  1. проверка опубликованного сайта по расписанию (`schedule`); основа —
     `.github/workflows/check-site.yml` (ручной запуск, добавлен после этапа 5);
  2. сайт документации, собранный в том же job: `mkdocs build`, затем
     `python -m http.server` в фоне, затем `uses:` на `http://localhost:8000` — основной
     сценарий;
  3. загрузка SARIF в Code Scanning с нужными `permissions`.
- README, установка: `pipx install findbrokenlinks` / `pip install findbrokenlinks`
  вместо `git+https://…`, бейдж PyPI, пример CI — тоже с PyPI (перенесено с этапа 1).
- `CHANGELOG.md`: `[Unreleased]` → `[1.0.0] - <дата>`, ссылки сравнения от тега.
- `docs/context.md`: дописать про `gha`, коды выхода и релизный процесс.
- README у `output-dir`: не указывать корень репо, файлы с именами отчётов там удаляются
  (решение 19).
- Проверка до тега (решения 15, 16): временная ветка, `uses: as-mnt/findbrokenlinks@<ref>`,
  три примера из README, загрузка SARIF; потом удалить ветку и анализы.
- Тег `v1.0.0` → TestPyPI → PyPI (после ручного подтверждения) → GitHub Release → `v1`.
- После релиза — один прогон с `uses: as-mnt/findbrokenlinks@v1`.

### Статус (2026-11-29): сделано до тега

Ветка `release-1.0.0` (решение 23): `99ad463` — README (PyPI, раздел «GitHub Action»),
`tests/test_readme.py`; `71187ad` — `__version__ = "1.0.0"`, CHANGELOG `[1.0.0]`. Проверено
локально: `make check` (370 тестов), `make package`, `release.py verify v1.0.0` →
`major_tag=v1`, `actionlint` с shellcheck по трём примерам README.

**Проверка до тега** — временная ветка `try-1.0.0` (`9d9329c`): три примера README,
собранные из его блоков скриптом; изменены только `@v1` → `@release-1.0.0`, триггер
(`on: push`: расписание и ручной запуск на не-главной ветке не работают) и адреса.
- [Пример 1](https://github.com/as-mnt/findbrokenlinks/actions/runs/46234161340), сайт по
  расписанию, на `https://example.com` как есть, без checkout: зелёный, `findbrokenlinks
  1.0.0`, 0 находок, артефакт `link-report` выгружен.
- [Пример 2](https://github.com/as-mnt/findbrokenlinks/actions/runs/46234161324), mkdocs
  в том же job: сайт из двух страниц с `site_url: https://docs.example.org/` и битой
  ссылкой `old-page/`. Красный, как и должен: ровно одна находка (`old-page/` 404), код 1,
  аннотация `findbrokenlinks: HTTP_ERROR (404)`. Сервер в фоне пережил свой шаг, `curl`
  дождался его. Все 16 запросов — на localhost: `<link rel="canonical">` на
  `docs.example.org` и скрипт highlight.js с cdnjs (тема mkdocs, проверено локальной
  сборкой) `mode: internal` не трогает.
- [Пример 3](https://github.com/as-mnt/findbrokenlinks/actions/runs/46234161311), Code
  Scanning, на фикстуре `tests/fixtures/site`, поднятой на localhost: зелёный, анализ
  `findbrokenlinks/try-1.0.0` — 1 результат, 7 правил, `findbrokenlinks 1.0.0`, без
  ошибок; алерт #18 `HTTP_ERROR` на `.github/workflows/try-sarif.yml:1`.

Анализ удалён через API (`confirm_delete`), алерт #18 ушёл с ним, анализов в репо нет;
ветка `try-1.0.0` удалена, прогоны остались.

Отклонения от плана:
- Раздел «GitHub Action» — сразу после «Quick start», а не рядом с «CI integration»: для
  1.0 это основной способ подключения.
- В примере SARIF у `upload-sarif` нет `if: always()`: после упавшего обхода (код 3)
  неполный отчёт закрыл бы алерты, до которых обход не дошёл. С `fail-on: never` шаг
  падает только на кодах 2 и 3.
- `tests/test_readme.py` — сверх плана: без него таблицы README отстанут от `action.yml`.

Осталось: ревью PR (диапазон `c2fcc31..release-1.0.0`), мерж, тег `v1.0.0` на коммите из
`main` — по отдельной команде владельца, прогон с `@v1` после релиза.

## Оценка

Этап 0 — 30 мин; этап 1 — вечер; этапы 2 и 3 — вечер; этапы 4–6 — вечер. Итого 2–3 вечера.
Раз первый релиз — сразу `1.0.0`, на PyPI пакет появится только на этапе 6. Промежуточный
результат — кандидат `1.0.0rc1` на TestPyPI после этапа 2.

## Вне рамок

- Листинг в GitHub Marketplace (решено 2026-11-28) и `branding` в `action.yml` для него.

- Привязка находок к исходникам (Markdown → URL) для аннотаций прямо в diff PR.
- Docker-образ на GHCR.
- Проверка только изменённых в PR страниц.

## Источники

- Требования Marketplace к репо action-а: [GitHub Docs](https://docs.github.com/en/enterprise-cloud@latest/actions/how-tos/create-and-publish-actions/publish-in-github-marketplace);
  мнение, что правило о workflow-файлах не применяется: [Antora build-action](https://antora-supplemental.github.io/antora-build-action/manual/1.0/publishing-marketplace.html).
- Разрешение путей в SARIF для Code Scanning: [GitHub Docs, SARIF support](https://docs.github.com/en/enterprise-server@3.14/code-security/reference/code-scanning/sarif-support-for-code-scanning);
  проблемы результатов без файла: [ossf/scorecard-action#1149](https://github.com/ossf/scorecard-action/issues/1149).
- Отказ при несовпадении URI-схемы, «only uses the `primaryLocationLineHash`», лимиты
  SARIF: [GitHub Docs, SARIF support](https://docs.github.com/en/code-security/reference/code-scanning/sarif-support-for-code-scanning)
  (проверено 2026-11-28, этап 0).
