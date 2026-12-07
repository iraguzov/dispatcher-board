# config/ — конфиги и секреты доски

В git лежат только шаблоны `*.example*`. Настоящие файлы — рядом с ними (они в `.gitignore`)
или в `~/.config/sess/` (старое место, работает как раньше). Порядок поиска каждого файла:
переменная окружения → `config/…` → `~/.config/sess/…`; если файла нет нигде, доска создаёт его
в `~/.config/sess/`. Логика — в `bin/boardconfig.py` (`python3 bin/boardconfig.py` покажет, что откуда берётся).

| Файл | Шаблон | Что это |
|---|---|---|
| `../.env` (корень репо) | `../.env.example` | порты, папки, внешние домены туннеля, логин; ещё `~/.config/sess/.env` |
| `board-auth` | `board-auth.example` | логин, salt, hash пароля, secret cookie внешнего входа. 0600. Создаётся при первом запуске, `$BOARD_AUTH_FILE` |
| `subscriptions.json` | `subscriptions.example.json` | подписки: аккаунты Claude, Codex, Cursor, Ollama, свои команды. Без секретов. `$DISPATCHER_SUBSCRIPTIONS` |
| `secrets/<id>.env` | `secrets/work.env.example` | секреты подписки `<id>` (API-ключи), KEY=VALUE; подмешиваются в её env при запуске сессии |
| `projects/<проект>.json` | `projects/myapp.example.json` | настройки колонки проекта: `color`, `folder` (если папка в ~/Code называется иначе), `sub`, `terms` |
| `hosts` | `hosts.example` | другие Mac с агентами: алиас ssh на строку |
| `~/.config/sess/CLAUDE.personal.md` | `CLAUDE.personal.example.md` | личный контекст голосового диспетчера, подключается из `CLAUDE.md`. **Только здесь** |
| — | `agents-CLAUDE.example.md` | правило «Итог:» для глобального `CLAUDE.md` агентов (доска его не читает) |

## Где хранить — выбери одно

**По умолчанию в `config/` ничего не создаётся:** если файла ещё нет, доска и `subs.py` создают `board-auth`
(первый запуск или `set-password`) и `subscriptions.json` (первое использование) в `~/.config/sess/`. Ищи их там.

- **Для себя** (свой Mac, репо может переклонироваться) — всё в `~/.config/sess/`. Рекомендуется: переживает
  повторное клонирование и общий для всех копий/worktree.
- **Скачал репо** и хочешь всё рядом с кодом — в `config/`, рядом с шаблонами (в `.gitignore`). Пропадёт вместе с
  папкой репо.

Один и тот же файл в двух местах не держи: `config/` молча главнее `~/.config/sess/`. Исключения: `CLAUDE.personal.md` —
только `~/.config/sess/CLAUDE.personal.md` (его подключает `CLAUDE.md`, файл в `config/` никто не читает); состояние —
только в каталоге состояния.

```sh
D=~/.config/sess        # «для себя»;  или D=config — «скачал репо»
mkdir -p "$D/projects" "$D/secrets" && chmod 700 "$D" "$D/secrets"
cp .env.example .env
cp config/hosts.example "$D/hosts"
cp config/projects/myapp.example.json "$D/projects/<проект>.json"
cp config/secrets/work.env.example "$D/secrets/<id>.env" && chmod 600 "$D/secrets/"*.env
cp config/CLAUDE.personal.example.md ~/.config/sess/CLAUDE.personal.md   # всегда сюда
```

`board-auth` не копируют — его создаёт `scripts/setup.sh` / `python3 ui/server.py set-password`.
`subscriptions.json` создаётся сам; `subscriptions.example.json` — демо-записи, целиком не копировать.
Перенести созданный файл в `config/`: `mv ~/.config/sess/subscriptions.json config/`.
`agents-CLAUDE.example.md` — не конфиг доски, а правило «Итог:» для глобального `CLAUDE.md` агентов
(`scripts/setup.sh` предлагает дописать).


Состояние доски (снимок сессий, порядок плиток, цвета, громкость, голос, токен файлового API
`board-token`) — не конфиг: оно всегда в `~/.config/sess/` (или `$DISPATCHER_STATE_DIR`).

Пароля по умолчанию нет. При первом запуске доска спрашивает его в терминале; из launchd —
генерирует случайный и кладёт в `~/.config/sess/board-initial-password` (0600). Сменить:
`python3 ui/server.py set-password [--login <логин>] [--logout-all]` (минимум 10 символов; `--logout-all`
или «да» на вопрос — новый secret, все вошедшие устройства разлогиниваются).

Корни файлового редактора доски — `DISPATCHER_FS_ROOTS` в `.env` (через запятую), по умолчанию только
папка проектов `DISPATCHER_CODE_DIR` (`~/Code`).
