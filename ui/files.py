"""Файлы для редактора доски: всё только внутри разрешённых корней. Проверка запроса (Host, Origin, токен) — в server.py."""
import collections, hashlib, mimetypes, os, stat, sys, threading, time, unicodedata

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin'))
import boardconfig  # noqa: E402  подмешивает .env до чтения переменных ниже

# Корни файлового доступа редактора: $DISPATCHER_FS_ROOTS через запятую (~ раскрывается), иначе папка проектов
# ($DISPATCHER_CODE_DIR, по умолчанию ~/Code). Первый корень — папка проектов: её подпапки идут в переключатель.
ROOTS = boardconfig.fs_roots()
MAX_EDIT = 2 * 1024 * 1024  # больше — только чтение, и в редактор уходит начало файла
MAX_IMAGE = 20 * 1024 * 1024
MAX_LIST = 5000
MAX_RESULTS = 200
SEARCH_LIMIT = (60000, 3.0)  # сколько записей и секунд тратить на поиск по имени
MAX_LOCATE = 40  # сколько путей из терминала проверять за один запрос
MAX_CHOICES = 30
INDEX_TTL = 20  # указатель имён проекта для ссылок в терминале: наведение мыши не должно обходить дерево заново
HIDDEN = {'.git', 'node_modules', '__pycache__', '.venv', 'venv', '.DS_Store', '.next', '.nuxt', '.turbo', '.cache', '.gradle',
          '.pytest_cache', '.mypy_cache', '.ruff_cache', '.dart_tool', '.expo', 'Pods', 'DerivedData'}
IMAGES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp',
          '.svg': 'image/svg+xml', '.bmp': 'image/bmp', '.ico': 'image/x-icon', '.avif': 'image/avif'}
write_lock = threading.Lock()  # сверка хеша и запись — одним шагом
index_lock = threading.Lock()  # соседние запросы ждут готовый указатель, а не строят свой
indexes = {}  # папка проекта → (когда построен, имя → пути)


class FileError(Exception):
    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra


def real_roots():
    return [os.path.realpath(r) for r in ROOTS if os.path.isdir(r)]


def inside(path, roots=None):
    return any(path == r or path.startswith(r + os.sep) for r in (roots or real_roots()))


def resolve(path):
    """Настоящий путь внутри корней: «..» отклоняем сразу, симлинк наружу отсекает realpath."""
    if not isinstance(path, str) or not path or '\0' in path or not os.path.isabs(path):
        raise FileError(400, 'плохой путь')
    if '..' in path.split(os.sep):
        raise FileError(403, 'путь выходит за разрешённые папки')
    real = os.path.realpath(path)
    if not inside(real):
        raise FileError(403, 'путь выходит за разрешённые папки')
    return real


def regular(real):
    try:
        st = os.stat(real)
    except OSError:
        raise FileError(404, 'файла нет')
    if not stat.S_ISREG(st.st_mode):
        raise FileError(400, 'это не обычный файл')
    return st


def roots():
    """Варианты для переключателя корня: сами корни и папки первого уровня первого корня (папки проектов)."""
    out = []
    for r in real_roots():
        out.append({'path': r, 'name': os.path.basename(r)})
        if r != os.path.realpath(ROOTS[0]):
            continue
        with os.scandir(r) as it:
            names = sorted((e.name for e in it if e.is_dir() and not e.name.startswith('.')), key=str.lower)
        out += [{'path': os.path.join(r, n), 'name': n} for n in names]
    return out


def is_visible(entry, allowed):
    if entry.name in HIDDEN:
        return False
    return not entry.is_symlink() or inside(os.path.realpath(entry.path), allowed)  # симлинк наружу в дереве не показываем


def list_dir(path):
    real = resolve(path)
    if not os.path.isdir(real):
        raise FileError(404, 'папки нет')
    allowed = real_roots()
    try:
        with os.scandir(real) as it:
            entries = [e for e in it if is_visible(e, allowed)]
    except OSError:
        raise FileError(403, 'папка недоступна')
    entries.sort(key=lambda e: (not e.is_dir(), e.name.lower()))
    items = [{'name': e.name, 'path': os.path.join(real, e.name), 'dir': e.is_dir()} for e in entries[:MAX_LIST]]
    parent = os.path.dirname(real)
    return {'path': real, 'items': items, 'parent': parent if inside(parent, allowed) else None, 'truncated': len(entries) > MAX_LIST}


