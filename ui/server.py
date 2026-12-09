#!/usr/bin/env python3
"""Локальный UI диспетчера: плитки сессий, экран, отправка текста. Слушает только 127.0.0.1."""
import atexit, base64, glob, gzip, hashlib, hmac, json, os, re, secrets, select, shlex, shutil, signal, socket, subprocess, sys, tempfile, threading, time, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import files
import lanproxy  # доступ с телефона в той же Wi-Fi: проброс LAN → доска
import qr  # QR-код адреса для телефона, офлайн

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'bin'))
import subs  # модель подписок/аккаунтов сессий (bin/subs.py): id, инструмент, команда, env, цвет, значок
import boardconfig  # пути конфигов/секретов (config/ репозитория, иначе ~/.config/sess) и .env
REPO = boardconfig.REPO
# sess обычно ставят симлинком в ~/bin; нет его — берём из репозитория
SESS = os.path.expanduser(os.environ.get('DISPATCHER_SESS') or '~/bin/sess')
if not os.path.exists(SESS):
    SESS = os.path.join(REPO, 'bin', 'sess')
SELF = os.environ.get('DISPATCHER_NAME') or 'dispatcher'  # имя, под которым доска поднимает голосового диспетчера
# Диспетчер — сессия dispatcher или dispatcher-N (переименованная, вторая копия). На доске его плиток нет:
# отправлять ему с доски нельзя, только поднять или открыть терминал кнопкой в шапке.
DISPATCHER_RE = re.compile('^' + re.escape(SELF) + r'(-\d+)?$')
DISPATCHER_DIR = os.path.expanduser(os.environ.get('DISPATCHER_DIR') or REPO)  # папка, где живёт голосовой диспетчер
PORT = int(os.environ.get('DISPATCHER_PORT', 8765))
# Проект → настройки (config/projects/<проект>.json): цвет, папка, подписка, слова для распознавания.
# Читаются при старте доски; после правки — перезапуск.
PROJECT_CONF = boardconfig.projects()
# группа = имя папки проекта, здесь только исключения: папка → проект (из поля folder)
PROJECT_NAMES = {c['folder']: p for p, c in PROJECT_CONF.items() if isinstance(c.get('folder'), str) and c['folder'] != p}
NO_PROJECT = 'Без проекта'
SOUND_DIR = boardconfig.STATE_DIR  # состояние доски (~/.config/sess): громкость/звук читает и sess say
MUTED_FILE = os.path.join(SOUND_DIR, 'muted')
VOLUME_FILE = os.path.join(SOUND_DIR, 'volume')
SNAPSHOT_FILE = os.path.join(SOUND_DIR, 'sessions.json')
DISPATCHER_FILE = os.path.join(SOUND_DIR, 'dispatcher.json')  # разговор живого диспетчера: его продолжит кнопка
ORDER_FILE = os.path.join(SOUND_DIR, 'order.json')  # порядок плиток в колонках: колонка → имена сессий
COLORS_FILE = os.path.join(SOUND_DIR, 'colors.json')  # цвета колонок проектов на доске
PROJECTS_FILE = os.path.join(SOUND_DIR, 'projects.json')  # проекты, закреплённые кнопкой «+ проект»: колонка видна и без сессий
DEFAULT_COLORS = {p: c['color'] for p, c in PROJECT_CONF.items() if isinstance(c.get('color'), str)}  # из config/projects
COLOR_NAMES = {'', 'red', 'coral', 'orange', 'yellow', 'lime', 'green', 'teal', 'cyan', 'blue', 'indigo', 'violet', 'magenta', 'pink', 'brown', 'slate', 'gray'}
RESTORE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin', 'sess-restore')
CODE = os.path.expanduser(os.environ.get('DISPATCHER_CODE_DIR') or '~/Code')
FS_TOKEN_FILE = os.path.join(SOUND_DIR, 'board-token')  # токен файлового API: отдаётся только в странице доски
FS_MAX_BODY = 16 * 1024 * 1024  # JSON с текстом до 2 МБ: кавычки и кириллица в нём могут разрастись
HOSTS_FILE = boardconfig.config_path('hosts')  # другие Mac с агентами: алиас ssh на строку, сессии там — «хост:имя»
# по ssh PATH без Homebrew, а без UTF-8 tmux отдаёт кириллицу подчёркиваниями
REMOTE_ENV = 'env LANG=en_US.UTF-8 PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin'
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=3', '-o', 'ControlMaster=auto',
       '-o', 'ControlPath=~/.ssh/cm-%r@%h:%p', '-o', 'ControlPersist=10m']
PROTECTED = re.compile('^' + re.escape(SELF))  # диспетчер и его сессии с доски не закрываем и не плодим
KEYS = {'Enter', 'Escape', 'Up', 'Down', 'C-c', 'Tab'}
TTYD = '/opt/homebrew/bin/ttyd'
TTYD_PORT = int(os.environ.get('DISPATCHER_TTYD_PORT', 8767))  # встроенный терминал доски: ?arg=<сессия> подключает к ней
ATTACH = os.path.join(os.path.dirname(HERE), 'bin', 'attach')
WHISPER_SERVER = '/opt/homebrew/bin/whisper-server'
WHISPER_PORT = int(os.environ.get('DISPATCHER_WHISPER_PORT', 8766))  # модель держится загруженной, распознавание за пару секунд
WHISPER_MODEL = os.path.expanduser('~/.local/whisper-models/ggml-large-v3-turbo.bin')
# Подсказка распознавателю: стиль с пунктуацией и слова, которые он сам не знает. Своя — $DISPATCHER_WHISPER_HINT;
# проекты и их слова (terms) — из config/projects.
_terms = [t for c in PROJECT_CONF.values() for t in (c.get('terms') or []) if isinstance(t, str)]
WHISPER_HINT = os.environ.get('DISPATCHER_WHISPER_HINT') or (
    'Пользователь диктует диспетчеру задачи для агентов. '
    + (f"Проекты: {', '.join(sorted(PROJECT_CONF))}. " if PROJECT_CONF else '')
    + 'Термины: Claude Code, VS Code, tmux, Jira, тест-кейсы, автотесты, коммит, пуш, мёрж'
    + (', ' + ', '.join(_terms) if _terms else '') + '.')


def run(args, timeout=10):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def target(name):
    return f'{name}:'


def split(name):
    """«mac2:proj-2» → ('mac2', 'proj-2'); сессия этого Mac — ('', имя)."""
    host, sep, rest = name.partition(':')
    return (host, rest) if sep else ('', name)


def hosts():
    try:
        with open(HOSTS_FILE) as f:  # алиас на строку, # — комментарий (как в sess)
            return [h for h in (l.strip() for l in f) if re.fullmatch(r'[A-Za-z0-9_.-]+', h)]
    except OSError:
        return []


down = {}  # хост → когда не ответил: 30 с его не дёргаем, чтобы доска не ждала таймаут ssh на каждом опросе


def remote(host, script, timeout=10):
    """Команда на другом Mac по ssh (канал держится открытым, вызов — доли секунды). None — Mac недоступен."""
    if time.time() - down.get(host, 0) < 30:
        return None
    try:
        r = run(SSH + [host, script], timeout)
    except subprocess.TimeoutExpired:
        r = None
    if r is None or r.returncode == 255:  # 255 — ssh не подключился
        down[host] = time.time()
        return None
    down.pop(host, None)
    return r


def tmux(name_host, *args, timeout=10):
    """tmux на этом Mac (хост пустой) или на другом по ssh. Mac недоступен — пустой ответ с ошибкой."""
    if not name_host:
        return run(['tmux', *args], timeout)
    # кавычки у каждого аргумента: shlex.quote не кавычит «=имя», а zsh там раскрыл бы его как путь к команде
    quoted = ' '.join("'" + a.replace("'", "'\\''") + "'" for a in args)
    r = remote(name_host, f'{REMOTE_ENV} tmux {quoted}', timeout)
    return r or subprocess.CompletedProcess(args, 255, '', f'нет связи с {name_host}')


def session_names():
    r = run(['tmux', 'list-sessions', '-F', '#S'])
    return [n for n in r.stdout.split() if n and not DISPATCHER_RE.match(n)]


def all_names():
    """Сессии этого Mac и других: те — с префиксом хоста."""
    names = session_names()
    for h in hosts():
        names += [f'{h}:{n}' for n in tmux(h, 'list-sessions', '-F', '#S').stdout.split()]
    return names


def screen_lines(name, n=200, blank=False):
    host, n_ = split(name)
    r = tmux(host, 'capture-pane', '-t', target(n_), '-p', '-S', f'-{n}')
    return [l.rstrip() for l in r.stdout.splitlines() if blank or l.strip()]


# Последняя строка — вопрос «да/нет» обычной программы (не Claude): [y/N], (y/n), (Y)es/(N)o
YESNO = re.compile(r'(\[[yY]/[nN]\]|\([yY]/[nN]\)|\(Y\)es/\(N\)o)\W*$')
BUSY_HOLD = 3.0  # экран менялся меньше стольких секунд назад — программа работает
screens = {}     # сессия → (экран, когда он последний раз изменился): для плиток с --cmd


def state(lines, name='', cmd='', dead=False):
    """idle | busy | asks | done. Claude — по его строкам. Другая программа (sess new --cmd): закончилась —
    done; последняя строка — вопрос «да/нет» — asks; экран меняется между опросами — busy, стоит — idle."""
    if dead:
        return 'done'
    if cmd:
        text, now = '\n'.join(lines[-40:]), time.time()
        old = screens.get(name)
        changed = 0 if not old else now if old[0] != text else old[1]  # первый снимок — не изменение
        screens[name] = (text, changed)
        if lines and YESNO.search(lines[-1]):
            return 'asks'
        return 'busy' if now - changed < BUSY_HOLD else 'idle'
    text = '\n'.join(lines[-40:])
    if re.search(r'esc to interrupt|Esc to interrupt', text):
        return 'busy'
    if re.search(r'Enter to confirm|❯ [0-9]+\.|Yes, |No, |Esc to cancel|\(y/n\)', text):
        return 'asks'
    return 'idle'


BLOCK_START = ('⏺', '✻', '❯', '─', '※')
TOOL_RE = re.compile(r'^⏺ (\w+)\(|^⏺ (Called|Calling|Read|Searched|Update|Wrote|Ran)\b')


def last_prompt(lines):
    last_reply = max((i for i, l in enumerate(lines) if l.startswith('⏺')), default=len(lines))
    for l in reversed(lines[:last_reply]):
        if l.startswith('❯ ') and len(l) > 2:
            return l[2:].strip()
    return ''


def last_reply(lines):
    """lines — экран вместе с пустыми строками: по ним видно, где кончается абзац."""
    idx = None
    for i, l in enumerate(lines):
        if l.startswith('⏺ ') and not TOOL_RE.match(l):
            idx = i
    if idx is None:  # начало ответа ушло из прокрутки: берём последний итог на экране, в том числе «※ recap: Итог: …»
        idx = max((i for i, l in enumerate(lines) if 'Итог:' in l), default=None)
        if idx is None:
            return ''
    for i, l in enumerate(lines[idx:], idx):
        m = re.search(r'Итог:\s*(.+)$', l)
        if m:
            # длинный итог терминал переносит на следующие строки с отступом
            parts = [m.group(1).strip()]
            for c in lines[i + 1:]:
                if not c.strip() or c.startswith(BLOCK_START) or not c.startswith('  '):
                    break
                parts.append(c.strip())
            return ' '.join(parts)[:200]
    parts = [lines[idx][2:].strip()]
    for l in lines[idx + 1:]:
        if not l.strip():
            continue
        if l.startswith(BLOCK_START) or not l.startswith('  '):
            break
        parts.append(l.strip())
    return ' '.join(p for p in parts if p)[:400]


# Последний запрос и ответ надёжнее брать из транскрипта Claude: экран теряет их при прокрутке и перерисовке
DEFAULT_CLAUDE_DIR = os.path.expanduser('~/.claude')


def claude_dirs():
    """Папки настроек Claude, где искать живые сессии: ~/.claude и CLAUDE_CONFIG_DIR всех Claude-подписок этого Mac."""
    out = [DEFAULT_CLAUDE_DIR]
    for s in subs.load():
        d = '' if s.get('host') else subs.config_dir_of(s)
        if d and d not in out:
            out.append(d)
    return out



transcripts = {}  # путь → [прочитано байт, запрос, ответ, роль, первый запрос]: дочитываем только новое
# Слеш-команды, которые задают роль сессии (остальные, вроде /deploy или /push, — нет)
ROLES = {'pm': 'PM', 'dev': 'Dev', 'qa': 'QA', 'qa auto': 'QA Auto', 'qa-auto': 'QA Auto', 'qa-automation': 'QA Auto',
         'qa-manual': 'QA', 'content': 'Content'}


def claude_sessions():
    """Панель tmux (%N) → (папка настроек, id сессии Claude, папка запуска) по живым процессам claude.
    Ключ — панель, а не имя: имя в файле остаётся старым, если сессию переименовали."""
    found = {}
    for cfg in claude_dirs():
        for f in glob.glob(os.path.join(cfg, 'sessions', '*.json')):
            try:
                with open(f) as fh:
                    d = json.load(fh)
                os.kill(int(d['pid']), 0)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            pane = str(d.get('tmux') or '').rpartition('.')[2]
            if pane.startswith('%') and d.get('sessionId') and (pane not in found or d.get('startedAt', 0) > found[pane][3]):
                found[pane] = (cfg, d['sessionId'], d.get('cwd', ''), d.get('startedAt', 0))
    return found


def transcript_path(cfg, sid, folder):
    return os.path.join(cfg, 'projects', re.sub(r'[^A-Za-z0-9-]', '-', folder), sid + '.jsonl')


