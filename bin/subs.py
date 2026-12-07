#!/usr/bin/env python3
"""Подписки (аккаунты и инструменты) сессий — модель «провайдер/подписка».

Файл подписок — список записей (где лежит: bin/boardconfig.py — config/subscriptions.json в репо,
иначе ~/.config/sess/subscriptions.json; шаблон config/subscriptions.example.json):
  id      короткий ключ (personal, work, …)
  name    человеческое имя для доски и sess ls
  tool    инструмент: claude | codex | cursor-agent | ollama | custom
  command команда запуска агента/модели в tmux-пане
  env     переменные окружения (CLAUDE_CONFIG_DIR, CODEX_HOME, ANTHROPIC_BASE_URL, …), ~ раскрывается
  color   цвет значка на плитке (имя из палитры доски)
  icon    буква/символ значка
  host    пусто — подписка этого Mac; алиас ssh второго Mac — её сессии поднимаются там по ssh
          (напр. Cursor, который установлен только на втором Mac). env с ~ для host-подписок не используем.
  folders необязательно: шаблоны папок (glob, ~ раскрывается), для которых эта подписка — по умолчанию,
          напр. ["~/Code/work*"]

Секреты (API-ключи, токены) в subscriptions.json не пишем: они лежат отдельным файлом
config/secrets/<id>.env (KEY=VALUE) и подмешиваются в env подписки при запуске сессии.

Читают этот модуль: bin/sess (через CLI resolve), bin/sess-restore и доска (import subs).
Новый инструмент добавляется записью в файл; состояние у не-claude берётся по экрану
(режим @cmd), у claude — по транскрипту. Файла нет — создаётся из найденных на диске
Claude-подписок (Личная ~/.claude; второй аккаунт — ~/.claude-work).

CLI:  subs.py resolve <id|-> <dir>   — строки id/cmd/claude/env<TAB>… для sess new
      subs.py default <dir>          — id подписки по умолчанию для папки
      subs.py list                   — JSON списка подписок (без секретов)
"""
import fnmatch, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boardconfig  # noqa: E402  пути конфигов и секретов

SUBS_FILE = boardconfig.config_path('subscriptions.json', 'DISPATCHER_SUBSCRIPTIONS')
HOME = os.path.expanduser('~')
CODE = boardconfig.CODE_DIR

# Встроенные Claude-подписки: берём ту, чья папка настроек есть на диске.
DEFAULTS = [
    {'id': 'personal', 'name': 'Личная', 'tool': 'claude',
     'command': 'claude --dangerously-skip-permissions', 'env': {},
     'color': 'slate', 'icon': 'Л'},
    {'id': 'work', 'name': 'Рабочая', 'tool': 'claude',
     'command': 'claude --dangerously-skip-permissions',
     'env': {'CLAUDE_CONFIG_DIR': '~/.claude-work'}, 'color': 'cyan', 'icon': 'W'},
]


def _valid(s):
    return (isinstance(s, dict) and isinstance(s.get('id'), str) and s['id']
            and isinstance(s.get('env', {}), dict))


def _config_present(s):
    cd = (s.get('env') or {}).get('CLAUDE_CONFIG_DIR')
    return os.path.isdir(os.path.expanduser(cd)) if cd else os.path.isdir(os.path.join(HOME, '.claude'))


def save(subs):
    os.makedirs(os.path.dirname(SUBS_FILE), exist_ok=True)
    tmp = SUBS_FILE + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(subs, f, ensure_ascii=False, indent=1)
    os.replace(tmp, SUBS_FILE)


def load():
    """Список подписок. Файла/битого файла нет — создаём из DEFAULTS (только найденные на диске)."""
    try:
        with open(SUBS_FILE) as f:
            raw = json.load(f)
        subs = [s for s in raw if _valid(s)] if isinstance(raw, list) else []
        if subs:
            return subs
    except (OSError, ValueError):
        pass
    subs = [s for s in DEFAULTS if _config_present(s)] or [DEFAULTS[0]]
    try:
        save(subs)
    except OSError:
        pass
    return subs


def by_id(sid, subs=None):
    for s in (subs if subs is not None else load()):
        if s.get('id') == sid:
            return s
    return None


def _folder_match(s, folder):
    """Подходит ли папка подписке: по её folders (glob) или, если folders не задан, по старому правилу —
    папка ~/Code/<id>… (<id>, <id>-…, <id>_…) у Claude-подписки со своей папкой ~/.claude-<id>
    (так раньше работал второй аккаунт: его проекты лежали в ~/Code/<id>*)."""
    if 'folders' in s:
        pats = s.get('folders') or []
        return any(fnmatch.fnmatch(folder, os.path.expanduser(p)) for p in pats if isinstance(p, str))
    sid = s.get('id') or ''
    if not sid or not is_claude(s) or (s.get('env') or {}).get('CLAUDE_CONFIG_DIR') != f'~/.claude-{sid}':
        return False
    base = os.path.join(CODE, sid)
    return folder == base or folder.startswith((base + '-', base + '_', base + os.sep))