def nfc(s):
    return unicodedata.normalize('NFC', s).lower()  # macOS хранит «й» и «ё» двумя символами


def walk(root):
    """Обход в ширину: ближние к корню записи первыми. None в конце значит, что обход оборвался по лимиту."""
    allowed = real_roots()
    queue, seen, scanned = collections.deque([root]), {root}, 0
    deadline = time.time() + SEARCH_LIMIT[1]
    while queue:
        folder = queue.popleft()
        try:
            with os.scandir(folder) as it:
                entries = sorted((e for e in it if is_visible(e, allowed)), key=lambda e: e.name.lower())
        except OSError:
            continue
        for e in entries:
            scanned += 1
            if e.is_dir():
                real = os.path.realpath(e.path)
                if real not in seen:  # симлинк может вести по кругу
                    seen.add(real)
                    queue.append(e.path)
            yield e
        if scanned >= SEARCH_LIMIT[0] or time.time() > deadline:
            yield None
            return


def search(path, query):
    """Поиск по имени: ближние к корню файлы находятся первыми."""
    root = resolve(path)
    needle = nfc((query or '').strip())
    if not needle:
        return {'items': [], 'truncated': False}
    found = []
    for e in walk(root):
        if e is None:
            return {'items': found, 'truncated': True}
        if needle in nfc(e.name):
            found.append({'name': e.name, 'path': e.path, 'dir': e.is_dir(), 'rel': os.path.relpath(e.path, root)})
            if len(found) >= MAX_RESULTS:
                return {'items': found, 'truncated': True}
    return {'items': found, 'truncated': False}


def project_root(base):
    """Ближайшая папка с .git над папкой сессии (в worktree .git — файл), без неё сама папка."""
    allowed, folder = real_roots(), base
    while inside(folder, allowed):
        if os.path.exists(os.path.join(folder, '.git')):
            return folder
        folder = os.path.dirname(folder)
    return base


def name_index(project):
    with index_lock:
        built, names = indexes.get(project, (0, None))
        if time.time() - built > INDEX_TTL:
            names = {}
            for e in walk(project):
                if e is not None and not e.is_dir():
                    names.setdefault(nfc(e.name), []).append(e.path)
            indexes[project] = (time.time(), names)
        return names


def existing(path):
    """Вердикт по пути из терминала. Наличие файла вне корней сообщаем, чтобы объяснить отказ, но не читаем его.
    «..» здесь законны (сессия ссылается на соседнюю папку): граница проверяется по настоящему пути, как в resolve."""
    path = os.path.normpath(path)
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return None
    except (OSError, ValueError):
        return None
    real = os.path.realpath(path)
    return {'status': 'file', 'path': real} if inside(real) else {'status': 'outside', 'path': path}


def locate(base, text):
    """Файл за текстом из терминала: абсолютный путь, ~/…, от папки сессии, от корня проекта, по имени в проекте."""
    missing = {'status': 'missing'}
    if not isinstance(text, str) or not text:
        return missing
    text = os.path.expanduser(text)
    if os.path.isabs(text):
        return existing(text) or missing
    if not isinstance(base, str) or not os.path.isabs(base):
        return missing
    base = os.path.realpath(base)
    project = project_root(base)
    rels = [text] + [text[2:]] * text.startswith(('a/', 'b/'))  # пути из git diff
    for folder in (base, project):
        for rel in rels:
            found = existing(os.path.join(folder, rel))
            if found:
                return found
    if not inside(project) or '..' in text.split(os.sep):  # вне корней дерево не обходим
        return missing
    names, hits = name_index(project), []
    for rel in rels:
        tail = os.sep + nfc(os.path.normpath(rel))
        hits += [p for p in names.get(nfc(os.path.basename(rel)), []) if nfc(p).endswith(tail) and p not in hits]
    hits = [h for h in (existing(p) for p in hits) if h and h['status'] == 'file']
    if not hits:
        return missing
    if len(hits) == 1:
        return hits[0]
    return {'status': 'many', 'items': [{'path': h['path'], 'name': os.path.basename(h['path']), 'rel': os.path.relpath(h['path'], project)}
                                        for h in hits[:MAX_CHOICES]]}


def locate_many(base, paths):
    return {p: locate(base, p) for p in (paths if isinstance(paths, list) else [])[:MAX_LOCATE] if isinstance(p, str)}


