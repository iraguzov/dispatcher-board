#!/usr/bin/env python3
"""Где лежат конфиги и секреты доски/sess. Один модуль на всех: доска (ui/server.py), subs.py, sess-restore.

Layout (шаблоны *.example — в git, настоящие файлы — нет, см. .gitignore и config/README.md):

  <репо>/.env                      настройки доски (порт, внешние домены туннеля, логин…), KEY=VALUE
  <репо>/config/board-auth         логин/salt/hash/secret внешнего входа        (шаблон board-auth.example)
  <репо>/config/subscriptions.json подписки: аккаунты Claude, Codex, Ollama…  (шаблон subscriptions.example.json)
  <репо>/config/projects/<p>.json  настройки проекта-колонки: цвет, папка, подписка (шаблон *.example.json)
  <репо>/config/secrets/<id>.env   секреты подписки <id> (API-ключи), подмешиваются в её env (шаблон *.env.example)
  <репо>/config/hosts              другие Mac с агентами: алиас ssh на строку

Каждый файл ищется по порядку: явная переменная окружения → <репо>/config/… → ~/.config/sess/… (старое
место, обратная совместимость). Если файла нет нигде, новый создаётся в ~/.config/sess/ — там же, где
состояние доски (снимок сессий, порядок плиток, громкость). Каталоги переопределяются:
  DISPATCHER_CONFIG_DIR  вместо <репо>/config
  DISPATCHER_STATE_DIR   вместо ~/.config/sess
"""
import glob, json, os, re

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.expanduser('~')


def parse_env(path):
    """KEY=VALUE построчно (# — комментарий, «export » в начале и кавычки вокруг значения снимаются)."""
    env = {}
    try:
        with open(path, encoding='utf-8') as f:
            lines = f.read().splitlines()
    except OSError:
        return env
    for line in lines:
        line = line.strip()
        if line.startswith('export '):
            line = line[7:].strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, _, v = line.partition('=')
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in '"\'':
            v = v[1:-1]
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', k):
            env[k] = v
    return env


def _load_env_file(path):
    """Подмешать файл в окружение. Уже заданное не перебиваем: переменная из plist/шелла главнее файла."""
    for k, v in parse_env(path).items():
        os.environ.setdefault(k, v)


STATE_DIR = os.path.expanduser(os.environ.get('DISPATCHER_STATE_DIR') or '~/.config/sess')
# .env репозитория, затем ~/.config/sess/.env (личные настройки вне репо). Первый найденный ключ побеждает.
_load_env_file(os.path.join(REPO, '.env'))
_load_env_file(os.path.join(STATE_DIR, '.env'))
STATE_DIR = os.path.expanduser(os.environ.get('DISPATCHER_STATE_DIR') or '~/.config/sess')
CONFIG_DIR = os.path.expanduser(os.environ.get('DISPATCHER_CONFIG_DIR') or os.path.join(REPO, 'config'))


CODE_DIR = os.path.expanduser(os.environ.get('DISPATCHER_CODE_DIR') or '~/Code')


def fs_roots():
    """Корни файлового доступа редактора доски: $DISPATCHER_FS_ROOTS через запятую, иначе только папка проектов.
    Пустые и относительные пути пропускаем: доступ только по явным абсолютным корням."""
    raw = os.environ.get('DISPATCHER_FS_ROOTS', '')
    out = []
    for p in raw.split(','):
        p = os.path.expanduser(p.strip())
        if p and os.path.isabs(p) and os.path.normpath(p) not in out:
            out.append(os.path.normpath(p))
    return out or [CODE_DIR]


def config_path(name, env=None):
    """Путь к настоящему конфигу name: $env → CONFIG_DIR/name → STATE_DIR/name. Нет нигде — STATE_DIR/name
    (туда создаём). Шаблон name.example сюда никогда не попадает: он только образец."""
    if env and os.environ.get(env):
        return os.path.expanduser(os.environ[env])
    for d in (CONFIG_DIR, STATE_DIR):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return os.path.join(STATE_DIR, name)


def config_dirs(sub):
    """Каталоги с пер-элементными файлами (projects/, secrets/): сначала CONFIG_DIR, потом STATE_DIR."""
    return [os.path.join(d, sub) for d in (CONFIG_DIR, STATE_DIR)]


def projects():
    """Проект → настройки из config/projects/<проект>.json (и ~/.config/sess/projects/). Поля (все необязательны):
      color   цвет колонки по умолчанию (палитра доски)
      folder  имя папки в ~/Code, если оно отличается от имени проекта (myapp → myapp_repo)
      sub     подписка колонки по умолчанию (id из subscriptions.json)
      terms   слова-подсказки распознавателю голоса (список строк)
    Шаблоны *.example.json пропускаем. Одноимённый файл из CONFIG_DIR главнее STATE_DIR."""
    out = {}
    for d in reversed(config_dirs('projects')):
        for f in sorted(glob.glob(os.path.join(d, '*.json'))):
            name = os.path.basename(f)[:-5]
            if name.endswith('.example') or not re.fullmatch(r'[A-Za-z0-9_.-]{1,60}', name):
                continue
            try:
                with open(f, encoding='utf-8') as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                out[name] = data
    return out


def secret_env(sid):
    """Секреты подписки: config/secrets/<id>.env (и ~/.config/sess/secrets/<id>.env), KEY=VALUE.
    Держим их отдельно от subscriptions.json, чтобы список подписок можно было показать/скопировать без ключей."""
    if not sid or not re.fullmatch(r'[A-Za-z0-9_.-]{1,60}', sid):
        return {}
    env = {}
    for d in reversed(config_dirs('secrets')):
        env.update(parse_env(os.path.join(d, sid + '.env')))
    return env


if __name__ == '__main__':  # отладка: где что ищется
    import sys
    if sys.argv[1:2] == ['path'] and len(sys.argv) > 2:
        print(config_path(sys.argv[2]))
    else:
        print(json.dumps({'repo': REPO, 'config_dir': CONFIG_DIR, 'state_dir': STATE_DIR,
                          'board-auth': config_path('board-auth', 'BOARD_AUTH_FILE'),
                          'subscriptions': config_path('subscriptions.json', 'DISPATCHER_SUBSCRIPTIONS'),
                          'hosts': config_path('hosts'),
                          'projects': sorted(projects())}, ensure_ascii=False, indent=1))