def default_id(folder, subs=None):
    """Подписка по умолчанию по папке: первая подписка этого Mac, чьи folders (или старое правило) подходят;
    иначе первая в списке (личная)."""
    subs = subs if subs is not None else load()
    folder = os.path.abspath(os.path.expanduser(folder)) if folder else ''
    if folder:
        for s in subs[1:]:
            if not s.get('host') and _folder_match(s, folder):
                return s['id']
    return subs[0]['id'] if subs else 'personal'


def env_of(s):
    """Переменные окружения подписки с раскрытым ~ плюс её секреты из config/secrets/<id>.env."""
    env = {k: (os.path.expanduser(v) if isinstance(v, str) else v) for k, v in (s.get('env') or {}).items()}
    env.update(boardconfig.secret_env(s.get('id') or ''))
    return env


def config_dir_of(s):
    """Папка настроек Claude этой подписки (для транскриптов): CLAUDE_CONFIG_DIR или ~/.claude.
    Для не-claude инструментов — пусто (у них своя история, между инструментами не переносим)."""
    if (s.get('tool') or 'claude') != 'claude':
        return ''
    cd = (s.get('env') or {}).get('CLAUDE_CONFIG_DIR')
    return os.path.expanduser(cd) if cd else os.path.join(HOME, '.claude')


def id_for_config_dir(cfg, subs=None):
    """Папка настроек → id подписки (для старых сессий без @sub)."""
    subs = subs if subs is not None else load()
    cfg = os.path.expanduser(cfg or '') or os.path.join(HOME, '.claude')
    for s in subs:
        if config_dir_of(s) == cfg:
            return s.get('id', '')
    return subs[0].get('id', '') if subs else ''


def is_claude(s):
    return (s.get('tool') or 'claude') == 'claude'


# Транслит основных кириллических букв — для id папки конфига ~/.claude-<id>
_TRANSLIT = {'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'e', 'ж': 'zh',
             'з': 'z', 'и': 'i', 'й': 'i', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o',
             'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'h', 'ц': 'c',
             'ч': 'ch', 'ш': 'sh', 'щ': 'sch', 'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya'}


def _slug(name):
    import re
    s = ''.join(_TRANSLIT.get(ch, ch) for ch in (name or '').lower())
    return re.sub(r'[^a-z0-9]+', '-', s).strip('-') or 'sub'


def reserve(base, dir_templates):
    """Свободный id для новой подписки: нет среди подписок И ни одна его папка не существует на диске
    (чтобы не перезаписать чужой конфиг). dir_templates — шаблоны с «{id}», напр. ['~/.claude-{id}']."""
    subs = load()
    existing = {s.get('id') for s in subs}
    base = _slug(base)
    sid, i = base, 2
    while sid in existing or any(os.path.isdir(os.path.expanduser(t.format(id=sid))) for t in dir_templates):
        sid, i = f'{base}-{i}', i + 1
    return sid


def append(entry):
    """Добавить готовую запись подписки в конец списка. Чужие записи не трогаем."""
    subs = load()
    subs.append(entry)
    save(subs)
    return entry


def update(sid, **fields):
    """Поменять поля одной подписки (name/icon/color и т.п.), id неизменен. Остальные не трогаем."""
    subs = load()
    for s in subs:
        if s.get('id') == sid:
            for k, v in fields.items():
                if v is not None:
                    s[k] = v
            save(subs)
            return s
    return None


def remove(sid):
    """Убрать подписку из списка. Папку конфига вызывающий решает сам (удаляет только пустую)."""
    subs = load()
    rest = [s for s in subs if s.get('id') != sid]
    if len(rest) == len(subs):
        return False
    save(rest)
    return True


def _resolve(sid, folder):
    subs = load()
    if not sid or sid == '-':
        sid = default_id(folder, subs)
    s = by_id(sid, subs)
    if not s:
        names = ', '.join(x['id'] for x in subs)
        sys.stderr.write(f'нет подписки «{sid}». Есть: {names}\n')
        return None
    return s


def main(argv):
    if not argv:
        sys.stderr.write('использование: subs.py resolve <id|-> <dir> | default <dir> | list\n')
        return 1
    if argv[0] == 'default':  # subs.py default <dir> — id подписки по умолчанию для папки
        sys.stdout.write(default_id(argv[1] if len(argv) > 1 else '') + '\n')
        return 0
    if argv[0] == 'list':
        json.dump(load(), sys.stdout, ensure_ascii=False)
        return 0
    if argv[0] == 'resolve':
        sid = argv[1] if len(argv) > 1 else '-'
        folder = argv[2] if len(argv) > 2 else ''
        s = _resolve(sid, folder)
        if not s:
            return 2
        out = [f"id\t{s['id']}",
               f"cmd\t{s.get('command') or 'claude --dangerously-skip-permissions'}",
               f"claude\t{'1' if is_claude(s) else '0'}",
               f"host\t{s.get('host') or ''}"]  # пусто — этот Mac; иначе алиас второго Mac (sess проверит совпадение)
        for k, v in env_of(s).items():
            out.append(f'env\t{k}={v}')
        sys.stdout.write('\n'.join(out) + '\n')
        return 0
    sys.stderr.write(f'неизвестная команда: {argv[0]}\n')
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
