# Збірка Zir SSH

Як зібрати Zir SSH для macOS, Windows і Linux, що виходить на виході і як це встановити.

## Перелік збірок

| Файл | Система | Що це | Як запускати |
|---|---|---|---|
| `zir-macos-arm64.dmg` | macOS, Apple Silicon (M1–M4) | `zir.app`: вікно програми й текстовий інтерфейс | відкрити `.dmg`, перетягнути `zir.app` в «Програми», запускати з Launchpad / Finder |
| `zir-windows-x86_64.zip` | Windows 10/11 | тека `zir` з `zir.exe`: вікно програми й текстовий інтерфейс | розпакувати, подвійний клік по `zir\zir.exe` |
| `zir-linux-x86_64.tar.gz` | Linux x86_64, glibc ≥ 2.35 | тека `zir` з виконуваним `zir`: вікно й текстовий інтерфейс | `tar xzf`, потім `zir/zir --install-desktop` додає пункт меню з вікном |
| `zir-linux-arm64.tar.gz` | Linux ARM64 (Raspberry Pi 4/5, Graviton) | те саме | те саме |
| `zir-macos-arm64` | macOS, Apple Silicon | один файл, лише текстовий інтерфейс | у терміналі: `./zir-macos-arm64` |
| `zir-windows-x86_64.exe` | Windows 10/11 | один `.exe`, лише текстовий інтерфейс | запуск із Windows Terminal (подвійний клік відкриває його там) |
| `zir-linux-x86_64` / `zir-linux-arm64` | Linux | один файл, лише текстовий інтерфейс | `chmod +x` і запуск у терміналі, зручно на серверах |
| `SHA256SUMS` | — | контрольні суми всіх файлів | `shasum -a 256 -c SHA256SUMS` |

Програма з вікном везе з собою Qt WebEngine (рушій сторінок на основі Chromium), тому важить близько 150 МБ в архіві, зате однаково виглядає на всіх системах. Вона зібрана текою (onedir), а не одним файлом: так стартує одразу, без розпаковування. Окремі файли (близько 15 МБ) не містять Qt і відкривають лише текстовий інтерфейс; на macOS такий файл при кожному запуску розпаковує себе, тож старт займає 3–7 секунд.

Режим вибирається так: подвійний клік по іконці (zir.app, `zir.exe` з архіву, пункт меню Linux) відкриває вікно, а команда `zir` у терміналі відкриває текстовий інтерфейс. `--gui` і `--tui` вибирають явно; `ZIR_TERMINAL=Terminal` (або `iTerm`) змушує zir.app відкривати текстовий інтерфейс у терміналі.

## Швидкий старт

```sh
make build        # збірка для цього комп'ютера  -> dist/
make build-all    # усі файли через GitHub Actions -> dist/
make test         # тести
```

На Windows без `make`:

```bat
python scripts\build.py
```

## 1. Локальна збірка (`make build`)

Збирає файли тільки для системи і процесора, на яких запущено команду. PyInstaller не вміє збирати під іншу систему, тому Windows-файл збирається лише на Windows.

**Що потрібно:** Python 3.11+ (3.12 рекомендовано). На macOS додатково Xcode Command Line Tools (`xcode-select --install`), бо потрібні `codesign`, `hdiutil` і `iconutil`.

**Що робить [scripts/build.py](../scripts/build.py):**