def prompt_text(content):
    """Текст запроса человека или '' для служебных сообщений (результаты инструментов, вывод команд)."""
    if isinstance(content, list):
        texts = [c.get('text', '') for c in content if isinstance(c, dict) and c.get('type') == 'text']
        if len(texts) != len(content):
            return ''
        content = ' '.join(texts)
    if not isinstance(content, str) or content.startswith(('<local-command', '<system-reminder', 'Caveat:')):
        return ''
    m = re.search(r'<command-name>(.*?)</command-name>', content, re.S)
    if m:
        args = re.search(r'<command-args>(.*?)</command-args>', content, re.S)
        content = m.group(1) + (' ' + args.group(1) if args and args.group(1).strip() else '')
    return ' '.join(content.split())


def reply_text(text):
    """Из последнего ответа: абзац с «Итог:» (до 200 символов), иначе начало ответа."""
    lines = text.splitlines()
    for i, l in enumerate(lines):
        m = re.search(r'Итог:\**\s*(.+)$', l)
        if m:
            parts = [m.group(1)]
            for c in lines[i + 1:]:
                if not c.strip():
                    break
                parts.append(c.strip())
            return ' '.join(' '.join(parts).replace('**', '').split())[:200]
    return ' '.join(text.replace('**', '').split())[:400]