def version(st, data=None):
    out = {'mtime_ns': str(st.st_mtime_ns), 'size': st.st_size}
    if data is not None:
        out['hash'] = hashlib.sha256(data).hexdigest()
    return out


def as_text(data, cut=False):
    """Текст файла или None, если он бинарный. Обрезанный файл может кончаться на середине символа."""
    if b'\0' in data[:8192]:
        return None
    try:
        return data.decode('utf-8', 'ignore' if cut else 'strict')
    except UnicodeDecodeError:
        return None


def read(path):
    real = resolve(path)
    st = regular(real)
    out = {'path': real, 'name': os.path.basename(real), **version(st)}
    ext = os.path.splitext(real)[1].lower()
    if ext in IMAGES and ext != '.svg':
        return {**out, 'kind': 'image', 'readonly': True}
    big = st.st_size > MAX_EDIT
    with open(real, 'rb') as f:
        data = f.read(MAX_EDIT)
    text = as_text(data, big)
    if text is None:
        return {**out, 'kind': 'binary', 'readonly': True}
    return {**out, **version(st, data), 'kind': 'text', 'text': text, 'readonly': big, 'truncated': big}


def raw(path):
    real = resolve(path)
    st = regular(real)
    mime = IMAGES.get(os.path.splitext(real)[1].lower())
    if not mime:
        raise FileError(415, 'это не картинка')
    if st.st_size > MAX_IMAGE:
        raise FileError(413, 'картинка слишком большая')
    with open(real, 'rb') as f:
        return mime, f.read()


def stat_many(paths):
    """Для опроса открытых вкладок. Файла нет — null, путь вне корней — тоже null."""
    out = {}
    for p in paths if isinstance(paths, list) else []:
        try:
            real = resolve(p)
            out[p] = version(regular(real))
        except FileError:
            out[p] = None
    return out


def write(path, text, base_hash, force=False):
    real = resolve(path)
    if '.git' in (part.lower() for part in real.split(os.sep)):  # APFS не различает регистр: .GIT — та же папка
        raise FileError(403, 'в .git писать нельзя')
    if not isinstance(text, str):
        raise FileError(400, 'нет текста')
    try:
        data = text.encode('utf-8')
    except UnicodeEncodeError:
        raise FileError(400, 'текст не в UTF-8')
    if len(data) > MAX_EDIT:
        raise FileError(413, 'файл больше 2 МБ, сохранять нельзя')
    with write_lock:
        try:
            st = os.stat(real)
        except FileNotFoundError:
            st = None
        if st and not stat.S_ISREG(st.st_mode):
            raise FileError(400, 'это не обычный файл')
        if st:
            if st.st_size > MAX_EDIT:
                raise FileError(403, 'файл больше 2 МБ, только чтение')
            with open(real, 'rb') as f:
                current = f.read()
            if as_text(current) is None:
                raise FileError(403, 'бинарный файл, только чтение')
        if not force:
            if not st:
                raise FileError(409, 'файл удалён на диске', deleted=True)
            if version(st, current)['hash'] != base_hash:
                raise FileError(409, 'файл изменён на диске', **version(st, current))
        # Через временный файл рядом: оборвавшаяся запись не оставит половину файла, агент не прочтёт половину
        tmp = f'{real}.{os.getpid()}.{threading.get_ident()}.tmp'
        try:
            with open(tmp, 'wb') as f:
                f.write(data)
            if st:
                os.chmod(tmp, stat.S_IMODE(st.st_mode))
            os.replace(tmp, real)
        except OSError as e:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise FileError(500, f'не удалось записать: {e.strerror}')
        return version(os.stat(real), data)


def handle(route, data):
    """route — хвост /api/fs/…; возвращает объект для JSON."""
    if route == 'roots':
        return {'roots': roots()}
    if route == 'list':
        return list_dir(data.get('path'))
    if route == 'search':
        return search(data.get('path'), data.get('q'))
    if route == 'locate':
        return {'files': locate_many(data.get('base'), data.get('paths'))}
    if route == 'read':
        return read(data.get('path'))
    if route == 'stat':
        return {'files': stat_many(data.get('paths'))}
    if route == 'write':
        return write(data.get('path'), data.get('text'), data.get('base_hash'), data.get('force') is True)
    raise FileError(404, 'not found')