1. Створює окреме середовище `.venv-build/` і ставить туди Zir SSH разом із PyInstaller і PySide6 (extra `build` включає `gui`).
2. Збирає один файл `dist/zir-<система>-<процесор>[.exe]` за [packaging/zir.spec](../packaging/zir.spec) (режим `onefile`, без Qt).
3. Smoke-тест: `--version`, `--report --json --demo` і самоперевірка `ZIR_SELF_TEST=1`: текстовий інтерфейс запускається без екрана й відкриває «Файли».
4. Програма з вікном:
   - на macOS збирає `zir.app` (режим `app`), підписує ad-hoc підписом (`codesign -s -`), бо без цього Apple Silicon не запускає код, і пакує в `dist/zir-macos-<процесор>.dmg` разом із посиланням на «Програми»;
   - на Windows і Linux збирає теку `zir` (режим `gui`) і пакує в `dist/zir-<система>-<процесор>.zip` / `.tar.gz`;
   - перед пакуванням самоперевірка з `ZIR_SELF_TEST_WINDOW=1` відкриває вікно без екрана (`QT_QPA_PLATFORM=offscreen`) і проходить Fleet, усі 13 розділів демо-сервера, термінал і кожен діалог. Будь-яка помилка JavaScript на сторінці зупиняє збірку.

Результат на Mac з Apple Silicon:

```
dist/zir-macos-arm64        14.6 MiB   (один файл, текстовий інтерфейс)
dist/zir-macos-arm64.dmg   151.2 MiB   (zir.app з вікном; розпакований ~380 МБ)
```

Перед підписом і самоперевіркою `trim_qt()` у [scripts/build.py](../scripts/build.py) прибирає частини Qt, яких вікно не завантажує: 3D, мультимедіа, графіки, теми Qt Quick Controls, віртуальну клавіатуру, QML-імпорти, інструменти розробника Chromium і мовні файли Chromium, крім англійської та української. Це близько третини розміру. Якщо колись прибереться щось потрібне, самоперевірка вікна, яка йде після цього кроку, зупинить збірку.

## 2. Усі системи одразу (`make build-all`)

Запускає [.github/workflows/build.yml](../.github/workflows/build.yml). Workflow збирає файли паралельно на рідних машинах GitHub:

| Машина GitHub | Результат |
|---|---|
| `ubuntu-22.04` | `zir-linux-x86_64`, `zir-linux-x86_64.tar.gz` |
| `ubuntu-22.04-arm` | `zir-linux-arm64`, `zir-linux-arm64.tar.gz` |
| `macos-latest` | `zir-macos-arm64`, `zir-macos-arm64.dmg` |
| `windows-2022` | `zir-windows-x86_64.exe`, `zir-windows-x86_64.zip` |

На Linux-машинах workflow спершу ставить системні бібліотеки, потрібні Qt WebEngine (EGL, NSS, xkbcommon, xcb тощо), щоб самоперевірка вікна могла працювати без екрана.

На кожній машині спершу проходять тести, потім збірка зі smoke-тестом. Скрипт дочікується кінця, завантажує всі файли в `dist/` і рахує `SHA256SUMS`.