def from_transcript(path):
    """(последний запрос, последний ответ, роль, первый запрос) из транскрипта или None, если файла нет."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    state = transcripts.get(path)
    if not state or size < state[0]:  # первый раз или файл переписан: читаем целиком
        state = transcripts[path] = [0, '', '', '', '']
    if size > state[0]:
        with open(path, 'rb') as f:
            f.seek(state[0])
            chunk = f.read(size - state[0])
        end = chunk.rfind(b'\n') + 1  # недописанную последнюю строку оставим на следующий раз
        state[0] += end
        for line in chunk[:end].decode('utf-8', 'replace').splitlines():
            if '"type":"user"' not in line and '"type":"assistant"' not in line:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get('isSidechain') or ev.get('isMeta') or ev.get('isCompactSummary'):
                continue
            msg = ev.get('message') or {}
            if ev.get('type') == 'assistant':
                texts = [c.get('text', '') for c in msg.get('content') or [] if isinstance(c, dict) and c.get('type') == 'text']
                if any(t.strip() for t in texts):
                    state[2] = reply_text('\n'.join(texts))
            else:
                state[1] = prompt_text(msg.get('content')) or state[1]
                m = not state[3] and re.match(r'/([\w-]+)', state[1])
                if m and m.group(1).lower() in ROLES:
                    state[3] = ROLES[m.group(1).lower()]
                if not state[4] and state[1] and not state[1].startswith('<'):
                    # первый запрос по делу — тема для метки: у слеш-команды только её аргументы
                    state[4] = re.sub(r'^/[\w-]+\s*', '', state[1]) if state[1].startswith('/') else state[1]
    return state[1], state[2], state[3], state[4]


def project_dir(project, dirs=None):
    """Папка проекта для новой сессии: ~/Code/<папка группы> (с учётом PROJECT_NAMES), иначе None.
    dirs — папки ~/Code другого Mac: тогда путь вида ~/Code/<папка>, его раскроет sess new там."""
    if project == NO_PROJECT or PROTECTED.match(project) or not re.fullmatch(r'[\w.-]+', project):
        return None
    folder = {v: k for k, v in PROJECT_NAMES.items()}.get(project, project)
    if dirs is not None:
        return f'~/Code/{folder}' if folder.lower() in dirs else None
    folder = os.path.join(CODE, folder)
    return folder if os.path.isdir(folder) else None


def group_of(project, host):
    return f'{project} · {host}' if host else project


def code_dirs(host):
    """Папки ~/Code другого Mac (в нижнем регистре: диск там без учёта регистра)."""
    r = remote(host, 'ls -1 ~/Code')
    return {d.lower() for d in r.stdout.splitlines()} if r else set()


def free_name(base, host=''):
    """Первое свободное имя: myapp, myapp-2, myapp-3… — как у work."""
    taken = set(tmux(host, 'list-sessions', '-F', '#S').stdout.split())
    name, i = base, 2
    while name in taken:
        name, i = f'{base}-{i}', i + 1
    return name


def project_of(name, folder):
    if folder.rstrip('/') == os.path.expanduser('~') or re.fullmatch(r'/Users/[^/]+/?', folder):
        return NO_PROJECT
    base = os.path.basename(folder.rstrip('/'))
    if split(name)[0]:  # сессия другого Mac: там дефис в имени папки — обычный репозиторий, не worktree
        return PROJECT_NAMES.get(base, base) or NO_PROJECT
    head = base.split('-')[0]  # локально дефис — git-worktree (myapp-dev-T-NNN) ТОЛЬКО если ~/Code/<head> есть
    if '-' in base and os.path.isdir(os.path.join(CODE, head)):  # тот же критерий, что в code_candidates
        return PROJECT_NAMES.get(head, head)  # worktree: группа — до дефиса (myapp-dev-… → myapp)
    return PROJECT_NAMES.get(base, base) or name  # самостоятельный репозиторий (my-app) или имя без дефиса


def display_title(name, host, title):
    """Название, которое видно в терминале (заголовок вкладки Claude Code), иначе имя сессии."""
    t = re.sub(r'^[^\w«"(]+', '', title).strip()  # значки состояния в начале: ✳, спиннер, ⏳ ✅ из хуков проекта
    if not t or t == host or t in ('zsh', 'bash', 'Claude Code'):
        return name
    return t


def role_of(claude, found):
    """Роль сессии: её пишут скиллы ролей проекта, иначе первая ролевая слеш-команда из транскрипта."""
    if claude:
        try:
            with open(os.path.join(claude[0], 'role-state', claude[1])) as f:
                role = f.read().strip()
            if role.lower() in ROLES:  # в других проектах тут бывает не роль, а номер задачи
                return ROLES[role.lower()]
        except OSError:
            pass
    return found[2] if found else ''


def short_topic(text, limit=40):
    """Первый запрос как тема: номер задачи — «задача 430», длинный текст — по границе слова."""
    if text.isdigit():
        return f'задача {text}'
    return text if len(text) <= limit else text[:limit].rsplit(' ', 1)[0].rstrip(',.:;') + '…'


def auto_label(role, title, name, first=''):
    """«Роль · тема», где тема — заголовок Claude, если он есть и не повторяет роль. В проектах,
    где Claude заголовок не ставит (где задан CLAUDE_CODE_DISABLE_TERMINAL_TITLE), — первый запрос."""
    topic = '' if title == name or title.lower() == role.lower() else title
    if not topic and first:
        topic = short_topic(first)
    return ' · '.join(p for p in (role, topic) if p)


tab_labels = {}  # сессия → автометка, уже записанная в tmux


def sync_tab_label(name, auto):
    """Автометку кладём в tmux (@autolabel): её показывает заголовок окна, а с ним вкладка VS Code."""
    if tab_labels.get(name) != auto:
        host, n = split(name)
        tmux(host, 'set-option', '-t', target(n), '@autolabel', auto)
        tab_labels[name] = auto


def sound():
    try:
        with open(VOLUME_FILE) as f:
            volume = max(0, min(100, int(f.read().strip())))
    except (OSError, ValueError):
        volume = 100
    return {'muted': os.path.exists(MUTED_FILE), 'volume': volume}


# ─── Голос диспетчера в браузере («Слушать голос здесь») ───
# sess say кладёт копию каждой фразы (WAV) в SAY_DIR как <мс>-<pid>.wav. Устройство с включённым голосом держит
# длинный опрос /api/say/next и проигрывает новые фразы у себя; на маке звук по-прежнему играет sess-play.
SAY_DIR = os.path.join(SOUND_DIR, 'say')
SAY_RE = re.compile(r'^(\d{10,16})-(\d{1,9})\.wav$')
SAY_KEEP = 600  # секунд: старые фразы стираем, телефону после сна они не нужны
SAY_WAIT = 25   # длинный опрос: сколько держать запрос, если новых фраз нет
CURSOR_RE = re.compile(r'^(\d{1,16})-(\d{1,9})$')  # курсор опроса: id последней фразы или 0-0


def _say_key(name):
    m = SAY_RE.match(name)
    return (int(m.group(1)), int(m.group(2))) if m else None


def say_items():
    try:
        names = os.listdir(SAY_DIR)
    except OSError:
        return []
    now_ms, out = time.time() * 1000, []
    for n in names:
        k = _say_key(n)
        if not k:
            continue
        if now_ms - k[0] > SAY_KEEP * 1000:
            try:
                os.remove(os.path.join(SAY_DIR, n))
            except OSError:
                pass
            continue
        out.append((k, n[:-4]))
    return sorted(out)


def say_next(after, wait):
    """Фразы новее after. after='now' — только узнать курсор (старые фразы новое устройство не проигрывает)."""
    m = CURSOR_RE.match(after or '')
    if not m:  # 'now' или мусор: только курсор
        items = say_items()
        return {'cursor': items[-1][1] if items else '0-0', 'items': [], 'now': int(time.time() * 1000)}
    key = (int(m.group(1)), int(m.group(2)))
    deadline = time.time() + max(0, min(SAY_WAIT, wait))
    while True:
        fresh = [(k, i) for k, i in say_items() if k > key]
        if fresh or time.time() >= deadline:
            return {'cursor': fresh[-1][1] if fresh else after, 'now': int(time.time() * 1000),
                    'items': [{'id': i, 'ms': k[0]} for k, i in fresh]}
        time.sleep(0.25)


def set_sound(data):
    os.makedirs(SOUND_DIR, exist_ok=True)
    if 'muted' in data:
        if data['muted']:
            open(MUTED_FILE, 'w').close()
        elif os.path.exists(MUTED_FILE):
            os.remove(MUTED_FILE)
    if 'volume' in data:
        with open(VOLUME_FILE, 'w') as f:
            f.write(f"{max(0, min(100, int(data['volume'])))}\n")
    return sound()


def colors():
    """Проект → цвет колонки. Сохранённое перекрывает умолчания, «» — без цвета."""
    try:
        with open(COLORS_FILE) as f:
            saved = json.load(f)
    except (OSError, ValueError):
        saved = {}
    return {**DEFAULT_COLORS, **(saved if isinstance(saved, dict) else {})}


def set_color(data):
    project, color = data.get('project', ''), data.get('color', '')
    if not re.fullmatch(r'[\w .-]{1,60}', project) or color not in COLOR_NAMES:
        raise ValueError
    c = colors()
    c[project] = color
    os.makedirs(SOUND_DIR, exist_ok=True)
    tmp = COLORS_FILE + '.tmp'
    with open(tmp, 'w') as f:
        json.dump({k: v for k, v in c.items() if DEFAULT_COLORS.get(k, '') != v}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, COLORS_FILE)
    return c


def tile_order():
    try:
        with open(ORDER_FILE) as f:
            o = json.load(f)
        return o if isinstance(o, dict) else {}
    except (OSError, ValueError):
        return {}


def set_order(data):
    group, names = data.get('group', ''), data.get('names')
    if not re.fullmatch(r'[\w .·-]{1,80}', group) or not isinstance(names, list) or len(names) > 200 \
            or not all(isinstance(n, str) and re.fullmatch(r'[\w.:-]{1,80}', n) for n in names):
        raise ValueError
    o = tile_order()
    o[group] = names
    os.makedirs(SOUND_DIR, exist_ok=True)
    tmp = ORDER_FILE + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(o, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ORDER_FILE)
    return o


PROJECT_RE = re.compile(r'[A-Za-z0-9_.]{1,40}')  # имя проекта/папки: без дефиса (дефис в имени папки — это worktree, group_of его срежет) и без пробелов


def code_candidates():
    """Проекты из ~/Code, которые можно добавить на доску: папка верхнего уровня, чьё имя-группа
    указывает ровно на неё (project_dir совпадает), либо самостоятельная папка с дефисом в имени,
    у которой head-префикс не ведёт на отдельную папку репозитория (значит, это не worktree, а свой
    проект — напр. my-app, acme-site; группа = её имя). Настоящие worktree (myapp-dev-…, myapp-pr-…
    при существующем ~/Code/myapp) сюда не попадают — их head ведёт на другую папку."""
    out = {}
    try:
        names = os.listdir(CODE)
    except OSError:
        return out
    for d in names:
        full = os.path.join(CODE, d)
        if not os.path.isdir(full) or d.startswith('.'):
            continue
        head = d.split('-')[0]
        group = PROJECT_NAMES.get(head, head)
        pd = project_dir(group)
        if pd and os.path.realpath(pd) == os.path.realpath(full):
            out[group] = full  # папка-репозиторий (myapp, shop…) или имя без дефиса
        elif '-' in d and not os.path.isdir(os.path.join(CODE, head)) \
                and re.fullmatch(r'[A-Za-z0-9_.-]{1,60}', d):
            out[d] = full  # head не ведёт на отдельную папку репозитория → не worktree, свой проект с дефисом
    return out


def pinned_entries():
    """Закреплённые проекты как записи {project, sub}: sub — подписка колонки по умолчанию.
    Старый формат (список имён) читаем как записи без подписки."""
    try:
        with open(PROJECTS_FILE) as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = []
    seen, out = set(), []
    for x in (raw if isinstance(raw, list) else []):
        if isinstance(x, str):
            p, sub, host = x, '', ''
        elif isinstance(x, dict):
            p, sub, host = x.get('project', ''), x.get('sub', ''), x.get('host', '')
        else:
            continue
        host = host if isinstance(host, str) else ''
        key = (p, host)  # на втором Mac проект тот же, что локальный, различаем по host
        # имена пишет add_project (контролируемо); на втором Mac репозиторий может быть с дефисом
        if re.fullmatch(r'[A-Za-z0-9_.-]{1,60}', p) and key not in seen:
            seen.add(key)
            out.append({'project': p, 'host': host, 'sub': sub if isinstance(sub, str) else ''})
    return out


def pinned_projects():
    return [e['project'] for e in pinned_entries()]


def save_pinned(entries):
    os.makedirs(SOUND_DIR, exist_ok=True)
    norm = []
    for e in entries:
        if isinstance(e, str):
            norm.append({'project': e, 'sub': ''})
        elif isinstance(e, dict) and e.get('project'):
            rec = {'project': e['project'], 'sub': e.get('sub', '')}
            if e.get('host'):  # закреплённый проект второго Mac — помним его хост
                rec['host'] = e['host']
            norm.append(rec)
    tmp = PROJECTS_FILE + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(norm, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PROJECTS_FILE)


def subscriptions_public():
    """Подписки для доски: id, имя, инструмент, цвет и значок (для значка на плитке и выбора при создании/смене)."""
    return [{'id': s['id'], 'name': s.get('name', s['id']), 'tool': s.get('tool', 'claude'),
             'color': s.get('color', ''), 'icon': s.get('icon', ''), 'host': s.get('host', '')} for s in subs.load()]


OLLAMA_URL = 'http://localhost:11434'  # Anthropic-совместимый /v1/messages и нативный /api


def ollama_state():
    """Установлен ли ollama, поднят ли serve и какие модели есть (для формы новой подписки)."""
    up, models = False, []
    try:
        with urllib.request.urlopen(OLLAMA_URL + '/api/tags', timeout=1.5) as r:
            models = [m.get('name') for m in json.load(r).get('models', []) if m.get('name')]
            up = True
    except Exception:
        up = False
    return {'installed': bool(shutil.which('ollama')), 'serve': up, 'models': models}


# PATH второго Mac с ~/.local/bin — там лежит cursor-agent (Homebrew-PATH его не видит)
REMOTE_CLI_ENV = 'env LANG=en_US.UTF-8 PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$HOME/.local/bin'


def remote_clis(host):
    """Какие CLI установлены на втором Mac (по ssh, с ~/.local/bin в PATH). None — Mac недоступен.
    Цикл в одинарных кавычках: $c раскрывает внутренний sh, а не логин-шелл второго Mac (иначе $c пуст)."""
    r = remote(host, REMOTE_CLI_ENV + " sh -c 'for c in claude codex cursor-agent agent ollama; do "
                     'command -v "$c" >/dev/null 2>&1 && echo "$c"; done\'')
    if not r:
        return None
    return set(r.stdout.split())


def sub_options(host=''):
    """Что доступно для новой подписки на выбранном Mac: какие CLI установлены, модели Ollama,
    подсказки по установке. host пусто — этот Mac; иначе второй Mac (CLI проверяем там по ssh).
    hosts — список вторых Mac для переключателя в форме."""
    opts = {'hosts': hosts(), 'host': host}
    if host:
        if host not in hosts():
            return {**opts, 'reachable': False, 'error': 'нет такого компьютера'}
        clis = remote_clis(host)
        if clis is None:
            return {**opts, 'reachable': False, 'error': f'нет связи с «{host}»'}
        opts['reachable'] = True
        opts['claude'] = {'installed': 'claude' in clis}
        opts['codex'] = {'installed': 'codex' in clis, 'install': 'на втором Mac поставь codex и повтори'}
        opts['cursor'] = {'installed': bool({'cursor-agent', 'agent'} & clis),
                          'install': 'на втором Mac: curl https://cursor.com/install -fsS | bash'}
        opts['ollama'] = {'installed': 'ollama' in clis, 'serve': False, 'models': []}  # Ollama второго Mac пока не заводим
        return opts
    return {
        **opts,
        'claude': {'installed': True},
        'codex': {'installed': bool(shutil.which('codex')),
                  'install': 'brew install codex  (или npm i -g @openai/codex)'},
        'cursor': {'installed': bool(shutil.which('cursor-agent') or shutil.which('agent')),
                   'install': 'curl https://cursor.com/install -fsS | bash'},
        'ollama': ollama_state(),
    }


def build_sub_entry(data):
    """Собрать запись новой подписки по данным формы: builder(id)->entry и шаблоны папок конфига
    для reserve. Любой тип: claude-аккаунт, codex, cursor, Ollama (чат или Claude Code на Ollama),
    своя команда. Бросает ValueError при плохих данных или если нужный CLI не установлен."""
    typ = (data.get('type') or 'claude').strip()
    host = (data.get('host') or '').strip()
    name = ' '.join((data.get('name') or '').split())[:40]
    icon = (data.get('icon') or '').strip()[:2]
    color = (data.get('color') or '').strip()
    if not name or not icon:
        raise ValueError('нужно название и буква значка')
    if color not in COLOR_NAMES:
        raise ValueError('нет такого цвета')
    base = {'name': name, 'color': color, 'icon': icon}

    if host:  # подписка второго Mac: сессии поднимаются там по ssh; локальных папок конфига не заводим
        if host not in hosts():
            raise ValueError('нет такого компьютера')
        clis = remote_clis(host)
        if clis is None:
            raise ValueError(f'нет связи с «{host}»')
        if typ == 'cursor':
            if not ({'cursor-agent', 'agent'} & clis):
                raise ValueError(f'cursor CLI не установлен на «{host}»')
            cmd = 'cursor-agent' if 'cursor-agent' in clis else 'agent'
            return (lambda sid: {**base, 'id': sid, 'tool': 'cursor-agent', 'command': cmd,
                                 'env': {}, 'host': host}), []
        if typ == 'custom':
            command = (data.get('command') or '').strip()
            if not command:
                raise ValueError('впиши команду запуска')
            return (lambda sid: {**base, 'id': sid, 'tool': 'custom', 'command': command,
                                 'env': {}, 'host': host}), []
        raise ValueError('для второго Mac пока только Cursor или своя команда')

    if typ == 'claude':  # ещё один аккаунт Claude: своя папка конфига, вход /login в первом терминале
        return (lambda sid: {**base, 'id': sid, 'tool': 'claude',
                             'command': 'claude --dangerously-skip-permissions',
                             'env': {'CLAUDE_CONFIG_DIR': f'~/.claude-{sid}'}}), ['~/.claude-{id}']

    if typ == 'codex':  # OpenAI Codex CLI: своя CODEX_HOME, вход в первом терминале (codex login)
        if not shutil.which('codex'):
            raise ValueError('codex CLI не установлен. Поставь (brew install codex) и повтори')
        return (lambda sid: {**base, 'id': sid, 'tool': 'codex', 'command': 'codex',
                             'env': {'CODEX_HOME': f'~/.codex-{sid}'}}), ['~/.codex-{id}']

    if typ == 'cursor':  # Cursor agent CLI
        cmd = 'cursor-agent' if shutil.which('cursor-agent') else ('agent' if shutil.which('agent') else '')
        if not cmd:
            raise ValueError('cursor CLI не установлен. Поставь: curl https://cursor.com/install -fsS | bash')
        return (lambda sid: {**base, 'id': sid, 'tool': 'cursor-agent', 'command': cmd, 'env': {}}), []

    if typ == 'ollama':
        model = (data.get('model') or '').strip()
        mode = (data.get('mode') or 'chat').strip()
        st = ollama_state()
        if not st['installed']:
            raise ValueError('ollama не установлен')
        if model not in st['models']:
            raise ValueError('нет такой модели Ollama: ' + (model or '—'))
        if mode == 'claude':  # Claude Code поверх Ollama через Anthropic-совместимый эндпоинт
            # У qwen3 включено «мышление» (длинная цепочка) — простой вопрос занимает минуты. Клиентский
            # системный промпт Claude Code перебивает запечённый в модель SYSTEM /no_think, а think:false
            # Ollama на /v1/messages не слушает. Надёжно гасим, дописывая /no_think в системный промпт
            # самим Claude Code (--append-system-prompt): модель видит /no_think в system → не думает.
            cmd = 'claude --dangerously-skip-permissions'
            if 'qwen' in model.lower():
                cmd += ' --append-system-prompt /no_think'
            return (lambda sid: {**base, 'id': sid, 'tool': 'claude', 'command': cmd,
                                 'env': {'CLAUDE_CONFIG_DIR': f'~/.claude-{sid}',
                                         'ANTHROPIC_BASE_URL': OLLAMA_URL,
                                         'ANTHROPIC_AUTH_TOKEN': 'ollama',
                                         'ANTHROPIC_MODEL': model,
                                         'ANTHROPIC_SMALL_FAST_MODEL': model}}), ['~/.claude-{id}']
        # чат: прямой ollama run (статус по экрану через @cmd, как у любой не-claude команды)
        return (lambda sid: {**base, 'id': sid, 'tool': 'ollama',
                             'command': f'ollama run {model}', 'env': {}}), []

    if typ == 'custom':  # произвольная команда + env (на будущее)
        command = (data.get('command') or '').strip()
        if not command:
            raise ValueError('впиши команду запуска')
        env = {}
        for line in (data.get('env') or '').splitlines():
            line = line.strip()
            if not line or '=' not in line:
                continue
            k, _, v = line.partition('=')
            if k.strip():
                env[k.strip()] = v.strip()
        return (lambda sid: {**base, 'id': sid, 'tool': 'custom', 'command': command, 'env': env}), []

    raise ValueError('неизвестный тип подписки')


def sub_usage(sid):
    """Кто использует подписку: закреплённые проекты (их sub) и живые сессии. Подписку сессии берём
    так же, как доска: @sub, а если пусто (старые сессии) — по папке настроек Claude/по папке проекта.
    Сырой @sub недостаточно: у старых сессий он пустой, но подписка у них всё равно есть."""
    projects = [e['project'] for e in pinned_entries() if e.get('sub') == sid]
    claudes = claude_sessions()
    slist = subs.load()
    sessions = []
    out = run(['tmux', 'list-panes', '-a', '-F',
               '#{session_name}\t#{pane_id}\t#{pane_current_path}\t#{@sub}\t#{pane_active}\t#{window_active}'])
    for line in out.stdout.splitlines():
        p = line.split('\t')
        if len(p) < 6 or p[4] != '1' or p[5] != '1':  # только текущая пана сессии (как display -t)
            continue
        name, pane, folder, sub = p[0], p[1], p[2], p[3]
        if DISPATCHER_RE.match(name):
            continue
        claude = claudes.get(pane)
        resolved = sub or (subs.id_for_config_dir(claude[0], slist) if claude else subs.default_id(folder, slist))
        if resolved == sid:
            sessions.append(name)
    for h in hosts():  # сессии второго Mac: подписку держит их @sub (host-подписки без @sub не бывает)
        r = remote(h, REMOTE_ENV + " tmux list-panes -a -F "
                   "'#{session_name}\t#{@sub}\t#{pane_active}\t#{window_active}'")
        if not r:
            continue
        for line in r.stdout.splitlines():
            p = line.split('\t')
            if len(p) < 4 or p[2] != '1' or p[3] != '1' or DISPATCHER_RE.match(p[0]):
                continue
            if p[1] == sid:
                sessions.append(f'{h}:{p[0]}')
    return {'projects': projects, 'sessions': sessions}


def add_subscription(data):
    """Создать подписку любого типа: подобрать свободный id, создать папки конфига (не трогая чужие),
    добавить запись. Возвращает кратко новую подписку и обновлённый список."""
    build, tmpl = build_sub_entry(data)  # ValueError — наверх, отдаём 400
    sid = subs.reserve(data.get('name', ''), tmpl)
    for t in tmpl:
        os.makedirs(os.path.expanduser(t.format(id=sid)), exist_ok=False)  # exist_ok=False — не перезаписываем чужую папку
    entry = build(sid)
    subs.append(entry)
    return {'ok': True, 'sub': {k: entry.get(k, '') for k in ('id', 'name', 'color', 'icon', 'tool')},
            'subs': subscriptions_public()}


def remove_subscription(sid):
    """Убрать подписку, если ею не пользуется ни один проект/сессия. Пустую папку конфига удаляем,
    непустую — оставляем (там может быть вход/транскрипты). personal не трогаем — она по умолчанию."""
    if sid == 'personal':
        return {'ok': False, 'error': 'личную подписку удалять нельзя — она по умолчанию'}
    srec = subs.by_id(sid)
    if not srec:
        return {'ok': False, 'error': 'нет такой подписки'}
    use = sub_usage(sid)
    if use['projects'] or use['sessions']:
        where = []
        if use['projects']:
            where.append('проекты: ' + ', '.join(use['projects']))
        if use['sessions']:
            where.append('сессии: ' + ', '.join(use['sessions']))
        return {'ok': False, 'error': 'подписку используют (' + '; '.join(where) + '). Сначала смени у них подписку'}
    subs.remove(sid)
    removed_dir = None
    for key in ('CLAUDE_CONFIG_DIR', 'CODEX_HOME'):
        d = (srec.get('env') or {}).get(key)
        if d:
            dp = os.path.expanduser(d)
            if os.path.isdir(dp) and not os.listdir(dp):
                try:
                    os.rmdir(dp)
                    removed_dir = d
                except OSError:
                    pass
    return {'ok': True, 'removed_dir': removed_dir, 'subs': subscriptions_public()}


def set_pinned_sub(project, sub, host=''):
    """Запомнить подписку проекта (этого или второго Mac) в projects.json — только если проект уже
    закреплён. У незакреплённых подписку держит @sub живых сессий колонки."""
    entries = pinned_entries()
    changed = False
    for e in entries:
        if e['project'] == project and e.get('host', '') == host:
            e['sub'] = sub
            changed = True
    if changed:
        save_pinned(entries)
    return changed


def switch_project_subscription(project, sub_id, names, folder, label, name):
    """Сменить подписку всей колонки: закрыть все её сессии (их имена шлёт доска — она знает состав
    колонки, включая сабтерминалы) и поднять ОДИН чистый терминал под новой подпиской в папке
    проекта. Историю не переносим — у всех сессий проекта разговор обнуляется.
    Подписка у проекта, а не у терминала: запоминаем её и в projects.json (если проект закреплён).
    Колонка второго Mac (её имя-цель с префиксом host): сессии закрываем и поднимаем там по ssh,
    подписка должна быть host-подпиской того же Mac; в projects.json её не пишем (колонка не закреплена)."""
    srec = subs.by_id(sub_id)
    if not srec:
        return {'ok': False, 'error': 'нет такой подписки'}
    host = split(name)[0] if name else project.partition(' · ')[2]  # пустая колонка: host из имени группы
    if srec.get('host', '') != host:
        return {'ok': False, 'error': 'подписка не для этой колонки (подписка и колонка на разных Mac)'}
    if host:  # колонка второго Mac
        kill = [n for n in (names or []) if isinstance(n, str) and split(n)[0] == host
                and not PROTECTED.match(split(n)[1])]
        for n in kill:
            tmux(host, 'kill-session', '-t', f'={split(n)[1]}')
        set_pinned_sub(project.partition(' · ')[0], sub_id, host)  # у закреплённого проекта запомним; иначе держит @sub
        if folder and re.fullmatch(r'[\w:.-]+', name):
            args = [SESS, 'new', name, folder, '--sub', sub_id, '--parent', '-']
            if label:
                args.append(label)
            r = run(args, timeout=25)
            if r.returncode != 0:
                return {'ok': False, 'error': (r.stdout + r.stderr).strip() or 'не удалось поднять сессию', 'closed': len(kill)}
        return {'ok': True, 'project': project, 'closed': len(kill), 'name': name}
    live = set(session_names())  # только локальные сессии этого Mac
    kill = [n for n in (names or []) if isinstance(n, str) and not split(n)[0]
            and not PROTECTED.match(n) and n in live]
    for n in kill:  # весь состав колонки: и корни, и сабтерминалы
        run(['tmux', 'kill-session', '-t', f'={n}'])
    set_pinned_sub(project, sub_id)
    folder = os.path.expanduser(folder or '')
    if folder and name and re.fullmatch(r'[\w:.-]+', name) and os.path.isdir(folder):
        # один чистый корневой терминал; --parent «-» явно, чтобы не унаследовать родителя от вызвавшей паны
        args = [SESS, 'new', name, folder, '--sub', sub_id, '--parent', '-']
        if label:
            args.append(label)
        r = run(args, timeout=20)
        if r.returncode != 0:
            return {'ok': False, 'error': (r.stdout + r.stderr).strip() or 'не удалось поднять сессию', 'closed': len(kill)}
    return {'ok': True, 'project': project, 'closed': len(kill), 'name': name}


def projects_state():
    """Для доски: закреплённые проекты (can_new — есть ли ещё папка, sub — подписка по умолчанию)
    и кандидаты ~/Code для добавления. Проект второго Mac выдаём как колонку «имя · host»
    (ssh не дёргаем — это частый опрос; существование папки на хосте проверено при добавлении)."""
    cand = code_candidates()
    pinned = []
    for e in pinned_entries():
        host = e.get('host', '')
        pinned.append({'project': group_of(e['project'], host), 'host': host,
                       'can_new': True if host else (e['project'] in cand), 'sub': e['sub']})
    return {'pinned': pinned, 'candidates': sorted(cand), 'hosts': hosts()}


def project_default_sub(project, host=''):
    """Подписка проекта по умолчанию: закреплённая у колонки, иначе sub из config/projects, иначе по папке (subs.default_id).
    Второй Mac: закреплённая host-подписка, иначе пусто (обычный claude на том Mac)."""
    for e in pinned_entries():
        if e['project'] == project and e.get('host', '') == host and e['sub']:
            return e['sub']
    if host:
        return ''
    conf_sub = (PROJECT_CONF.get(project) or {}).get('sub')
    if isinstance(conf_sub, str) and subs.by_id(conf_sub):
        return conf_sub
    pd = project_dir(project)
    return subs.default_id(pd) if pd else subs.default_id('')


def remote_candidates(host):
    """Существующие репозитории ~/Code на втором Mac для диалога «+ проект» (по ssh, реальный регистр).
    Дефис в имени на другом Mac — обычный репозиторий (my-frontend), не worktree, поэтому такие
    папки оставляем; отбрасываем только скрытые и имена с пробелами/спецсимволами. None — Mac недоступен."""
    r = remote(host, 'ls -1 ~/Code')
    if not r:
        return None
    return {d.strip() for d in r.stdout.splitlines()
            if d.strip() and not d.startswith('.') and re.fullmatch(r'[A-Za-z0-9_.-]{1,40}', d.strip())}


def add_project(data):
    """Закрепить проект. Этот Mac: существующую папку ~/Code (add) или создать новую (create).
    Второй Mac (host): только существующую папку репозитория на нём (add, по ssh) — код не копируем.
    sub — подписка колонки (для второго Mac — host-подписка того же Mac или пусто = claude на нём)."""
    host = (data.get('host') or '').strip()
    create, add = (data.get('create') or '').strip(), (data.get('add') or '').strip()
    if host:
        if host not in hosts():
            raise ValueError('нет такого компьютера')
        if not add:
            raise ValueError('выбери папку репозитория на том компьютере')
        cand = remote_candidates(host)
        if cand is None:
            raise ValueError(f'нет связи с «{host}»')
        if add not in cand:
            raise ValueError('нет такой папки проекта на том компьютере')
        name = add
    elif create:
        if not PROJECT_RE.fullmatch(create):
            raise ValueError('имя: латиница, цифры, точка и _ (без дефиса и пробелов), до 40 символов')
        folder = os.path.join(CODE, create)
        if os.path.exists(folder) or create in code_candidates():
            raise ValueError('такая папка в ~/Code уже есть — добавь её из списка')
        os.mkdir(folder)
        name = create
    elif add:
        if add not in code_candidates():
            raise ValueError('нет такой папки проекта в ~/Code')
        name = add
    else:
        raise ValueError('не выбрана папка')
    sub = (data.get('sub') or '').strip()
    if sub:
        srec = subs.by_id(sub)
        if not srec or srec.get('host', '') != host:  # подписка должна быть того же Mac, что и проект
            sub = ''
    entries = pinned_entries()
    for e in entries:
        if e['project'] == name and e.get('host', '') == host:
            if sub:
                e['sub'] = sub
            break
    else:
        entries.append({'project': name, 'host': host, 'sub': sub})
    save_pinned(entries)
    return {'ok': True, 'project': group_of(name, host), **projects_state()}


def remove_project(data):
    name, _, host = (data.get('project') or '').strip().partition(' · ')  # «proj · mac2» → bare + host
    save_pinned([e for e in pinned_entries() if not (e['project'] == name and e.get('host', '') == host)])
    return {'ok': True, **projects_state()}


def transcribe(audio):
    """Аудио из браузера (webm/ogg) → текст через локальный whisper.cpp."""
    with tempfile.TemporaryDirectory() as tmp:
        src, wav = os.path.join(tmp, 'in'), os.path.join(tmp, 'in.wav')
        with open(src, 'wb') as f:
            f.write(audio)
        r = run(['ffmpeg', '-y', '-loglevel', 'error', '-i', src, '-ar', '16000', '-ac', '1', wav], timeout=30)
        if r.returncode != 0:
            raise RuntimeError('не удалось прочитать звук')
        hint = WHISPER_HINT + ' Сессии: ' + ', '.join(session_names()) + '.'
        r = run(['curl', '-s', '--fail', f'http://127.0.0.1:{WHISPER_PORT}/inference', '-F', f'file=@{wav}',
                 '-F', 'language=ru', '-F', 'response_format=json', '-F', f'prompt={hint}'], timeout=120)
        if r.returncode != 0:
            print('whisper:', r.returncode, r.stderr[-300:], flush=True)
            raise RuntimeError('распознавание не удалось')
        text = ' '.join(json.loads(r.stdout).get('text', '').split())
        print(f'whisper: {len(audio)} байт → {text[:200]!r}', flush=True)
        return text


FIT_MIN = (40, 10)  # меньше этого размера терминал доски окну не навязываем
terminal = None  # процесс ttyd: его дети — клиенты tmux, открытые в доске


def ttyd_index():
    """Страница ttyd со скриптом клавиш (ttyd-keys.js): родную страницу берём у временного ttyd.
    Без неё терминал всё равно работает, только без Shift+Enter и Cmd+стрелок."""
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([TTYD, '-i', 'lo0', '-p', str(port), 'true'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(30):
            try:
                html = urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=2).read().decode('utf-8')
                break
            except OSError:
                time.sleep(0.1)
        else:
            return None
    finally:
        proc.terminate()
    with open(os.path.join(HERE, 'ttyd-keys.js'), encoding='utf-8') as f:
        keys = f.read()  # терминал проксируется доской под /tty — тот же origin, отдельный порт в скрипт не подставляем
    end = html.rfind('</body>')
    if end < 0:
        return None
    # не в $TMPDIR: macOS чистит там файлы старше 3 дней, и ttyd, работающий дольше, отдаёт 404 на все терминалы
    cache = os.path.expanduser('~/Library/Caches/dispatcher')
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, f'ttyd-{TTYD_PORT}.html')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(html[:end] + '<script>' + keys + '</script>' + html[end:])
    return path


_term_lock = threading.Lock()  # чтобы параллельные открытия терминала не плодили несколько ttyd


def ttyd_listening(timeout=0.5):
    """ttyd уже принимает соединения на своём порту?"""
    try:
        with socket.create_connection(('127.0.0.1', TTYD_PORT), timeout=timeout):
            return True
    except OSError:
        return False


def start_terminal():
    global terminal
    theme = json.dumps({'background': '#1e1e1e', 'foreground': '#cccccc', 'cursor': '#aeafad'})
    index = ttyd_index()
    proc = subprocess.Popen([TTYD, '-i', 'lo0', '-p', str(TTYD_PORT), '-b', '/tty', '-W', '-a'] + (['-I', index] if index else []) + [
                             '-t', 'fontSize=13', '-t', 'fontFamily=Menlo, monospace', '-t', f'theme={theme}',
                             '-t', 'disableLeaveAlert=true', '-t', 'titleFixed=Агент', ATTACH],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    atexit.register(proc.terminate)
    terminal = proc
    for _ in range(25):  # ждём, пока ttyd привяжет порт (иначе первое открытие сразу после старта — чёрный экран)
        if proc.poll() is not None or ttyd_listening():
            break
        time.sleep(0.2)


def ensure_terminal(timeout=6.0):
    """Гарантируем живой и слушающий ttyd перед проксированием: умер — поднимаем заново, ещё не
    готов — ждём. Без этого холодный старт/упавший ttyd давали висяк и чёрный экран."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if terminal and terminal.poll() is None:
            if ttyd_listening():
                return True
        else:
            with _term_lock:
                if not terminal or terminal.poll() is not None:  # перепроверка под локом: поднимает только один поток
                    start_terminal()
            if ttyd_listening():
                return True
        time.sleep(0.2)
    return ttyd_listening()


