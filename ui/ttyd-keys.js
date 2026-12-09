// Клавиши терминала доски как во вкладке VS Code. Сервер встраивает этот скрипт в страницу ttyd.
// Браузерный xterm.js сам их не переводит: Shift+Enter отправил бы сообщение, Cmd+стрелки не делали бы ничего.
(function () {
  const KEYS = {
    'shift+Enter': '\x1b\r',      // новая строка в Claude Code (в VS Code то же через keybindings.json)
    'meta+ArrowLeft': '\x01',     // в начало строки
    'meta+ArrowRight': '\x05',    // в конец строки
    'meta+Backspace': '\x15',     // стереть до начала строки
    'alt+ArrowLeft': '\x1bb',     // на слово назад
    'alt+ArrowRight': '\x1bf',    // на слово вперёд
    'alt+Backspace': '\x17',      // стереть слово
  };
  const combo = e => (e.metaKey ? 'meta+' : '') + (e.ctrlKey ? 'ctrl+' : '') + (e.altKey ? 'alt+' : '') + (e.shiftKey ? 'shift+' : '') + e.key;

  // Пробел+Tab (зажать пробел, нажать Tab) сворачивает панель доски. Чтобы Claude не получил
  // лишний пробел, пробел придерживаем: он уходит в терминал при отпускании, при следующей клавише
  // или при автоповторе. Если за это время нажат Tab, пробел и Tab глотаем и зовём доску.
  // Обычный Tab, без зажатого пробела, проходит в Claude как раньше.
  let spacePending = false;
  let chord = false;  // сочетание сработало, пробел ещё зажат: автоповтор пробела и Tab глотаем
  function flushSpace(term) {
    if (spacePending) { spacePending = false; term.input(' ', true); }
  }

  // Cmd+клик по файлу в выводе. Страница ttyd живёт на своём порту: файлы проверяет и открывает доска,
  // сюда её токен не попадает. Текст экрана уходит только родительской странице доски.
  const BOARD = location.origin;  // терминал проксируется доской под /tty — тот же origin, что у родительской страницы
  const EDGE = 4;        // столько колонок от правого края: Claude переносит текст с полями, tmux — без признака isWrapped
  const MAX_INDENT = 8;  // отступ продолжения в ответах Claude
  const MAX_ROWS = 4;    // сколько строк смотреть в каждую сторону от строки под мышью
  const CACHE_MS = 5000;
  const URL_RE = /\b(?!file:)[a-z][a-z0-9+.-]*:\/\/\S+/gi;  // это ссылки WebLinksAddon, их не трогаем
  const QUOTED_RE = /`([^`]+)`|"([^"]+)"|'([^']+)'|«([^»]+)»|“([^”]+)”/g;
  const WORD_RE = /(?:\\ |[\p{L}\p{M}\p{N}_.\/~+@%-])+/gu;
  const PLACE_RE = /^(?::(\d+)(?::(\d+))?|\((\d+)(?:,(\d+))?\))/;  // file:12:3 и file(12,3)
  const BARE = /^(Makefile|Dockerfile|LICENSE|Gemfile|Procfile|Rakefile|Brewfile)$/;
  const PATH_END = /[\p{L}\p{M}\p{N}_.\/~+@%-]/u;

  const pathLike = p => /[\p{L}\p{N}]/u.test(p) && !/^[\d.]+$/.test(p)
    && (p.includes('/') || /[^.]\.[\p{L}\p{N}_-]{1,12}$/u.test(p) || BARE.test(p));

  // Строка буфера: текст и колонка каждого символа (двойные символы занимают две, комбинирующие — ни одной)
  function readRow(buf, y) {
    const line = buf.getLine(y);
    if (!line) return null;
    const cell = buf.getNullCell();
    let text = '';
    const xs = [];
    for (let x = 0; x < line.length; x++) {
      line.getCell(x, cell);
      if (!cell.getWidth()) continue;
      const ch = cell.getChars() || ' ';
      text += ch;
      for (let i = 0; i < ch.length; i++) xs.push(x);
    }
    text = text.trimEnd();
    return { text, xs: xs.slice(0, text.length), wrapped: line.isWrapped };
  }
  // Чем склеить строку со следующей: '' — перенос внутри слова, ' ' — перенос по пробелу внутри кавычек, null — не склеивать
  function seam(term, a, b) {
    if (!a || !b || !a.text || !b.text.trim()) return null;
    if (b.wrapped) return '';
    if (b.text.search(/\S/) > MAX_INDENT) return null;
    const open = a.text.split('`').length % 2 === 0 || a.text.split('"').length % 2 === 0;
    if (open) return ' ';
    return a.xs[a.xs.length - 1] >= term.cols - EDGE && PATH_END.test(a.text.at(-1)) && PATH_END.test(b.text.trimStart()[0]) ? '' : null;
  }
  // Логическая строка вокруг y: текст, положение каждого символа на экране и начала строк экрана
  function logicalLine(term, y) {
    const buf = term.buffer.active;
    let top = y, bottom = y;
    while (y - top < MAX_ROWS && top > 0 && seam(term, readRow(buf, top - 1), readRow(buf, top)) !== null) top--;
    while (bottom - y < MAX_ROWS && seam(term, readRow(buf, bottom), readRow(buf, bottom + 1)) !== null) bottom++;
    let text = '', prev = null;
    const at = [], parts = [];
    for (let r = top; r <= bottom; r++) {
      const row = readRow(buf, r);
      if (!row) continue;
      if (r > top) {
        const glue = seam(term, prev, row);
        text += glue;
        for (let i = 0; i < glue.length; i++) at.push({ x: row.xs[0] + 1, y: r + 1 });
      }
      const from = r > top && !row.wrapped ? row.text.search(/\S/) : 0;
      parts.push({ start: text.length, end: text.length + row.text.length - from });
      text += row.text.slice(from);
      for (const x of row.xs.slice(from)) at.push({ x: x + 1, y: r + 1 });
      prev = row;
    }
    return { text, at, parts };
  }
  function place(text, end) {
    const m = PLACE_RE.exec(text.slice(end));
    if (!m) return { end };
    return { end: end + m[0].length, line: +(m[1] || m[3]), col: +(m[2] || m[4]) || undefined };
  }
  function scan(text, offset, out) {
    const clean = text.replace(URL_RE, m => ' '.repeat(m.length));  // длина та же: позиции не сдвигаются
    for (const m of clean.matchAll(QUOTED_RE)) {
      const inner = m[1] || m[2] || m[3] || m[4] || m[5];
      const [, path, l, c] = /^\s*(.*?)(?::(\d+)(?::(\d+))?)?\s*$/.exec(inner);
      const start = m.index + 1 + inner.search(/\S/);
      if (pathLike(path)) out.push({ path, line: +l || undefined, col: +c || undefined, start: offset + start, end: offset + start + inner.trim().length });
    }
    for (const m of clean.matchAll(WORD_RE)) {
      const word = m[0].replace(/\.+$/, '');  // точка в конце предложения
      const skip = word.startsWith('@') ? 1 : 0;  // @файл в запросе к Claude
      const path = word.slice(skip).replace(/\\ /g, ' ');
      if (!pathLike(path)) continue;
      const tail = word.length === m[0].length ? place(clean, m.index + word.length) : { end: m.index + word.length };
      out.push({ ...tail, path, start: offset + m.index + skip, end: offset + tail.end });
    }
  }

  let nextId = 0;
  const waiting = new Map(), known = new Map();
  addEventListener('message', e => {
    if (e.source !== window.parent || !e.data) return;
    if (e.data.type === 'dispatcher:pasted') {
      const done = pasting.get(e.data.id);
      if (done) done(e.data.text || '');
      return;
    }
    if (e.data.type !== 'dispatcher:located') return;
    const done = waiting.get(e.data.id);
    if (done) done(e.data.files);
  });

  // Картинки и файлы. Claude Code по Ctrl+V сам читает буфер macOS, но у скопированного в Finder файла
  // находит там только значок, а перетащенный файл браузер открывает новой вкладкой. Поэтому файл сохраняет
  // доска (из буфера или из перетаскивания) и вставляет его путь, как Terminal при перетаскивании:
  // по пути Claude прикрепляет саму картинку. upload — содержимое перетащенных файлов, без него — буфер.
  const pasting = new Map();
  const DROP_MAX = 11 * 1024 * 1024;  // в base64 это ещё на треть больше, а запрос к доске не больше 16 МБ
  function pasteFiles(upload) {
    return new Promise(done => {
      const id = ++nextId;
      const timer = setTimeout(() => finish(''), 60000);
      function finish(text) { clearTimeout(timer); pasting.delete(id); done(text); }
      pasting.set(id, finish);
      window.parent.postMessage({ type: 'dispatcher:paste', id, upload }, BOARD);
    });
  }
  const readData = file => new Promise((ok, fail) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result).replace(/^data:[^,]*,/, ''));
    r.onerror = () => fail(r.error);
    r.readAsDataURL(file);
  });
  async function pasteFromClipboard(term, fallback) {
    const text = await pasteFiles();
    if (text) term.paste(text);
    else if (fallback) term.input(fallback, true);
  }
  addEventListener('paste', e => {  // Cmd+V: текст вставляет xterm.js, файлы и картинки — доска
    const term = window.term, dt = e.clipboardData;
    if (!term || !dt || ![...dt.items].some(i => i.kind === 'file')) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    pasteFromClipboard(term);
  }, true);
  addEventListener('dragover', e => {
    if (!e.dataTransfer || !e.dataTransfer.types.includes('Files')) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
  }, true);
  addEventListener('drop', async e => {
    if (!e.dataTransfer || !e.dataTransfer.types.includes('Files')) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    const term = window.term, list = [...e.dataTransfer.files];
    if (!term || !list.length) return;
    if (list.reduce((n, f) => n + f.size, 0) > DROP_MAX) {
      window.parent.postMessage({ type: 'dispatcher:toast', text: 'Файлы больше 11 МБ, перетащить нельзя' }, BOARD);
      return;
    }
    try {
      const upload = await Promise.all(list.map(async f => ({ name: f.name, data: await readData(f) })));
      const text = await pasteFiles(upload);
      if (text) { term.focus(); term.paste(text); }
    } catch (err) {
      window.parent.postMessage({ type: 'dispatcher:toast', text: 'Не удалось прочитать файл' }, BOARD);
    }
  }, true);
  function ask(paths) {
    return new Promise(done => {
      const id = ++nextId;
      const timer = setTimeout(() => finish({}), 4000);  // без ответа xterm.js перестал бы проверять ссылки
      function finish(files) { clearTimeout(timer); waiting.delete(id); done(files); }
      waiting.set(id, finish);
      window.parent.postMessage({ type: 'dispatcher:locate', id, paths }, BOARD);
    });
  }
  async function located(paths) {
    const now = Date.now();
    const fresh = paths.filter(p => !(known.get(p)?.until > now));
    if (fresh.length) {
      const files = await ask(fresh);
      for (const p of Object.keys(files)) known.set(p, { until: now + CACHE_MS, file: files[p] });
    }
    return p => known.get(p)?.file;
  }

  // Cmd+клик (Ctrl+клик не на маке) — открыть в редакторе доски, с Shift — показать в Finder / Проводнике
  const MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
  const MOD = MAC ? 'Meta' : 'Control';
  const modOf = e => MAC ? e.metaKey : e.ctrlKey;
  let cmd = false, hovered = null;
  function setCmd(on) {
    cmd = on;
    if (!hovered) return;
    hovered.decorations.underline = on;
    hovered.decorations.pointerCursor = on;
  }
  addEventListener('mousemove', e => { if (modOf(e) !== cmd) setCmd(modOf(e)); }, true);  // клавишу не увидим, если фокус на доске
  addEventListener('keydown', e => { if (e.key === MOD) setCmd(true); }, true);
  addEventListener('keyup', e => { if (e.key === MOD) setCmd(false); }, true);
  addEventListener('blur', () => setCmd(false));

  function fileLink(tok, range) {
    const link = {
      range,
      text: tok.path,
      decorations: { get underline() { return cmd; }, get pointerCursor() { return cmd; } },
      // xterm.js ставит следилку за decorations сразу после hover: менять их можно только после неё
      hover() { hovered = link; setTimeout(() => { if (hovered === link) setCmd(cmd); }); },
      leave() { if (hovered === link) hovered = null; },
      activate(e) {  // без Cmd клик остаётся обычным кликом терминала
        if (!modOf(e)) return;
        if (e.shiftKey) window.parent.postMessage({ type: 'dispatcher:reveal-link', text: tok.path }, BOARD);
        else window.parent.postMessage({ type: 'dispatcher:open-link', text: tok.path, line: tok.line, col: tok.col }, BOARD);
      },
    };
    return link;
  }
  function linkFiles(term) {
    term.registerLinkProvider({
      async provideLinks(y, callback) {
        const { text, at, parts } = logicalLine(term, y - 1);
        const toks = [];
        scan(text, 0, toks);  // сначала путь целиком, потом куски по строкам экрана: вдруг это два разных слова
        if (parts.length > 1) for (const p of parts) scan(text.slice(p.start, p.end), p.start, toks);
        const near = toks.filter(t => at[t.start].y <= y && at[t.end - 1].y >= y);
        if (!near.length) return callback(undefined);
        const fileOf = await located([...new Set(near.map(t => t.path))]);
        const links = [], taken = [];
        for (const t of near) {
          const file = fileOf(t.path);
          if (!file || file.status === 'missing' || taken.some(o => t.start < o.end && o.start < t.end)) continue;
          taken.push(t);
          links.push(fileLink(t, { start: at[t.start], end: at[t.end - 1] }));
        }
        callback(links.length ? links : undefined);
      },
    });
  }

  // ─── Мобильный ввод (iPhone/Safari) ───────────────────────────────────────
  // В терминал на телефоне печатают в скрытый textarea xterm — и там всё ломается:
  // предиктивный ввод iOS вставляет только первую букву, Enter сразу отправляет
  // (многострочное не набрать), поле не растёт, а буфер не листается пальцем.
  // Решение: отдельное поле (обычный textarea — предиктив, перенос строки, рост и
  // скролл работают нативно) + кнопка «Отправить», а буфер листаем сами scrollLines.
  const isTouch = matchMedia('(pointer: coarse)').matches;
  const ROW_FALLBACK = 18;

  function mobileScroll(term) {  // жест по терминалу листает историю — нативно xterm на iOS не листает
    if (term.__mScroll) return;
    term.__mScroll = true;
    const el = term.element;
    if (!el) return;
    let y = null, tgt = null, acc = 0;
    el.addEventListener('touchstart', e => { if (e.touches.length === 1) { y = e.touches[0].clientY; tgt = e.target; acc = 0; } }, { passive: true });
    el.addEventListener('touchmove', e => {
      if (y === null || e.touches.length !== 1) return;
      e.preventDefault();  // перехватываем жест у xterm/страницы
      const t = window.term; if (!t) return;
      const ny = e.touches[0].clientY, dy = y - ny; y = ny;  // dy>0: палец вверх → к новым строкам (вниз)
      const rowH = el.clientHeight / t.rows || ROW_FALLBACK;
      // Claude Code — полноэкранный TUI на альтернативном буфере: своего scrollback у него нет,
      // scrollLines там впустую. Как десктопная мышь, шлём колесо — xterm форвардит его в приложение,
      // и Claude листает переписку. На обычном буфере (shell) листаем scrollback xterm сами.
      const alt = !!(t.buffer && t.buffer.active && t.buffer.active.type === 'alternate');
      if (alt) {
        acc += dy;
        while (Math.abs(acc) >= rowH) {
          const s = acc < 0 ? -1 : 1;
          (tgt || el).dispatchEvent(new WheelEvent('wheel', { deltaY: s * rowH, deltaMode: 0, bubbles: true, cancelable: true }));
          acc -= s * rowH;
        }
      } else {
        acc += dy / rowH;
        const n = acc > 0 ? Math.floor(acc) : Math.ceil(acc);
        if (n) { t.scrollLines(n); acc -= n; }
      }
    }, { passive: false });
    el.addEventListener('touchend', () => { y = null; }, { passive: true });
    el.addEventListener('touchcancel', () => { y = null; }, { passive: true });
  }

  let composer = null;
  function ensureComposer() {  // одно поле на страницу; отправляет в текущий window.term
    if (composer) return composer;
    const style = document.createElement('style');
    style.textContent = `
      /* safe-area здесь не нужна: терминал встроен в панель доски, которая сама отступает от выреза и индикатора
         (иначе в iOS-PWA нижний отступ считался дважды — лишняя тёмная полоса) */
      #m-composer{position:fixed;left:0;right:0;bottom:0;z-index:2147483647;display:flex;gap:8px;
        align-items:flex-end;box-sizing:border-box;background:#181818;border-top:1px solid #333;
        padding:8px}
      #m-composer textarea{flex:1;min-width:0;height:40px;margin:0;resize:none;box-sizing:border-box;
        font:16px/22px -apple-system,system-ui,sans-serif;color:#eee;background:#1e1e1e;
        border:1px solid #3a3a3a;border-radius:10px;padding:8px 11px;
        max-height:40vh;overflow-y:auto;-webkit-overflow-scrolling:touch}
      #m-composer .m-btn{flex:0 0 auto;display:flex;align-items:center;justify-content:center;
        width:40px;height:40px;padding:0;border:0;border-radius:10px;cursor:pointer;
        font:400 20px/1 -apple-system,system-ui,sans-serif}
      #m-composer .m-clip,#m-composer .m-ret{background:#2a2a2a;color:#ccc}
      #m-composer .m-send{background:#2f6fed;color:#fff}
      #m-composer .m-send svg{width:20px;height:20px}
      #m-composer .m-btn:active{opacity:.7}`;
    document.head.appendChild(style);
    const ONE = 40;  // высота поля в одну строку (22 line-height + 16 padding + 2 border) — пусто ровно одна строка, не две
    const bar = document.createElement('div');
    bar.id = 'm-composer';
    const clip = document.createElement('button');
    clip.type = 'button'; clip.className = 'm-btn m-clip'; clip.textContent = '📎'; clip.title = 'Приложить фото или файл';
    const ta = document.createElement('textarea');
    ta.rows = 1;
    ta.placeholder = 'Сообщение…';
    ta.setAttribute('autocapitalize', 'sentences');
    ta.setAttribute('autocorrect', 'on');
    ta.setAttribute('enterkeyhint', 'enter');
    const ret = document.createElement('button');  // голый Enter в терминал: оживить ждущий Claude Code, подтвердить вопрос
    ret.type = 'button'; ret.className = 'm-btn m-ret'; ret.textContent = '⏎'; ret.title = 'Нажать Enter в терминале';
    const send = document.createElement('button');  // отправить набранное (с путями файлов) + Enter
    send.type = 'button'; send.className = 'm-btn m-send'; send.title = 'Отправить';
    send.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M5 12l7-7 7 7"/></svg>';
    const file = document.createElement('input');
    file.type = 'file'; file.accept = 'image/*,*/*'; file.multiple = true; file.style.display = 'none';
    bar.appendChild(clip); bar.appendChild(ta); bar.appendChild(ret); bar.appendChild(send); bar.appendChild(file);
    document.body.appendChild(bar);
    composer = { bar, ta, send };

    function fitTerminal() {  // ужимаем контейнер ttyd на высоту поля — его ResizeObserver сам сделает fit
      const c = document.getElementById('terminal-container');
      if (c) c.style.height = 'calc(100% - ' + bar.offsetHeight + 'px)';
    }
    function grow() {  // поле растёт под текст, после 40vh — внутренний скролл; пусто — ровно одна строка
      ta.style.height = 'auto';
      // border-box: нужная высота = scrollHeight (контент+паддинги) + рамки (2px); пусто — фикс. одна строка
      ta.style.height = (ta.value ? Math.min(ta.scrollHeight + 2, Math.round(innerHeight * 0.4)) : ONE) + 'px';
      fitTerminal();
    }
    function insert(text) {  // путь к приложенному файлу — в поле, у курсора, отдельным словом
      const s = ta.selectionStart, e = ta.selectionEnd, v = ta.value;
      const pre = v.slice(0, s), post = v.slice(e);
      const a = pre && !/\s$/.test(pre) ? ' ' : '', b = post && !/^\s/.test(post) ? ' ' : '';
      ta.value = pre + a + text + b + post;
      const pos = (pre + a + text).length;
      ta.selectionStart = ta.selectionEnd = pos;
      grow(); ta.focus();
    }
    async function attach() {
      const list = [...file.files]; file.value = '';
      if (!list.length) return;
      if (list.reduce((n, f) => n + f.size, 0) > DROP_MAX) {
        window.parent.postMessage({ type: 'dispatcher:toast', text: 'Файлы больше 11 МБ, приложить нельзя' }, BOARD);
        return;
      }
      try {
        const upload = await Promise.all(list.map(async f => ({ name: f.name, data: await readData(f) })));
        const text = await pasteFiles(upload);  // доска сохраняет файлы и возвращает путь (как при перетаскивании)
        if (text) insert(text);
        else window.parent.postMessage({ type: 'dispatcher:toast', text: 'Не удалось приложить файл' }, BOARD);
      } catch (err) {
        window.parent.postMessage({ type: 'dispatcher:toast', text: 'Не удалось прочитать файл' }, BOARD);
      }
    }
    function sendMsg() {
      const t = window.term;
      if (!t) return;
      const v = ta.value;
      if (v) { t.paste(v); setTimeout(() => t.input('\r', true), 40); }  // весь блок bracketed-paste'ом (с путями файлов), затем Enter = отправка
      else { t.input('\r', true); }                                      // пустое поле → просто Enter (подтвердить вопрос агента)
      ta.value = '';
      grow();
    }
    function pressEnter() { const t = window.term; if (t) t.input('\r', true); }  // голый Enter, поле не трогаем
    ta.addEventListener('input', grow);
    clip.addEventListener('click', e => { e.preventDefault(); file.click(); });  // открываем выбор файла как пользовательский жест (без preventDefault на pointerdown, иначе iOS может не дать диалог)
    file.addEventListener('change', attach);
    ret.addEventListener('pointerdown', e => e.preventDefault());  // не забирает фокус у поля — клавиатура не прячется
    ret.addEventListener('click', e => { e.preventDefault(); pressEnter(); });
    send.addEventListener('pointerdown', e => e.preventDefault());
    send.addEventListener('click', e => { e.preventDefault(); sendMsg(); });
    ta.addEventListener('keydown', e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); sendMsg(); } });  // железная клава: Cmd/Ctrl+Enter — отправить

    const vv = window.visualViewport;  // держим поле над экранной клавиатурой
    if (vv) {
      const place = () => {
        const gap = Math.max(0, innerHeight - vv.height - vv.offsetTop);
        bar.style.transform = gap ? `translateY(-${gap}px)` : '';
        bar.style.paddingBottom = gap ? '8px' : '';  // клавиатура открыта → без safe-area, иначе лишняя пустая полоса под полем
      };
      vv.addEventListener('resize', place);
      vv.addEventListener('scroll', place);
      place();
    }
    grow();
    return composer;
  }

  function mobileInput(term) {
    if (!isTouch) return;
    mobileScroll(term);
    if (term.textarea) term.textarea.setAttribute('inputmode', 'none');  // тап по терминалу не поднимает кривую клавиатуру xterm
    ensureComposer();
  }

  function hook(term) {
    if (term.__dispatcherKeys) return;
    term.__dispatcherKeys = true;
    linkFiles(term);
    mobileInput(term);
    term.textarea && term.textarea.addEventListener('blur', () => { flushSpace(term); chord = false; });
    term.attachCustomKeyEventHandler(e => {
      if (e.key === ' ' && combo(e) === ' ') {
        if (chord) { if (e.type === 'keyup') chord = false; return false; }
        if (e.type === 'keydown') {
          e.preventDefault();
          if (e.repeat) { flushSpace(term); term.input(' ', true); } else { flushSpace(term); spacePending = true; }
        } else if (e.type === 'keyup') flushSpace(term);
        return false;
      }
      if (e.key === 'Tab' && (spacePending || chord)) {
        if (e.type === 'keydown') {
          e.preventDefault();
          if (spacePending) window.parent.postMessage('dispatcher:toggle-panel', '*');
          spacePending = false;
          chord = true;
        }
        return false;
      }
      if (e.type === 'keydown' && !['Shift', 'Meta', 'Control', 'Alt'].includes(e.key)) flushSpace(term);
      if (combo(e) === 'ctrl+v' || combo(e) === 'ctrl+м') {  // Ctrl+V: файл или картинку из буфера вставит доска
        if (e.type === 'keydown') { e.preventDefault(); pasteFromClipboard(term, '\x16'); }
        return false;
      }
      const seq = KEYS[combo(e)];
      if (seq === undefined) return true;
      if (e.type === 'keydown') { e.preventDefault(); term.input(seq, true); }
      return false;  // keypress и keyup этих сочетаний xterm.js тоже не отдаём
    });
  }
  // Размер шрифта терминала выбирают на доске (кнопка «Aa»); он хранится в localStorage — origin у доски и терминала
  // один (/tty проксирует доска). ttyd ставит fontSize из своих настроек (-t fontSize=13) при каждом подключении,
  // поэтому выбранный размер сверяем постоянно, а не один раз. term.fit() пересчитывает строки/столбцы и шлёт их в tmux.
  const FONT_KEY = 'termFont', FONT_MIN = 8, FONT_MAX = 24;
  const readFont = () => { let v = 0; try { v = +localStorage.getItem(FONT_KEY); } catch (e) {} return v >= FONT_MIN && v <= FONT_MAX ? v : 0; };
  let wantFont = readFont();
  function applyFont() {
    const t = window.term;
    if (!wantFont || !t || !t.options || t.options.fontSize === wantFont) return;
    t.options.fontSize = wantFont;
    try { if (t.fit) t.fit(); } catch (e) {}
  }
  window.dispatcherFont = n => { if (n >= FONT_MIN && n <= FONT_MAX) { wantFont = n; applyFont(); } };  // доска зовёт напрямую
  addEventListener('storage', e => { if (e.key === FONT_KEY || e.key === null) { wantFont = readFont() || 13; applyFont(); } });
  // window.term ttyd создаёт после подключения и заново при переподключении
  setInterval(() => {
    if (window.term && window.term.attachCustomKeyEventHandler) hook(window.term);
    applyFont();
  }, 200);
})();