**Що потрібно:** [GitHub CLI](https://cli.github.com) (`gh auth login`) і репозиторій на GitHub з увімкненими Actions: ваш форк або [LavrinchukAndrii/zir-ssh](https://github.com/LavrinchukAndrii/zir-ssh), якщо у вас є права на запис. Workflow запускається для поточної гілки, тож зміни треба спершу запушити.

Після цього `make build-all` працює з будь-якої системи.

## 3. Реліз

```sh
git tag v0.1.0 && git push origin v0.1.0
```

Тег `v*` запускає ту саму збірку, а потім створює GitHub Release, до якого прикладено всі файли і `SHA256SUMS`.

Чекліст перед тегом:

1. Оновити версію в [zir/\_\_init\_\_.py](../zir/__init__.py) і [pyproject.toml](../pyproject.toml).
2. `make test` зелений.
3. `make build` і ручна перевірка: `./dist/zir-macos-arm64 --demo`, відкрити `.dmg` і запустити `zir.app` (має відкритися вікно).

## Встановлення для користувачів

### macOS

1. Відкрити `zir-macos-arm64.dmg` і перетягнути `zir.app` в «Програми».
2. Перший запуск: файл не підписаний сертифікатом Apple, тому macOS його заблокує. Є два способи обійти:
   - у Finder клацнути правою кнопкою на `zir.app` і вибрати «Відкрити», потім «Відкрити»;
   - або виконати в терміналі `xattr -dr com.apple.quarantine /Applications/zir.app`.
3. Подвійний клік відкриває вікно програми. Щоб натомість відкривався текстовий інтерфейс у Terminal або iTerm, задайте змінну середовища `ZIR_TERMINAL=Terminal` (або `ZIR_TERMINAL=iTerm`).
4. Якщо Zir SSH потрібен як команда в терміналі (текстовий інтерфейс; `zir --gui` відкриває вікно):
   ```sh
   sudo ln -sf /Applications/zir.app/Contents/MacOS/zir /usr/local/bin/zir
   ```
5. `Alt+1..9` — це Option+1..9, додатково нічого вмикати не треба.

### Windows

1. Завантажити `zir-windows-x86_64.zip`, розпакувати (наприклад, у `%LOCALAPPDATA%\Programs`) і двічі клацнути `zir\zir.exe`: відкриється вікно програми. Якщо з'явиться SmartScreen: «Докладніше» → «Виконати все одно». Ярлик на `zir.exe` можна закріпити в меню «Пуск».
2. Потрібен вбудований OpenSSH Client: Параметри → Програми → Додаткові компоненти → OpenSSH Client. У Windows 10 1809+ і Windows 11 він зазвичай уже є.
3. Текстовий інтерфейс: запустити `zir.exe` з Windows Terminal або PowerShell, або взяти окремий `zir-windows-x86_64.exe` (подвійний клік по ньому відкриває Windows Terminal).
4. Конфіг лежить у `%APPDATA%\zir\hosts.toml`. Під час першого запуску Zir SSH запропонує створити його сам.

### Linux

Програма з вікном:

```sh
mkdir -p ~/.local/opt && tar xzf zir-linux-x86_64.tar.gz -C ~/.local/opt
ln -sf ~/.local/opt/zir/zir ~/.local/bin/zir
zir --install-desktop      # іконка і пункт «Zir SSH» у меню застосунків (без sudo), відкриває вікно
```

Лише текстовий інтерфейс (наприклад, на сервері):

```sh
chmod +x zir-linux-x86_64
mkdir -p ~/.local/bin && mv zir-linux-x86_64 ~/.local/bin/zir
```

`--install-desktop` записує `~/.local/share/applications/zir.desktop` та іконку в `~/.local/share/icons/hicolor/512x512/apps/`. Якщо є вікно (PySide6), пункт меню запускає `zir --gui` без термінала; інакше відкриває текстовий інтерфейс у терміналі. Якщо після цього програма переїде в іншу папку, команду треба виконати ще раз.

## Іконка

Іконку малює [packaging/make_icon.py](../packaging/make_icon.py), готові файли лежать у репозиторії:

| Файл | Для чого |
|---|---|
| `packaging/icons/zir.icns` | `zir.app` (macOS) |
| `packaging/icons/zir.ico` | `.exe` (Windows), розміри 16–256 px |
| `packaging/icons/zir.png` | 1024 px, README / сайт |
| `zir/assets/zir.png` | 512 px, вбудована в бінарник для `--install-desktop` |

Перегенерувати після зміни дизайну (`.icns` створюється лише на macOS, бо потрібен `iconutil`):

```sh
.venv/bin/pip install pillow
.venv/bin/python packaging/make_icon.py
```

### Вікно інсталятора (.dmg)

`.dmg` збирає [dmgbuild](https://dmgbuild.readthedocs.io) за налаштуваннями з [packaging/dmg_settings.py](../packaging/dmg_settings.py): вікно 660×440, світлий фон зі стрілкою і підказкою «Перетягніть zir у Applications», іконки 128 px, том має іконку zir. Фон малює [packaging/make_dmg_background.py](../packaging/make_dmg_background.py) (лише macOS, бо потрібен `tiffutil`); якщо змінюєте позиції іконок, міняйте їх в обох файлах:

```sh
.venv/bin/python packaging/make_dmg_background.py
```

Новий Finder (macOS 27) показує власний тулбар навіть тоді, коли `.dmg` просить його сховати, а рядок шляху і статус-бар залежать від налаштувань користувача. Тому весь вміст фону вміщено у верхні ~300 pt вікна, щоб нічого не обрізалось.

## Файли пакування

```
Makefile                      make build / build-all / test / clean
scripts/build.py              уся логіка збірки, smoke-тест, .app/.dmg, GitHub Actions
packaging/entry.py            точка входу для PyInstaller; подвійний клік відкриває вікно (zir --gui)
packaging/zir.spec            onefile (без Qt), .app-бандл або тека gui з Qt WebEngine, іконки, Info.plist
zir/gui/                      вікно: Qt, міст до сторінки (QWebChannel), RPC-методи
zir/assets/gui/               сторінка вікна: HTML/CSS/JS (Preact + htm, uPlot, xterm.js), шрифти
packaging/make_icon.py        генератор іконок
packaging/icons/              готові іконки
packaging/dmg_settings.py     вигляд вікна .dmg для dmgbuild: розмір, позиції іконок, фон
packaging/make_dmg_background.py  генератор фону вікна .dmg
packaging/dmg/background.tiff     готовий фон (1x + Retina 2x)
.github/workflows/build.yml   збірка на 4 машинах і реліз за тегом
```

## Тестовий сервер у Docker

Для перевірки веб / PHP / MariaDB / атак і термінала на справжньому Linux у [tests/docker/](../tests/docker/)
є образ: Debian 12, nginx, PHP-FPM 8.2, MariaDB і sshd.

```sh
ssh-keygen -t ed25519 -N "" -f /tmp/zir-testkey
docker build -t zir-testhost tests/docker
docker run -d --name zir-testhost -p 127.0.0.1:2222:22 -p 127.0.0.1:8088:80 \
  -v /tmp/zir-testkey.pub:/root/.ssh/authorized_keys:ro zir-testhost
```

У `hosts.toml`: `target = "root@127.0.0.1"`, `port = 2222`, `identity = "/tmp/zir-testkey"`,
`ssh_options = ["UserKnownHostsFile=/dev/null", "StrictHostKeyChecking=no"]`. Навантаження:
`for i in $(seq 1000); do curl -s http://127.0.0.1:8088/ >/dev/null; done`. Фікстури в
`tests/fixtures/` записані саме з цього сервера.

## Відомі обмеження

- **Немає версії для Mac з Intel.** Apple припинила випуск таких комп'ютерів, а macOS 26 — остання версія для них, тому збирається лише Apple Silicon (`arm64`). Зібрати для Intel вручну можна на Mac з Intel командою `make build`.
- **Немає крос-компіляції.** Кожна система збирається на своїй машині, саме тому існує `make build-all`.
- **Немає підпису Apple або Microsoft.** Звідси попередження Gatekeeper і SmartScreen. Щоб їх прибрати, потрібен Apple Developer ID (99 $/рік) з нотаризацією і сертифікат для Windows.
- **Linux потребує glibc ≥ 2.35** (Ubuntu 22.04+, Debian 12+, RHEL 9+). Для старших систем треба збирати на старішому образі.
- **На Windows немає ControlMaster.** SSH-з'єднання не перевикористовуються, тому опитування трохи повільніше, ніж на macOS і Linux.
- **Вбудований термінал на Windows** працює через ConPTY (pywinpty), потрібна Windows 10 1809 або новіша. У звичайній консолі Windows (без Windows Terminal) рамки й значки малюються простішими символами, бо її шрифти не мають потрібних.
- **Вікно на Linux** потребує звичайних бібліотек робочого столу (X11 або Wayland, EGL/OpenGL, NSS, fontconfig); на серверах без них використовуйте текстовий інтерфейс.
- `make clean` видаляє `build/`, `dist/` і `.venv-build/`.