def fit_terminal(name):
    """Окно tmux берёт размер последнего активного клиента (window-size latest). Если последней была
    вкладка VS Code, в доске окно её размера, а остальное пусто. Делаем клиента доски последним.
    На другом Mac вкладок VS Code этого Mac нет, там клиент доски и так единственный."""
    if not terminal or split(name)[0]:
        return False
    ours = set(run(['pgrep', '-P', str(terminal.pid)]).stdout.split())
    clients = run(['tmux', 'list-clients', '-t', f'={name}', '-F',
                   '#{client_pid} #{client_width} #{client_height} #{client_tty}']).stdout.split('\n')
    ttys = []
    for c in clients:
        parts = c.split(' ', 3)
        # клиент меньше 40x10 — скрытый или ещё не померившийся терминал: им окно не ужимаем
        if len(parts) == 4 and parts[0] in ours and int(parts[1]) >= FIT_MIN[0] and int(parts[2]) >= FIT_MIN[1]:
            ttys.append(parts[3])
    for tty in ttys:
        run(['tmux', 'switch-client', '-c', tty, '-t', f'={name}'])
    return bool(ttys)


def start_whisper():
    proc = subprocess.Popen([WHISPER_SERVER, '-m', WHISPER_MODEL, '-l', 'ru', '--host', '127.0.0.1',
                             '--port', str(WHISPER_PORT)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    atexit.register(proc.terminate)


# @cmd — команда из sess new --cmd (в плитке не claude), @parent — кто породил сессию (дерево колонок),
# @sub — под какой подпиской/аккаунтом поднята (значок на плитке), pane_dead — команда закончилась;
# pane_title последним: в нём бывают табы
FIELDS = '#{host}\t#{pane_current_path}\t#{pane_id}\t#{@label}\t#{@cmd}\t#{@parent}\t#{@sub}\t#{pane_dead}\t#{pane_title}'


def session_info(name, claudes):
    raw = screen_lines(name, blank=True)
    fields = run(['tmux', 'display', '-t', target(name), '-p', FIELDS]).stdout.rstrip('\n')
    return build_info(name, raw, fields, claudes)


def remote_sessions(host):
    """Все сессии другого Mac одним вызовом ssh: папки ~/Code, затем на каждую сессию строка полей и экран. Транскриптов Claude
    оттуда не берём: запрос, ответ и состояние — с экрана."""
    script = (f'export {REMOTE_ENV[4:]}; ls -1 ~/Code; for s in $(tmux list-sessions -F "#S" 2>/dev/null); do '
              f'printf "\\036%s\\n" "$s"; tmux display -t "$s:" -p {shlex.quote(FIELDS)}; '
              f'tmux capture-pane -t "$s:" -p -S -200; done')
    r = remote(host, script, timeout=15)
    if not r:
        return []
    head, *blocks = r.stdout.split('\x1e')
    dirs, out = {d.lower() for d in head.splitlines()}, []  # папки ~/Code для плюсика «новая сессия»
    for block in blocks:
        name, _, rest = block.partition('\n')
        fields, _, screen = rest.partition('\n')
        info = build_info(f'{host}:{name}', [l.rstrip() for l in screen.splitlines()], fields, {})
        info['can_new'] = bool(project_dir(info['project'], dirs))
        info['project'] = group_of(info['project'], host)
        if info.get('parent'):
            info['parent'] = f'{host}:{info["parent"]}'  # родитель — сессия того же Mac
        out.append(info)
    return out


def build_info(name, raw, fields, claudes):
    lines = [l for l in raw if l]
    host, folder, pane, label, cmd, parent, sub, dead, pane_title = (fields.split('\t', 8) + [''] * 9)[:9]
    title = display_title(split(name)[1], host, pane_title)
    prompt, reply = last_prompt(lines), last_reply(raw)
    claude = claudes.get(pane)
    found = from_transcript(transcript_path(claude[0], claude[1], claude[2] or folder)) if claude else None
    if found:
        prompt, reply = found[0] or prompt, found[1] or reply
    auto = auto_label(role_of(claude, found), title, split(name)[1], found[3] if found else '')
    sync_tab_label(name, auto)
    # Подписка: из @sub, иначе (старые сессии) по папке настроек Claude или по папке проекта.
    # На втором Mac подписку угадывать нельзя (её подписки host-only): без @sub значка нет.
    slist = subs.load()
    if not sub and not split(name)[0]:
        sub = subs.id_for_config_dir(claude[0], slist) if claude else subs.default_id(folder, slist)
    srec = subs.by_id(sub, slist) or {}
    return {
        'name': name,
        'title': title,
        'label': label or auto,
        'manual': bool(label),  # метку поставили руками (sess label или карандаш на плитке)
        'auto': auto,
        'folder': re.sub(r'^/Users/[^/]+', '~', folder),
        'path': folder,
        'remote': bool(split(name)[0]),
        'project': project_of(name, folder),
        'can_new': bool(project_dir(project_of(name, folder))),  # плюсик «новая сессия» у группы
        'state': state(lines, name, cmd, dead == '1'),
        'cmd': cmd,
        'parent': parent,  # имя сессии-родителя (@parent из sess new): доска рисует дерево колонок
        'sub': sub,  # подписка/аккаунт: значок на плитке и смена на ходу
        'sub_name': srec.get('name', sub),
        'sub_color': srec.get('color', ''),
        'sub_icon': srec.get('icon', ''),
        'prompt': prompt,
        'reply': reply,
    }


def snapshot():
    """Снимок сессий с Claude для sess restore: имя, папка, метка, подписка, id разговора.
    Id берём из ~/.claude*/sessions/<pid>.json по пане tmux — его пишет сам Claude; самый свежий
    jsonl в папке не годится, когда в одной папке несколько сессий. Нет файла, а claude в пане
    работает — id неизвестен (resume_id пустой): восстановим через claude --resume с выбором.
    Пустые шеллы не сохраняем. Пропавшие сессии остаются в снимке, только если пропали вместе
    с tmux-сервером (перезагрузка); закрытые при живом tmux из снимка уходят."""
    out = run(['tmux', 'list-panes', '-a', '-F', '#{pane_id}\t#{pane_pid}\t#{session_name}\t#{pane_current_path}\t#{@label}\t#{start_time}\t#{@parent}\t#{@sub}'])
    if out.returncode != 0:
        return  # tmux не запущен: старый снимок не трогаем, по нему и восстановят
    claudes = claude_sessions()
    procs = {}  # pid → (ppid, команда): claude бывает и самим процессом паны (zsh -ic заменяет себя), и его ребёнком
    for l in run(['ps', '-ax', '-o', 'pid=,ppid=,command=']).stdout.splitlines():
        f = l.split(None, 2)
        if len(f) == 3:
            procs[f[0]] = (f[1], f[2])
    def runs_claude(pid):
        return any('claude' in cmd for p, (pp, cmd) in procs.items() if p == pid or pp == pid)
    now, live, server_start, disp = int(time.time()), {}, 0, {}
    for line in out.stdout.splitlines():
        pane, pid, name, cwd, label, start, parent, sub = (line.split('\t') + [''] * 8)[:8]
        server_start = int(start or 0)
        if name in live:
            continue  # сессия = одно окно; лишние паны не смотрим
        c = claudes.get(pane)
        if not c and not runs_claude(pid):
            continue  # пустой zsh
        if c and DISPATCHER_RE.match(name):
            disp[name] = c
        cfg = c[0] if c else (run(['tmux', 'show-environment', '-t', name, 'CLAUDE_CONFIG_DIR']).stdout.strip().partition('=')[2] or DEFAULT_CLAUDE_DIR)
        live[name] = {'name': name, 'folder': (c[2] if c and c[2] else cwd), 'label': label,
                      'config_dir': '' if cfg == DEFAULT_CLAUDE_DIR else cfg,
                      'sub': sub or subs.id_for_config_dir(cfg),  # под какой подпиской поднять при restore
                      'resume_id': c[1] if c and os.path.exists(transcript_path(c[0], c[1], c[2] or cwd)) else '',
                      'parent': parent, 'seen': now}
    remember_dispatcher(disp)
    try:
        with open(SNAPSHOT_FILE) as f:
            old = json.load(f).get('sessions', [])
    except (OSError, ValueError, AttributeError):
        old = []
    # пропавшие при перезагрузке ждут sess restore неделю, потом забываются
    kept = [o for o in old if o.get('name') not in live and server_start > o.get('seen', 0) > now - 7 * 86400]
    os.makedirs(SOUND_DIR, exist_ok=True)
    tmp = SNAPSHOT_FILE + '.tmp'
    with open(tmp, 'w') as f:
        json.dump({'saved': now, 'sessions': sorted(live.values(), key=lambda x: x['name']) + kept}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, SNAPSHOT_FILE)


def find_transcript(cfg, sid, folder):
    """Транскрипт разговора: в папке проекта, а если разговор начинали из другой папки
    (~/dispatcher — ссылка на ~/Code/dispatcher, у Claude это разные проекты) — по id во всех."""
    p = transcript_path(cfg, sid, folder)
    if os.path.exists(p):
        return p
    hits = glob.glob(os.path.join(cfg, 'projects', '*', sid + '.jsonl'))
    return max(hits, key=os.path.getmtime) if hits else None


def remember_dispatcher(disp):
    """Запомнить разговор живого диспетчера: кнопка «Запустить диспетчера» продолжит именно его.
    Самый свежий разговор в папке диспетчера не годится: там бывают и сессии помощников.
    disp — имя сессии → (папка настроек, id разговора, папка запуска) из claude_sessions()."""
    names = sorted(disp, key=lambda n: (n != SELF, n))
    names = [n for n in names if find_transcript(disp[n][0], disp[n][1], disp[n][2] or DISPATCHER_DIR)]
    if not names:
        return
    cfg, sid, folder = disp[names[0]][:3]
    rec = {'id': sid, 'folder': folder or DISPATCHER_DIR, 'config_dir': '' if cfg == DEFAULT_CLAUDE_DIR else cfg, 'name': names[0]}
    try:
        with open(DISPATCHER_FILE) as f:
            if {k: v for k, v in json.load(f).items() if k != 'saved'} == rec:
                return
    except (OSError, ValueError, AttributeError):
        pass
    tmp = DISPATCHER_FILE + '.tmp'
    with open(tmp, 'w') as f:
        json.dump({**rec, 'saved': int(time.time())}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DISPATCHER_FILE)


def pane_runs_claude(pid):
    """В пане работает claude: сам процесс паны (zsh -ic заменяет себя) или его ребёнок."""
    out = run(['ps', '-ax', '-o', 'pid=,ppid=,command=']).stdout
    for l in out.splitlines():
        f = l.split(None, 2)
        if len(f) == 3 and (f[0] == pid or f[1] == pid) and 'claude' in f[2]:
            return True
    return False


def dispatcher_sessions():
    """Живые диспетчеры: сессии dispatcher / dispatcher-N, где работает Claude. Сначала dispatcher."""
    out = run(['tmux', 'list-panes', '-a', '-F', '#{session_name}\t#{pane_pid}\t#{pane_id}'])
    claudes, found = None, []
    for line in out.stdout.splitlines():
        name, pid, pane = (line.split('\t') + ['', ''])[:3]
        if not DISPATCHER_RE.match(name) or name in found:
            continue
        if claudes is None:
            claudes = claude_sessions()  # Claude сам пишет, в какой пане работает; в ps он виден как «2.1.317»
        if pane in claudes or pane_runs_claude(pid):
            found.append(name)
    return sorted(found, key=lambda n: (n != SELF, n))


def saved_dispatcher():
    """Запомненный разговор диспетчера, если его транскрипт ещё на диске; иначе None."""
    try:
        with open(DISPATCHER_FILE) as f:
            d = json.load(f)
        sid, folder, cfg = d['id'], d.get('folder') or DISPATCHER_DIR, d.get('config_dir') or DEFAULT_CLAUDE_DIR
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not re.fullmatch(r'[0-9a-f-]{36}', sid or '') or not os.path.isdir(folder):
        return None
    t = find_transcript(cfg, sid, folder)
    if not t:
        return None
    # запускаем в той папке, под которой лежит транскрипт: так --resume точно его найдёт
    proj = os.path.basename(os.path.dirname(t))
    for f in (folder, os.path.expanduser('~/dispatcher'), DISPATCHER_DIR):
        if os.path.isdir(f) and re.sub(r'[^A-Za-z0-9-]', '-', f) == proj:
            folder = f
            break
    return {'id': sid, 'folder': folder, 'config_dir': '' if cfg == DEFAULT_CLAUDE_DIR else cfg}


def dispatcher_state():
    names = dispatcher_sessions()
    return {'running': bool(names), 'name': names[0] if names else SELF, 'self': SELF, 'resume': bool(saved_dispatcher())}


dispatcher_lock = threading.Lock()


def start_dispatcher():
    """Поднять диспетчера, если его нет: tmux-сессия dispatcher, claude --resume запомненного разговора.
    Уже запущен — ничего не трогаем. Имя dispatcher занято пустым шеллом — берём dispatcher-2 и дальше."""
    with dispatcher_lock:
        names = dispatcher_sessions()
        if names:
            return {'ok': True, 'name': names[0], 'started': False}
        saved = saved_dispatcher()
        folder = saved['folder'] if saved else DISPATCHER_DIR
        cmd = 'claude' + (f" --resume {saved['id']}" if saved else '')
        have = set(run(['tmux', 'list-sessions', '-F', '#S']).stdout.split())
        name = SELF if SELF not in have else next(f'{SELF}-{i}' for i in range(2, 100) if f'{SELF}-{i}' not in have)
        args = ['tmux', 'new-session', '-d', '-s', name, '-c', folder]
        if saved and saved['config_dir']:
            args += ['-e', f"CLAUDE_CONFIG_DIR={saved['config_dir']}"]
        r = run(args + [f'zsh -ic {shlex.quote(cmd)}'])
        if r.returncode != 0:
            return {'ok': False, 'error': r.stderr.strip() or 'tmux не создал сессию'}
        print(f'диспетчер поднят: {name} в {folder}, {cmd}', flush=True)
        return {'ok': True, 'name': name, 'started': True, 'resumed': bool(saved)}


# ─── Доступ с телефона (кнопка в шапке) ───
# Локально: проброс <LAN-IP>:LAN_PORT → доска внутри этого процесса (ui/lanproxy.py). Без пароля, поэтому включается
# только кнопкой на самом компьютере и выключается при перезапуске доски. Через интернет: доска не настраивает туннель
# сама, а передаёт просьбу голосовому диспетчеру — тот поможет с ngrok / своим сервером / Cloudflare.
LAN_PORT = int(os.environ.get('DISPATCHER_LAN_PORT') or PORT)
LAN = lanproxy.LanProxy(PORT)
INTERNET_WAYS = {
    'ngrok': 'ngrok (быстрый туннель с HTTPS)',
    'server': 'свой сервер / VPS: обратный SSH-туннель и HTTPS',
    'cloudflare': 'Cloudflare Tunnel (cloudflared)',
    'other': 'другой способ — уточни у пользователя',
}


def phone_state(via_lan=False):
    st = LAN.status()
    url = f"http://{st['ip']}:{st['port']}" if st['on'] else None
    current = lanproxy.lan_ip()
    return {'lan': {**st, 'url': url, 'qr': qr.svg(url) if url else None, 'current_ip': current,
                    'moved': bool(st['on'] and current and current != st['ip'])},
            'via_lan': via_lan, 'dispatcher': dispatcher_state()['name'], 'ways': INTERNET_WAYS}


def set_lan(on):
    if not on:
        LAN.stop()
        print('доступ с телефона по Wi-Fi выключен', flush=True)
        return {'ok': True}
    ip = lanproxy.lan_ip()
    if not ip:
        return {'ok': False, 'error': 'не нашёл адрес компьютера в локальной сети — он подключён к Wi-Fi?'}
    try:
        LAN.start(ip, LAN_PORT)
    except OSError as e:
        busy = e.errno in (48, 98, 10048)  # EADDRINUSE на macOS / Linux / Windows
        return {'ok': False, 'error': f'порт {LAN_PORT} на {ip} занят — другой проброс уже запущен?' if busy else f'не удалось открыть {ip}:{LAN_PORT}: {e.strerror}'}
    print(f'доступ с телефона по Wi-Fi включён: http://{ip}:{LAN_PORT}', flush=True)
    return {'ok': True}


def ask_dispatcher_internet(way):
    """Передать диспетчеру просьбу настроить доступ через интернет. Текст собирается здесь из списка вариантов,
    свободный текст с доски диспетчеру не уходит. sess send диспетчеру не пишет (агенты не командуют диспетчером),
    поэтому — напрямую в его tmux-сессию, тем же способом, каким кнопка в шапке его находит."""
    if way not in INTERNET_WAYS:
        return {'ok': False, 'error': 'неизвестный вариант'}
    names = dispatcher_sessions()
    started = False
    if not names:
        r = start_dispatcher()
        if not r['ok']:
            return {'ok': False, 'error': 'диспетчер не поднялся: ' + r.get('error', '')}
        started = True
        for _ in range(30):  # claude запускается несколько секунд: до этого текст ушёл бы в шелл
            time.sleep(1)
            names = dispatcher_sessions()
            if names:
                break
        if not names:
            return {'ok': False, 'error': 'диспетчер запущен, но Claude в нём ещё не готов — попробуй через минуту'}
        time.sleep(3)
    name = names[0]
    text = (f'[Доска, кнопка «Доступ с телефона»] Пользователь хочет настроить доступ к доске через интернет: '
            f'{INTERNET_WAYS[way]}. Помоги по шагам (см. docs/remote-access.md): что установить, как защитить вход паролем доски.')
    target = f'={name}:'
    r1 = run(['tmux', 'send-keys', '-t', target, '-l', '--', text])
    time.sleep(0.4)
    r2 = run(['tmux', 'send-keys', '-t', target, 'Enter'])
    if r1.returncode or r2.returncode:
        return {'ok': False, 'error': (r1.stderr or r2.stderr).strip() or 'tmux не принял текст'}
    print(f'диспетчеру {name}: просьба о доступе через интернет ({way})', flush=True)
    return {'ok': True, 'name': name, 'started': started}


def missing_sessions():
    """Сессии из снимка, которых сейчас нет в tmux: их предлагает кнопка «Восстановить сессии»."""
    try:
        with open(SNAPSHOT_FILE) as f:
            snap = json.load(f).get('sessions', [])
    except (OSError, ValueError, AttributeError):
        return []
    have = set(run(['tmux', 'list-sessions', '-F', '#S']).stdout.split())
    return [{'name': s['name'], 'label': s.get('label', ''), 'folder': s.get('folder', '').replace(os.path.expanduser('~'), '~'),
             'resume': bool(s.get('resume_id'))} for s in snap if s.get('name') not in have]


def keep_snapshot():
    while True:
        try:
            snapshot()
        except Exception as e:
            print('снимок сессий не записан:', e, flush=True)
        time.sleep(60)


scanned_at = 0.0


def all_sessions():
    global scanned_at
    scanned_at = time.time()
    claudes = claude_sessions()
    return [session_info(n, claudes) for n in session_names()] + [s for h in hosts() for s in remote_sessions(h)]


def keep_tab_labels():
    """Метки во вкладках VS Code обновляются и при закрытой доске: раз в 10 с, если её никто не опрашивал."""
    while True:
        time.sleep(10)
        if time.time() - scanned_at > 8:
            try:
                all_sessions()
            except Exception:
                pass


PASTE_DIR = os.path.expanduser('~/.cache/dispatcher/paste')  # картинки, вставленные в терминал доски
REMOTE_PASTE_DIR = '/tmp/dispatcher-paste'  # туда же на другом Mac: путь должен открыть агент там
PASTE_KEEP = 7 * 86400
PASTE_MAX = 12 * 1024 * 1024
SHELL_SPECIAL = re.compile(r'([\s\'"\\()&;$`!*?\[\]{}<>|#~])')


class PasteError(Exception):
    pass


def paste_file(ext, data):
    os.makedirs(PASTE_DIR, exist_ok=True)
    now = time.time()
    for old in glob.glob(os.path.join(PASTE_DIR, '*')):
        try:
            if now - os.path.getmtime(old) > PASTE_KEEP:
                os.remove(old)
        except OSError:
            pass
    path = os.path.join(PASTE_DIR, time.strftime('%Y%m%d-%H%M%S-') + secrets.token_hex(3) + ext)
    if data is not None:
        with open(path, 'wb') as f:
            f.write(data)
    return path


def clipboard_paths():
    """Что лежит в буфере macOS: пути скопированных в Finder файлов или картинка, сохранённая в PNG."""
    out = paste_file('.png', None)
    r = run(['osascript', '-l', 'JavaScript', os.path.join(HERE, 'clipboard.jxa'), out], timeout=10)
    if r.returncode != 0:
        raise PasteError('не удалось прочитать буфер обмена')
    got = json.loads(r.stdout or '{}')
    return got.get('files') or ([got['image']] if got.get('image') else [])


def upload_paths(items):
    """Файлы, перетащенные в терминал: браузер не отдаёт их пути, только содержимое."""
    paths = []
    for it in items:
        ext = os.path.splitext(str(it.get('name') or ''))[1].lower()
        ext = ext if re.fullmatch(r'\.[a-z0-9]{1,8}', ext) else ''
        try:
            data = base64.b64decode(it.get('data') or '', validate=True)
        except ValueError:
            raise PasteError('файл повреждён при передаче')
        paths.append(paste_file(ext, data))
    return paths


def to_session(name, paths):
    """Пути этого Mac → пути, которые откроет агент сессии: для другого Mac файлы копируются туда по ssh."""
    host, _ = split(name)
    if not host:
        return paths
    out = []
    for p in paths:
        if not os.path.isfile(p):
            raise PasteError('на другой Mac можно передать только файлы, не папки')
        if os.path.getsize(p) > PASTE_MAX:
            raise PasteError('файл больше 12 МБ, на другой Mac не передаю')
        dest = f'{REMOTE_PASTE_DIR}/{os.path.basename(paste_file(os.path.splitext(p)[1].lower(), None))}'
        with open(p, 'rb') as f:
            r = subprocess.run(SSH + [host, f'mkdir -p {REMOTE_PASTE_DIR} && cat > {dest}'],
                               input=f.read(), capture_output=True, timeout=60)
        if r.returncode != 0:
            raise PasteError(f'не удалось передать файл на {host}')
        out.append(dest)
    return out


def paste(data):
    """Текст для вставки в терминал: пути файлов через пробел, экранированные как при перетаскивании в Terminal.
    По такому пути Claude Code сам прикрепляет картинку. Пусто — в буфере нет ни файлов, ни картинки."""
    name = data.get('name') or ''
    if name not in all_names() and name not in dispatcher_sessions():
        raise PasteError('сессия недоступна')
    upload = data.get('upload')
    paths = upload_paths(upload) if isinstance(upload, list) else clipboard_paths()
    return ' '.join(SHELL_SPECIAL.sub(r'\\\1', p) for p in to_session(name, paths))


def file_token():
    """Токен живёт в файле, а не в памяти: после перезапуска доски открытая страница с несохранёнными правками не теряет доступ."""
    os.makedirs(SOUND_DIR, exist_ok=True)
    try:
        fd = os.open(FS_TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        with open(FS_TOKEN_FILE, encoding='utf-8') as f:
            return f.read().strip()
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        token = secrets.token_urlsafe(32)
        f.write(token)
    return token


FS_TOKEN = file_token()
# xn--80aanmqdicvs1jqb.localhost — punycode для «терминальная.localhost» (красивый адрес доски);
# браузер шлёт host в punycode, *.localhost резолвится в 127.0.0.1, поэтому local_host() проходит
BOARD_HOSTS = {f'127.0.0.1:{PORT}', f'localhost:{PORT}', f'xn--80aanmqdicvs1jqb.localhost:{PORT}'}
BOARD_ORIGINS = {f'http://{h}' for h in BOARD_HOSTS}

# Разрешённые ВНЕШНИЕ Origin (туннель: ngrok/Cloudflare). Снаружи браузер на POST файлового API
# шлёт Origin своего публичного домена, а не localhost — его и надо пустить в fs_allowed().
# Список — только из $BOARD_EXTERNAL_ORIGINS (через запятую: домен или полный origin), задаётся в .env
# (репозитория или ~/.config/sess/.env) или в plist доски. Встроенных доменов нет.


def _external_origins():
    origins = set()
    hosts = {p.strip() for p in os.environ.get('BOARD_EXTERNAL_ORIGINS', '').split(',') if p.strip()}
    for h in hosts:
        if h.startswith(('http://', 'https://')):
            origins.add(h.rstrip('/'))
        else:
            origins.add(f'https://{h}')
            origins.add(f'http://{h}')
    return origins


BOARD_EXTERNAL_ORIGINS = _external_origins()

# --- Авторизация внешнего (ngrok) доступа -------------------------------------------------
# Локальный доступ (с самого мака) логина не требует — замок local_host() как был. Снаружи через
# ngrok доска сама просит вход (cookie-сессия): HTTP Basic от ngrok переспрашивал пароль на каждой
# навигации iframe/ws в iOS Safari, а cookie браузер шлёт сам со всеми same-origin запросами.
# Файл: $BOARD_AUTH_FILE → config/board-auth репозитория → ~/.config/sess/board-auth (шаблон config/board-auth.example).
AUTH_FILE = boardconfig.config_path('board-auth', 'BOARD_AUTH_FILE')
# Первый пароль, если доска сама его сгенерировала (запуск без терминала, напр. из launchd): читать и удалить.
INITIAL_PASSWORD_FILE = os.path.join(SOUND_DIR, 'board-initial-password')
SESSION_TTL = 30 * 24 * 3600  # 30 дней — чтобы не логиниться постоянно
_PBKDF_ITERS = 200_000
MIN_PASSWORD = 10  # минимальная длина пароля внешнего входа (так же, как в скрипте установки)
_auth_cache = None
_auth_lock = threading.Lock()


def _hash_password(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), _PBKDF_ITERS).hex()


def _default_login():
    if os.environ.get('BOARD_LOGIN'):
        return os.environ['BOARD_LOGIN'].strip()
    try:
        import getpass
        return getpass.getuser() or 'admin'
    except Exception:
        return 'admin'


def _new_auth(login, password):
    salt = secrets.token_hex(16)
    return {'login': login, 'salt': salt, 'hash': _hash_password(password, salt), 'secret': secrets.token_hex(32)}


def _write_auth(a):
    os.makedirs(os.path.dirname(AUTH_FILE), exist_ok=True)
    body = ('# Авторизация внешнего (туннель) доступа к доске. Права 0600, не в git.\n'
            '# Пароль хранится хэшем (pbkdf2_hmac sha256, 200000 итераций), не в открытую.\n'
            '# Сменить пароль:  python3 <репо>/ui/server.py set-password  (спросит новый, перепишет hash+salt;\n'
            '# спросит, разлогинить ли все устройства). После смены перезапусти доску.\n'
            '# Разлогинить все устройства (новый secret):  ... set-password --logout-all\n'
            '# Сменить логин:   python3 <репо>/ui/server.py set-password --login <логин>  (secret тоже меняется)\n'
            f"login = {a['login']}\nsalt = {a['salt']}\nhash = {a['hash']}\nsecret = {a['secret']}\n")
    fd = os.open(AUTH_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(body)
    os.chmod(AUTH_FILE, 0o600)  # на случай, если файл уже был с другими правами


def _read_auth():
    a = {}
    try:
        with open(AUTH_FILE, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, _, v = line.partition('=')
                    a[k.strip()] = v.strip()
    except OSError:
        return {}
    try:  # битые salt/secret (не hex) считаем отсутствующими, а не роняем каждый запрос
        bytes.fromhex(a.get('salt', 'x'))
        bytes.fromhex(a.get('secret', 'x'))
    except ValueError:
        return {}
    return a if all(a.get(k) for k in ('login', 'salt', 'hash', 'secret')) else {}


def init_auth(interactive=None):
    """Первый запуск: файла нет. Пароля по умолчанию нет. Есть терминал — спрашиваем пароль; нет (launchd) —
    генерируем случайный, кладём в INITIAL_PASSWORD_FILE (0600) и пишем в лог только путь к нему.
    $BOARD_PASSWORD (напр. из .env при установке) — взять его. Возвращает запись авторизации."""
    login = _default_login()
    password = os.environ.get('BOARD_PASSWORD') or ''
    if password and len(password) < MIN_PASSWORD:
        print(f'BOARD_PASSWORD короче {MIN_PASSWORD} символов — не используем', flush=True)
        password = ''
    if interactive is None:
        interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if not password and interactive:
        import getpass
        print(f'Внешний вход на доску ещё не настроен ({AUTH_FILE}).')
        while not password:
            password = getpass.getpass(f'Пароль для входа снаружи (логин {login}, от {MIN_PASSWORD} символов): ')
            if password and len(password) < MIN_PASSWORD:
                print(f'короче {MIN_PASSWORD} символов, ещё раз')
                password = ''
            elif password and getpass.getpass('Ещё раз: ') != password:
                print('не совпало, ещё раз')
                password = ''
    generated = not password
    if generated:
        password = secrets.token_urlsafe(12)
    a = _new_auth(login, password)
    _write_auth(a)
    if generated:
        os.makedirs(os.path.dirname(INITIAL_PASSWORD_FILE), exist_ok=True)
        fd = os.open(INITIAL_PASSWORD_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(f'login = {login}\npassword = {password}\n'
                    '# Сгенерировано доской при первом запуске. Запомни/смени (ui/server.py set-password) и удали файл.\n')
        print(f'внешний вход: сгенерирован пароль, см. {INITIAL_PASSWORD_FILE} (логин {login})', flush=True)
    return a


def load_auth(force=False):
    """Логин/хэш/секрет для cookie-сессии. Файла нет или он битый — init_auth() (без пароля по умолчанию), права 0600."""
    global _auth_cache
    if _auth_cache is not None and not force:
        return _auth_cache
    with _auth_lock:
        if _auth_cache is not None and not force:
            return _auth_cache
        a = _read_auth()
        if not a:
            try:
                a = init_auth()
            except OSError:
                # записать не удалось — внешний вход невозможен (случайный пароль, который никто не знает)
                a = _new_auth(_default_login(), secrets.token_urlsafe(32))
        _auth_cache = a
        return a


def check_password(login, password):
    a = load_auth()
    if not hmac.compare_digest(login.encode(), a['login'].encode()):
        _hash_password(password or '', a['salt'])  # то же время, что и при верном логине: не подсказываем, что логин неверный
        return False
    return hmac.compare_digest(_hash_password(password or '', a['salt']), a['hash'])


def make_session():
    a = load_auth()
    exp = str(int(time.time()) + SESSION_TTL)
    sig = hmac.new(bytes.fromhex(a['secret']), f"{a['login']}:{exp}".encode(), hashlib.sha256).hexdigest()
    return f'{exp}.{sig}'


def session_ok(token):
    """Валидна ли cookie-сессия: не просрочена и подпись сходится (HMAC на секрете из файла)."""
    if not token or '.' not in token:
        return False
    a = load_auth()
    exp, _, sig = token.partition('.')
    try:
        if int(exp) < time.time():
            return False
    except ValueError:
        return False
    want = hmac.new(bytes.fromhex(a['secret']), f"{a['login']}:{exp}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, want)


LOGIN_HTML = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Вход — Диспетчер</title><meta name="theme-color" content="#1e1e1e">
<style>
 :root { color-scheme: dark; }
 body { margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
   background:#1e1e1e; color:#ccc; font:16px/1.4 -apple-system, system-ui, sans-serif;
   padding:env(safe-area-inset-top) 16px env(safe-area-inset-bottom); }
 form { width:min(360px,100%); background:#262626; border:1px solid #333; border-radius:16px; padding:22px; }
 h1 { margin:0 0 16px; font-size:19px; }
 label { display:block; font-size:13px; color:#999; margin:12px 0 4px; }
 input { width:100%; box-sizing:border-box; font:inherit; padding:11px 12px; border-radius:10px;
   border:1px solid #3a3a3a; background:#1e1e1e; color:#eee; }
 button { width:100%; margin-top:18px; font:inherit; font-weight:600; padding:12px; border-radius:10px;
   border:0; background:#3b5bdb; color:#fff; cursor:pointer; }
 .err { margin:12px 0 0; color:#ff8787; font-size:14px; min-height:1em; }
</style></head><body>
<form method="post" action="/api/login">
 <h1>Диспетчер</h1>
 <label for="l">Логин</label><input id="l" name="login" autocomplete="username" autocapitalize="none">
 <label for="p">Пароль</label><input id="p" name="password" type="password" autocomplete="current-password" autofocus>
 <div class="err">__MSG__</div>
 <button type="submit">Войти</button>
</form></body></html>"""


# Установка доски как приложения (PWA, без service worker): манифест и иконки отдаются и без входа
PWA_FILES = {'/manifest.webmanifest': 'application/manifest+json; charset=utf-8',
             **{f'/icon{k}-{n}.png': 'image/png' for k in ('', '-maskable') for n in (192, 512)}}


class Handler(BaseHTTPRequestHandler):
    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _bytes(self, body, mime):
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def local_host(self):
        """Host защищает от DNS rebinding: чужой домен, указывающий на 127.0.0.1, не получит ни токен, ни файлы."""
        return self.client_address[0] in ('127.0.0.1', '::1') and self.headers.get('Host') in BOARD_HOSTS

    def is_tunneled(self):
        """Запрос снаружи через ngrok, а не с самого мака? ngrok-агент коннектится с 127.0.0.1 и с
        --host-header=localhost:8765, поэтому по client_address/Host он неотличим от настоящего localhost.
        Но ngrok ВСЕГДА добавляет X-Forwarded-For/-Host (IP телефона), которых у локального браузера нет —
        по ним и ловим внешний доступ. Неоднозначность трактуем как внешний (требуем вход) — направление безопасное."""
        if any(self.headers.get(h) for h in ('X-Forwarded-For', 'X-Forwarded-Host', 'Forwarded',
                                               'X-Real-IP', 'CF-Connecting-IP', 'True-Client-IP')):
            return True
        # туннель, который не переписал Host на localhost (Cloudflare и др.), — тоже внешний
        return self.headers.get('Host') not in BOARD_HOSTS

    def session_cookie(self):
        for part in (self.headers.get('Cookie') or '').split(';'):
            k, _, v = part.strip().partition('=')
            if k == 'dsess':
                return v
        return ''

    def authed(self):
        """Доступ разрешён? Локальный (не туннель) — да, как раньше. Снаружи — только с валидной cookie."""
        return (not self.is_tunneled()) or session_ok(self.session_cookie())

    def send_login(self, msg=''):
        body = LOGIN_HTML.replace('__MSG__', msg).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_login(self, length):
        """Форма логина → cookie-сессия. Доступна и локально, и снаружи без cookie (иначе не войти)."""
        self.close_connection = True
        data = self.rfile.read(length) if 0 < length <= 4096 else b''
        params = urllib.parse.parse_qs(data.decode('utf-8', 'replace'))
        login = (params.get('login', [''])[0]).strip()
        if check_password(login, params.get('password', [''])[0]):
            self.send_response(303)
            self.send_header('Location', '/')
            self.send_header('Set-Cookie',
                             f'dsess={make_session()}; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age={SESSION_TTL}')
            self.send_header('Content-Length', '0')
            self.end_headers()
        else:
            time.sleep(0.5)  # притормозить подбор пароля
            self.send_login('Неверный логин или пароль')

    def do_logout(self):
        self.close_connection = True
        self.send_response(303)
        self.send_header('Location', '/')
        self.send_header('Set-Cookie', 'dsess=; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=0')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def fs_allowed(self):
        origin = self.headers.get('Origin')  # браузер шлёт его на POST; без него чужую страницу отсечёт токен
        token = self.headers.get('X-Board-Token') or ''
        xfh = (self.headers.get('X-Forwarded-Host', '').split(',')[0]).strip()  # снаружи через туннель Origin — его домен, а не localhost
        ok_origin = (origin is None or origin in BOARD_ORIGINS or origin in BOARD_EXTERNAL_ORIGINS
                     or (xfh and origin in (f'https://{xfh}', f'http://{xfh}')))
        return (self.local_host() and ok_origin
                and self.headers.get('Sec-Fetch-Site', 'same-origin') == 'same-origin'
                and hmac.compare_digest(token.encode(), FS_TOKEN.encode()))

    def via_lan(self):
        """Запрос пришёл через проброс в Wi-Fi (lanproxy ставит метку, пришедшую снаружи выбрасывает)."""
        return self.headers.get('X-Board-Via') == 'lan'

    def do_phone(self, route, length):
        """Кнопка «Доступ с телефона». Те же проверки, что у файлового API (токен страницы, Origin, Host): чужая
        страница в браузере не включит проброс. Через сам проброс — ничего: ни выключить, ни писать диспетчеру."""
        self.close_connection = True
        if not self.fs_allowed() or self.via_lan():
            return self._json(403, {'error': 'это можно только с доски на самом компьютере'})
        try:
            data = json.loads(self.rfile.read(length) if 0 <= length <= 4096 else b'') or {}
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {'error': 'плохой JSON'})
        if route == 'lan':
            if self.is_tunneled():  # открыть доступ без пароля в чужой Wi-Fi издалека — нет
                return self._json(403, {'error': 'локальный доступ включается только на самом компьютере'})
            r = set_lan(data.get('on') is True)
            return self._json(200 if r['ok'] else 500, {**r, **phone_state()})
        if route == 'internet':
            r = ask_dispatcher_internet(data.get('way'))
            return self._json(200 if r['ok'] else 400, r)
        self._json(404, {'error': 'not found'})

    def do_fs(self, route, length):
        self.close_connection = True  # тело запроса могло остаться непрочитанным
        if not self.fs_allowed():
            return self._json(403, {'error': 'запрос отклонён'})
        if not 0 <= length <= FS_MAX_BODY:
            return self._json(413, {'error': 'слишком большой запрос'})
        try:
            data = json.loads(self.rfile.read(length) or b'{}')
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {'error': 'плохой JSON'})
        if route == 'reveal' and self.is_tunneled():  # окно Finder открылось бы на маке, а не у того, кто смотрит снаружи
            return self._json(403, {'error': 'показать в Finder можно только на самом компьютере'})
        if route == 'paste':
            try:
                return self._json(200, {'text': paste(data)})
            except (PasteError, subprocess.TimeoutExpired, OSError) as e:
                return self._json(500, {'error': str(e) if isinstance(e, PasteError) else 'вставка не удалась'})
        try:
            if route == 'raw':
                mime, body = files.raw(data.get('path'))
                return self._bytes(body, mime)
            self._json(200, files.handle(route, data))
        except files.FileError as e:
            self._json(e.code, {'error': e.message, **e.extra})

    def proxy_ttyd(self):
        """Реверс-прокси встроенного терминала: ttyd слушает 127.0.0.1:TTYD_PORT под базой /tty,
        а наружу (ngrok) торчит только порт доски. Пробрасываем /tty/* на ttyd вместе с websocket-
        апгрейдом /tty/ws, чтобы терминал открывался с телефона через тот же origin, что и доска."""
        self.close_connection = True
        if not self.local_host():  # тот же замок, что у страницы доски: шелл не отдаём чужому Host
            return self._json(403, {'error': 'запрос отклонён'})
        if not ensure_terminal():  # поднять/дождаться ttyd — лечит холодный старт и упавший терминал
            return self._json(502, {'error': 'терминал не запущен'})
        try:
            up = socket.create_connection(('127.0.0.1', TTYD_PORT), timeout=5)
        except OSError:
            return self._json(502, {'error': 'терминал не запущен'})
        try:
            ws = self.headers.get('Upgrade', '').lower() == 'websocket'
            out = [f'{self.command} {self.path} HTTP/1.1\r\n']
            for k, v in self.headers.items():
                if not ws and k.lower() == 'connection':
                    continue  # у обычных запросов форсим close, чтобы поймать конец ответа по EOF
                out.append(f'{k}: {v}\r\n')
            if not ws:
                out.append('Connection: close\r\n')
            up.sendall(''.join(out).encode('latin-1') + b'\r\n')
            length = int(self.headers.get('Content-Length', 0) or 0)
            if length:
                up.sendall(self.rfile.read(length))
            self.wfile.flush()
            client = self.connection
            up.setblocking(True)
            for sk in (client, up):  # мелкие записи ответа не ждут 40мс буфера Nagle на канале с RTT
                try:
                    sk.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except OSError:
                    pass
            if ws:  # живой терминал: двунаправленный насос, его скорость — сетевой RTT, не трогаем
                self._pump_ws(client, up)
            else:  # обычный ответ (страница ttyd ~728 КБ): читаем целиком и сжимаем — узкий туннель это главный тормоз
                self._send_proxied(client, up)
        except OSError:
            pass  # оборванный терминал не должен ронять/вешать прокси
        finally:
            try:
                up.close()
            except OSError:
                pass

    def _pump_ws(self, client, up):
        socks = [client, up]
        while socks:
            try:
                r, _, _ = select.select(socks, [], [], 300)
            except (OSError, ValueError):
                break  # сокет закрыт из другого места — выходим
            if not r:
                break  # 5 минут тишины (ttyd пингует каждые 5 c, так что это лишь страховка)
            for s in r:
                try:
                    data = s.recv(65536)
                except OSError:
                    data = b''
                other = up if s is client else client
                if not data:  # одна половина закрылась: доведём вторую до конца и выйдем
                    try:
                        other.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                    socks = []
                    break
                try:
                    other.sendall(data)
                except OSError:
                    socks = []
                    break

    def _send_proxied(self, client, up):
        """Одноразовый ответ ttyd целиком в память и, если клиент принимает gzip, сжать его.
        ttyd сам Accept-Encoding игнорирует и всегда шлёт страницу сырой (~728 КБ text/html);
        через ngrok это ~9 c передачи тела. gzip режет её ~в 4 раза → пара секунд."""
        raw = bytearray()
        while True:
            try:
                chunk = up.recv(65536)
            except OSError:
                break
            if not chunk:
                break  # ttyd ответил Connection: close — конец тела по EOF
            raw += chunk
        raw = bytes(raw)
        sep = raw.find(b'\r\n\r\n')
        if sep < 0:  # не разобрали ответ — отдаём как есть
            client.sendall(raw)
            return
        head, body = raw[:sep], raw[sep + 4:]
        lines = head.split(b'\r\n')
        status, hdr_lines = lines[0], lines[1:]
        hmap = {ln.split(b':', 1)[0].strip().lower(): ln.split(b':', 1)[1].strip()
                for ln in hdr_lines if b':' in ln}
        accept = 'gzip' in self.headers.get('Accept-Encoding', '').lower()
        ctype = hmap.get(b'content-type', b'').decode('latin-1', 'replace').lower()
        compressible = (ctype.startswith('text/') or 'javascript' in ctype
                        or 'json' in ctype or 'css' in ctype or 'xml' in ctype or 'svg' in ctype)
        already = b'content-encoding' in hmap  # ttyd не сжимает, но на всякий случай не трогаем сжатое
        chunked = b'transfer-encoding' in hmap  # длину тела берём из Content-Length, chunked не переупаковываем
        if accept and compressible and not already and not chunked and len(body) > 512:
            gz = gzip.compress(body, 6)
            drop = (b'content-length', b'content-encoding', b'transfer-encoding', b'vary')
            keep = [ln for ln in hdr_lines if b':' in ln and ln.split(b':', 1)[0].strip().lower() not in drop]
            keep += [b'Content-Encoding: gzip', b'Vary: Accept-Encoding',
                     b'Content-Length: ' + str(len(gz)).encode()]
            client.sendall(status + b'\r\n' + b'\r\n'.join(keep) + b'\r\n\r\n' + gz)
        else:
            client.sendall(raw)

    def do_GET(self):
        p = self.path.split('?', 1)[0]
        if p in PWA_FILES:  # манифест и иконки — без входа: Chrome скачивает их без cookie, а секретов в них нет
            with open(os.path.join(HERE, p.lstrip('/')), 'rb') as f:
                return self._bytes(f.read(), PWA_FILES[p])
        if not self.authed():  # снаружи без cookie: страница — форма логина, остальное (вкл. /tty, ws) — 401
            return self.send_login() if p == '/' else self._json(401, {'error': 'нужен вход'})
        if p == '/tty' or p.startswith('/tty/'):
            return self.proxy_ttyd()
        path, _, query = self.path.partition('?')
        if path == '/':
            if not self.local_host():
                return self._json(403, {'error': 'запрос отклонён'})
            with open(os.path.join(HERE, 'index.html'), 'rb') as f:
                body = f.read().replace(b'__FS_TOKEN__', FS_TOKEN.encode())
            self._bytes(body, 'text/html; charset=utf-8')
        elif path == '/editor.js':
            with open(os.path.join(HERE, 'editor.js'), 'rb') as f:
                self._bytes(f.read(), 'text/javascript; charset=utf-8')
        elif path == '/api/sessions':
            self._json(200, all_sessions())
        elif path == '/api/sound':
            self._json(200, sound())
        elif path == '/api/order':
            self._json(200, tile_order())
        elif path == '/api/colors':
            self._json(200, colors())
        elif path == '/api/projects':
            self._json(200, projects_state())
        elif path == '/api/subscriptions':
            self._json(200, subscriptions_public())
        elif path == '/api/sub-options':
            h = urllib.parse.unquote(dict(p.split('=', 1) for p in query.split('&') if '=' in p).get('host', ''))
            self._json(200, sub_options(h))
        elif path == '/api/code-dirs':  # репозитории ~/Code на втором Mac для диалога «+ проект»
            h = urllib.parse.unquote(dict(p.split('=', 1) for p in query.split('&') if '=' in p).get('host', ''))
            if h not in hosts():
                self._json(400, {'error': 'нет такого компьютера'})
            else:
                cand = remote_candidates(h)
                shown = {e['project'] for e in pinned_entries() if e.get('host', '') == h}
                self._json(200, {'reachable': cand is not None,
                                 'dirs': sorted(d for d in (cand or set()) if d not in shown)})
        elif path == '/api/missing':
            self._json(200, missing_sessions())
        elif path == '/api/dispatcher':
            self._json(200, dispatcher_state())
        elif path == '/api/say/next':
            q = urllib.parse.parse_qs(query)
            try:
                wait = float(q.get('wait', ['25'])[0])
            except ValueError:
                wait = 25
            self._json(200, say_next(q.get('after', ['now'])[0], wait))
        elif path.startswith('/api/say/') and SAY_RE.match(path[len('/api/say/'):]):
            try:
                with open(os.path.join(SAY_DIR, path[len('/api/say/'):]), 'rb') as f:
                    self._bytes(f.read(), 'audio/wav')
            except OSError:
                self._json(404, {'error': 'фразы уже нет'})
        elif path == '/api/phone':
            self._json(200, phone_state(self.via_lan()))
        elif path == '/api/screen':
            name = urllib.parse.unquote(dict(p.split('=', 1) for p in query.split('&') if '=' in p).get('name', ''))
            if name not in all_names():
                return self._json(404, {'error': 'нет такой сессии'})
            self._json(200, {'lines': screen_lines(name, 120)[-60:]})
        else:
            self._json(404, {'error': 'not found'})

    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        if self.path == '/api/login':  # вход — без cookie (иначе не залогиниться)
            return self.do_login(length)
        if not self.authed():  # снаружи без cookie ни одна команда доски не проходит
            self.close_connection = True
            return self._json(401, {'error': 'нужен вход'})
        if self.path == '/api/logout':
            return self.do_logout()
        if self.path.startswith('/api/fs/'):
            return self.do_fs(self.path[len('/api/fs/'):], length)
        if self.path.startswith('/api/phone/'):
            return self.do_phone(self.path[len('/api/phone/'):], length)
        if self.path == '/api/transcribe':
            try:
                return self._json(200, {'text': transcribe(self.rfile.read(length))})
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                return self._json(500, {'error': str(e)})
        try:
            data = json.loads(self.rfile.read(length) or b'{}')
        except json.JSONDecodeError:
            return self._json(400, {'error': 'плохой JSON'})
        if self.path == '/api/sound':
            try:
                return self._json(200, set_sound(data))
            except (TypeError, ValueError):
                return self._json(400, {'error': 'громкость — число от 0 до 100'})
        if self.path == '/api/order':
            try:
                return self._json(200, set_order(data))
            except ValueError:
                return self._json(400, {'error': 'плохой порядок'})
        if self.path == '/api/colors':
            try:
                return self._json(200, set_color(data))
            except ValueError:
                return self._json(400, {'error': 'нет такого цвета'})
        if self.path == '/api/projects/add':
            try:
                return self._json(200, add_project(data))
            except (ValueError, OSError) as e:
                return self._json(400, {'error': str(e)})
        if self.path == '/api/projects/remove':
            return self._json(200, remove_project(data))
        if self.path == '/api/switch-project-sub':  # сменить подписку всей колонки: закрыть её сессии и поднять одну чистую
            r = switch_project_subscription(
                (data.get('project') or '').strip(), (data.get('sub') or '').strip(),
                data.get('names') or [], (data.get('path') or '').strip(),
                ' '.join((data.get('label') or '').split())[:80], (data.get('name') or '').strip())
            return self._json(200 if r['ok'] else 500, r)
        if self.path == '/api/subscriptions/add':  # новая подписка любого типа: своя папка конфига + запись
            try:
                return self._json(200, add_subscription(data))
            except ValueError as e:
                return self._json(400, {'error': str(e)})
            except OSError as e:
                return self._json(400, {'error': 'не удалось создать папку конфига: ' + str(e)})
        if self.path == '/api/subscriptions/edit':  # поменять название/букву/цвет (тип и команду не трогаем)
            sid = (data.get('id') or '').strip()
            name = ' '.join((data.get('name') or '').split())[:40]
            icon = (data.get('icon') or '').strip()[:2]
            color = (data.get('color') or '').strip()
            if not sid or not name or not icon:
                return self._json(400, {'error': 'нужно название и буква значка'})
            if color not in COLOR_NAMES:
                return self._json(400, {'error': 'нет такого цвета'})
            if not subs.update(sid, name=name, icon=icon, color=color):
                return self._json(400, {'error': 'нет такой подписки'})
            return self._json(200, {'ok': True, 'subs': subscriptions_public()})
        if self.path == '/api/subscriptions/remove':  # удалить — только если ею не пользуются; пустую папку убираем
            r = remove_subscription((data.get('id') or '').strip())
            return self._json(200 if r['ok'] else 400, r)
        if self.path == '/api/restore':
            r = run([RESTORE], timeout=60)
            out = (r.stdout + r.stderr).strip()
            return self._json(200 if r.returncode == 0 else 500, {'ok': r.returncode == 0, 'out': out, 'error': out})
        if self.path == '/api/new':
            project, _, host = (data.get('project') or '').partition(' · ')  # группа другого Mac: «proj · mac2»
            if host and host not in hosts():
                return self._json(400, {'error': 'нет такого компьютера'})
            folder = project_dir(project, code_dirs(host) if host else None)
            if not folder:
                return self._json(400, {'error': 'у этой группы нет папки проекта'})
            label = ' '.join((data.get('label') or '').split())
            name = (f'{host}:' if host else '') + free_name(project, host)
            extra = []
            sub = (data.get('sub') or '').strip()
            if host:  # второй Mac: host-подписка того же Mac (напр. Cursor) или закреплённая у проекта, иначе claude там
                sub = sub or project_default_sub(project, host)
                srec = subs.by_id(sub) if sub else None
                if srec and srec.get('host', '') == host:
                    extra = ['--sub', sub]
            else:  # этот Mac: подписка колонки, но не host-подписка (та — только для своего Mac)
                sub = sub or project_default_sub(project)
                srec = subs.by_id(sub) if sub else None
                if srec and not srec.get('host'):
                    extra = ['--sub', sub]
            r = run([SESS, 'new', name, folder] + extra + ([label] if label else []), timeout=25)
            if r.returncode != 0:
                return self._json(500, {'error': (r.stdout + r.stderr).strip() or 'не удалось создать сессию'})
            return self._json(200, {'ok': True, 'name': name})
        if self.path == '/api/dispatcher/start':
            r = start_dispatcher()
            return self._json(200 if r['ok'] else 500, r)
        name = data.get('name', '')
        if self.path == '/api/fit' and name in dispatcher_sessions():  # терминал диспетчера: только размер окна
            return self._json(200, {'ok': fit_terminal(name)})
        if name not in all_names():
            return self._json(400, {'error': 'сессия недоступна'})
        if self.path == '/api/send':
            text = (data.get('text') or '').strip()
            if not text:
                return self._json(400, {'error': 'пустой текст'})
            r = run([SESS, 'send', name, text], timeout=20)
            return self._json(200 if r.returncode == 0 else 500, {'ok': r.returncode == 0, 'out': r.stdout + r.stderr})
        if self.path == '/api/label':
            label = ' '.join((data.get('label') or '').split())[:80]
            r = run([SESS, 'label', name, label or '-'], timeout=20)
            return self._json(200 if r.returncode == 0 else 500, {'ok': r.returncode == 0, 'error': (r.stdout + r.stderr).strip()})
        if self.path == '/api/parent':  # вложить плитку в родителя или вынуть (пусто/-): тот же @parent, что sess new
            parent = (data.get('parent') or '').strip()
            r = run([SESS, 'parent', name, parent or '-'], timeout=20)
            return self._json(200 if r.returncode == 0 else 500, {'ok': r.returncode == 0, 'error': (r.stdout + r.stderr).strip()})
        if self.path == '/api/kill':
            if PROTECTED.match(name):
                return self._json(400, {'error': 'сессии диспетчера с доски не закрываются'})
            host, n = split(name)
            r = tmux(host, 'kill-session', '-t', f'={n}')
            return self._json(200 if r.returncode == 0 else 500, {'ok': r.returncode == 0})
        if self.path == '/api/fit':
            return self._json(200, {'ok': fit_terminal(name)})
        if self.path == '/api/key':
            key = data.get('key', '')
            if key not in KEYS:
                return self._json(400, {'error': 'клавиша не разрешена'})
            r = run([SESS, 'key', name, key], timeout=20)
            return self._json(200 if r.returncode == 0 else 500, {'ok': r.returncode == 0})
        self._json(404, {'error': 'not found'})

    def log_message(self, fmt, *args):
        pass


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'set-password':
        # set-password [--login <логин>] [--logout-all]: сменить пароль внешнего входа.
        # Secret (ключ подписи cookie) сохраняется — вошедшие устройства остаются в системе, — если не попросили
        # --logout-all (или «да» на вопрос) и логин не меняется. Новый secret инвалидирует все активные cookie.
        import getpass
        args = sys.argv[2:]
        a = _read_auth()
        login = a.get('login') or _default_login()
        if '--login' in args:
            i = args.index('--login')
            if i + 1 >= len(args) or not args[i + 1].strip():
                sys.exit('--login: укажи логин')
            login = args[i + 1].strip()
        unknown = [x for i, x in enumerate(args) if x not in ('--login', '--logout-all')
                   and not (i > 0 and args[i - 1] == '--login')]
        if unknown:
            sys.exit('использование: server.py set-password [--login <логин>] [--logout-all]')
        pw = getpass.getpass(f'Новый пароль для входа на доску (логин {login}, от {MIN_PASSWORD} символов): ')
        if not pw:
            sys.exit('пусто — отмена')
        if len(pw) < MIN_PASSWORD:
            sys.exit(f'пароль короче {MIN_PASSWORD} символов — отмена')
        if getpass.getpass('Ещё раз: ') != pw:
            sys.exit('не совпало — отмена')
        logout_all = '--logout-all' in args or not a.get('secret') or a.get('login') != login
        if not logout_all and sys.stdin.isatty():
            logout_all = input('Разлогинить все устройства (новый secret)? [y/N] ').strip().lower() in ('y', 'yes', 'д', 'да')
        new = _new_auth(login, pw)  # с новым secret
        if not logout_all:
            new['secret'] = a['secret']  # активные сессии переживают смену пароля
        _write_auth(new)
        if os.path.exists(INITIAL_PASSWORD_FILE):
            os.remove(INITIAL_PASSWORD_FILE)
        sys.exit(f'готово: {AUTH_FILE} (логин {login}' + ('; все устройства разлогинены' if logout_all else '')
                 + '). Перезапусти доску, чтобы изменения вступили в силу.')
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # чтобы atexit погасил whisper-server и ttyd
    try:  # порт занимаем первым: если доска уже запущена, вторая копия выходит, не трогая whisper и ttyd
        httpd = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    except OSError as e:
        sys.exit(f'порт {PORT} занят, доска уже запущена? ({e})')
    load_auth()  # первый запуск: создать board-auth (0600) — спросить пароль или сгенерировать, см. init_auth
    start_whisper()
    start_terminal()
    threading.Thread(target=keep_tab_labels, daemon=True).start()
    threading.Thread(target=keep_snapshot, daemon=True).start()
    print(f'http://127.0.0.1:{PORT}', flush=True)
    httpd.serve_forever()
