// Файловый редактор в правой панели доски: дерево, вкладки, Monaco, просмотр Markdown.
// Грузится после основного скрипта и пользуется его toast, esc, openDlg, setPanel, sessions, selected.
const MONACO = 'https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min';
const LIBS = [
  ['https://cdn.jsdelivr.net/npm/marked@15.0.12/marked.min.js', 'sha384-948ahk4ZmxYVYOc+rxN1H2gM1EJ2Duhp7uHtZ4WSLkV4Vtx5MUqnV+l7u9B+jFv+'],
  ['https://cdn.jsdelivr.net/npm/dompurify@3.2.6/dist/purify.min.js', 'sha384-JEyTNhjM6R1ElGoJns4U2Ln4ofPcqzSsynQkmEc/KGy6336qAZl70tDLufbkla+3'],
  [MONACO + '/vs/loader.js', 'sha384-pHG02SG8pId94Np3AbPmBEJ1yPqaH0IkJGLSNGXYmuGhkazT8Lr/57WYpbkGjJtu'],  // последним: его define перехватил бы marked и DOMPurify
];
const POLL_MS = 3000, TREE_POLL_MS = 5000, TREE_WIDE = 640;

const $ = id => document.getElementById(id);
const bodyEl = $('panel-body'), filesEl = $('files'), treeEl = $('fe-tree'), searchEl = $('fe-search'), rootSel = $('fe-root-sel');
const upBtn = $('fe-up'), tabsEl = $('fe-tabs'), barEl = $('fe-bar'), pathEl = $('fe-path'), modesEl = $('fe-modes'), saveBtn = $('fe-save');
const sideEl = $('fe-side'), treeBtn = $('fe-tree-toggle'), filesBtn = $('files-toggle'), splitBar = $('split-bar');
const bannerEl = $('fe-banner'), editorEl = $('fe-editor'), diffEl = $('fe-diff'), previewEl = $('fe-preview'), msgEl = $('fe-msg'), noteEl = $('fe-note');

let filesOn = false;     // файлы показаны над терминалом
let ed = null, diffEd = null;
let tabs = [], activeTab = null;
let root = null, rootParent = null, wantRoot = null, rootsLoaded = false;
let dirs = new Map(), expanded = new Set();
let mdMode = 'edit';

const isMd = t => /\.(md|markdown|mdx)$/i.test(t.path);
const isDirty = t => !!t.model && t.model.getAlternativeVersionId() !== t.savedVer;
const remember = (key, value) => { try { localStorage.setItem(key, value); } catch (e) {} };
const recall = key => { try { return localStorage.getItem(key); } catch (e) { return null; } };
let treePref = recall('feTree');  // пока дерево не трогали, оно открыто только в широкой панели

async function fsApi(route, data, blob = false) {
  const r = await fetch('/api/fs/' + route, {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Board-Token': FS_TOKEN }, body: JSON.stringify(data),
  });
  if (r.ok) return blob ? r.blob() : r.json();
  const j = await r.json().catch(() => ({}));
  throw Object.assign(new Error(j.error || 'ошибка сервера'), { status: r.status, data: j });
}

function loadScript([src, integrity]) {
  return new Promise((ok, fail) => {
    const s = document.createElement('script');
    Object.assign(s, { src, integrity, crossOrigin: 'anonymous', onload: ok, onerror: () => fail(new Error('не загрузился ' + src)) });
    document.head.append(s);
  });
}

// Monaco тяжёлый: грузим при первом открытии файла, доска без него открывается как раньше
let monacoReady = null;
function loadMonaco() {
  return monacoReady ||= (async () => {
    for (const lib of LIBS) await loadScript(lib);
    // Воркер с чужого домена нельзя запустить напрямую, поэтому маленький посредник на месте
    window.MonacoEnvironment = {
      getWorkerUrl: () => URL.createObjectURL(new Blob([
        `self.MonacoEnvironment = { baseUrl: '${MONACO}/' }; importScripts('${MONACO}/vs/base/worker/workerMain.js');`,
      ], { type: 'text/javascript' })),
    };
    require.config({ paths: { vs: MONACO + '/vs' } });
    await new Promise((ok, fail) => require(['vs/editor/editor.main'], ok, fail));
    // В открытом файле нет остального проекта: ошибки «модуль не найден» были бы шумом
    const quiet = { noSemanticValidation: true };
    monaco.languages.typescript.typescriptDefaults.setDiagnosticsOptions(quiet);
    monaco.languages.typescript.javascriptDefaults.setDiagnosticsOptions(quiet);
    const options = { automaticLayout: true, minimap: { enabled: false }, fontSize: 13, scrollBeyondLastLine: false, fixedOverflowWidgets: true,
      unicodeHighlight: { ambiguousCharacters: false } };  // иначе кириллица подсвечивается как «похожая на латиницу»
    ed = monaco.editor.create(editorEl, options);
    ed.onDidScrollChange(syncPreview);
    diffEd = monaco.editor.createDiffEditor(diffEl, { ...options, renderSideBySide: true, originalEditable: false });
    applyTheme();
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyTheme);
  })().catch(e => { monacoReady = null; throw e; });
}
function applyTheme() {
  const forced = document.documentElement.dataset.theme;
  const dark = forced ? forced === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  monaco.editor.setTheme(dark ? 'vs-dark' : 'vs');
}

// Дерево
async function loadDir(path) {
  const r = await fsApi('list', { path });
  dirs.set(r.path, r.items);
  return r;
}
async function setRoot(path, silent = false) {
  if (path === root) return;
  let r;
  try { r = await fsApi('list', { path }); }
  catch (e) {
    if (!silent) toast('Папка недоступна: ' + e.message);
    noteEl.textContent = 'Папка сессии вне разрешённых, выбери корень в списке.';
    noteEl.hidden = !silent;
    return;
  }
  noteEl.hidden = true;
  root = r.path;
  rootParent = r.parent;
  dirs = new Map([[r.path, r.items]]);
  expanded = new Set();
  remember('feRoot', root);
  showRoot();
  searchEl.value = '';
  renderTree();
}
function showRoot() {
  upBtn.disabled = !rootParent;
  if (root && ![...rootSel.options].some(o => o.value === root)) rootSel.add(new Option(root.split('/').pop(), root));
  rootSel.value = root || '';
}
function treeRows(path, depth) {
  return (dirs.get(path) || []).map(it => {
    const open = it.dir && expanded.has(it.path);
    return `<div class="fe-line"><button class="fe-row${activeTab && activeTab.path === it.path ? ' current' : ''}" role="treeitem" data-path="${esc(it.path)}"${it.dir ? ' data-dir="1"' : ''} style="padding-left:${8 + depth * 12}px" title="${esc(it.name)}"><span class="fe-chev">${it.dir ? (open ? '▾' : '▸') : ''}</span><span class="fe-name">${esc(it.name)}</span></button>${it.dir ? `<button class="fe-home" data-root="${esc(it.path)}" title="Сделать корнем" aria-label="Сделать корнем ${esc(it.name)}">⌂</button>` : ''}</div>${open ? treeRows(it.path, depth + 1) : ''}`;
  }).join('');
}
// Без открытых файлов дерево показано всегда: иначе нечем выбрать файл
const treeShown = () => !tabs.length || (treePref ? treePref === '1' : bodyEl.clientWidth >= TREE_WIDE);
function showTree() {
  const on = treeShown();
  sideEl.hidden = !on;
  treeBtn.setAttribute('aria-pressed', on);
  treeBtn.disabled = !tabs.length;
}
treeBtn.addEventListener('click', () => {
  treeBtn.blur();
  treePref = treeShown() ? '0' : '1';
  remember('feTree', treePref);
  showTree();
});
new ResizeObserver(showTree).observe(bodyEl);
function renderTree() {
  if (searchEl.value.trim()) return;
  treeEl.innerHTML = treeRows(root, 0) || '<div class="fe-empty">Пусто</div>';
}
async function refreshTree() {
  if (!root || searchEl.value.trim()) return;
  const before = JSON.stringify([...dirs]);
  for (const p of [root, ...expanded]) {
    try { await loadDir(p); }
    catch (e) { expanded.delete(p); dirs.delete(p); }
  }
  if (JSON.stringify([...dirs]) !== before) renderTree();
}
treeEl.addEventListener('click', async e => {
  const home = e.target.closest('.fe-home');
  if (home) { home.blur(); setRoot(home.dataset.root); return; }
  const row = e.target.closest('.fe-row');
  if (!row) return;
  row.blur();  // иначе пробел нажал бы кнопку, а не открыл диктовку
  const path = row.dataset.path;
  if (row.dataset.search && row.dataset.dir) { setRoot(path); return; }
  if (!row.dataset.dir) { openFile(path); return; }
  if (expanded.delete(path)) { renderTree(); return; }
  try { await loadDir(path); expanded.add(path); renderTree(); }
  catch (err) { toast('Папка недоступна: ' + err.message); }
});
upBtn.addEventListener('click', () => { upBtn.blur(); if (rootParent) setRoot(rootParent); });
rootSel.addEventListener('change', () => { rootSel.blur(); setRoot(rootSel.value); });
$('fe-refresh').addEventListener('click', e => { e.currentTarget.blur(); refreshTree(); });

let searchTimer = 0, searchRun = 0;
searchEl.addEventListener('input', () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(runSearch, 200);
});
searchEl.addEventListener('keydown', e => { if (e.key === 'Escape') { searchEl.value = ''; runSearch(); searchEl.blur(); } });
async function runSearch() {
  const q = searchEl.value.trim(), run = ++searchRun;
  if (!q) { renderTree(); return; }
  let r;
  try { r = await fsApi('search', { path: root, q }); }
  catch (e) { toast('Поиск не удался: ' + e.message); return; }
  if (run !== searchRun) return;
  treeEl.innerHTML = r.items.map(it => `<div class="fe-line"><button class="fe-row" role="treeitem" data-search="1" data-path="${esc(it.path)}"${it.dir ? ' data-dir="1"' : ''} title="${esc(it.rel)}"><span class="fe-name">${esc(it.name)}${it.dir ? '/' : ''}<span class="fe-rel">${esc(it.rel)}</span></span></button></div>`).join('')
    + (r.items.length ? '' : '<div class="fe-empty">Ничего не нашлось</div>')
    + (r.truncated ? '<div class="fe-empty">Показана только часть, уточни запрос</div>' : '');
}

// Вкладки
function rememberTabs() {
  remember('feTabs', JSON.stringify({ paths: tabs.map(t => t.path), active: activeTab && activeTab.path }));
}
function tabLabel(t) {
  if (tabs.filter(o => o.name === t.name).length < 2) return esc(t.name);
  return `${esc(t.name)}<span class="fe-tab-dir">${esc(t.path.split('/').slice(-2, -1)[0])}</span>`;  // одноимённые различаем по папке
}
function renderTabs() {
  tabsEl.innerHTML = tabs.map(t => {
    const mark = t.conflict || t.deleted ? '<span class="fe-tab-warn" title="Файл изменён на диске">!</span>' : '';
    return `<div class="fe-tab${t === activeTab ? ' active' : ''}${isDirty(t) ? ' dirty' : ''}" role="tab" aria-selected="${t === activeTab}" data-path="${esc(t.path)}" title="${esc(t.path)}">${mark}<span class="fe-tab-name">${tabLabel(t)}</span><button class="fe-tab-x" title="Закрыть (Option+W)" aria-label="Закрыть ${esc(t.name)}"></button></div>`;
  }).join('');
  const t = tabsEl.querySelector('.active');
  if (t) t.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  showTree();
}
tabsEl.addEventListener('click', e => {
  const el = e.target.closest('.fe-tab');
  if (!el) return;
  const t = tabs.find(x => x.path === el.dataset.path);
  if (e.target.closest('.fe-tab-x')) askClose(t);
  else activate(t);
});
tabsEl.addEventListener('mousedown', e => { if (e.button === 1) e.preventDefault(); });  // без автопрокрутки средней кнопкой
tabsEl.addEventListener('auxclick', e => {
  const el = e.button === 1 && e.target.closest('.fe-tab');
  if (el) { e.preventDefault(); askClose(tabs.find(x => x.path === el.dataset.path)); }
});

async function openFile(path, quiet = false) {
  const open = tabs.find(t => t.path === path);
  if (open) { activate(open); return open; }
  let r;
  try {
    r = await fsApi('read', { path });
    if (r.kind === 'text') await loadMonaco();
  } catch (e) {
    if (!quiet) toast('Не открылся: ' + e.message);
    return;
  }
  const same = tabs.find(t => t.path === r.path);  // открыли через симлинк, или два клика подряд
  if (same) { activate(same); return same; }
  const t = { path: r.path, name: r.name, kind: r.kind, readonly: r.readonly, truncated: r.truncated, size: r.size, hash: r.hash, mtime: r.mtime_ns,
              mode: mdMode, images: new Map(), conflict: null, deleted: false, diff: false, saving: false };
  if (r.kind === 'text') {
    t.model = monaco.editor.createModel(r.text, undefined, monaco.Uri.file(r.path));
    if (/(^|\/)\.env(\.[^/]*)?$/.test(r.path)) monaco.editor.setModelLanguage(t.model, 'ini');
    t.savedVer = t.model.getAlternativeVersionId();
    t.model.onDidChangeContent(() => onEdit(t));
  }
  tabs.push(t);
  activate(t);
  return t;
}
function onEdit(t) {
  const el = tabsEl.querySelector(`[data-path="${CSS.escape(t.path)}"]`);
  if (el) el.classList.toggle('dirty', isDirty(t));
  if (t === activeTab) { saveBtn.disabled = !isDirty(t) && !t.deleted; schedulePreview(); }
}
function activate(t) {
  if (activeTab && activeTab.kind === 'text' && ed && ed.getModel() === activeTab.model) activeTab.view = ed.saveViewState();
  activeTab = t;
  renderTabs();
  showActive();
  renderTree();
  rememberTabs();
}
function askClose(t) {
  if (!isDirty(t)) { closeTab(t); return; }
  openDlg('Закрыть без сохранения?', `<div class="dlg-label">${esc(t.name)}</div><div>Несохранённые правки пропадут.</div>`, 'Закрыть', true, () => closeTab(t));
}
function closeTab(t) {
  const i = tabs.indexOf(t);
  if (i < 0) return;
  tabs.splice(i, 1);
  if (t === activeTab) {
    activeTab = null;
    if (ed) ed.setModel(null);
  }
  if (t.diff) diffEd.setModel(null);
  if (t.model) t.model.dispose();
  if (t.diskModel) t.diskModel.dispose();
  t.images.forEach(url => URL.revokeObjectURL(url));
  if (t.imageUrl) URL.revokeObjectURL(t.imageUrl);
  if (!activeTab && tabs.length) { activate(tabs[Math.min(i, tabs.length - 1)]); return; }
  renderTabs();
  showActive();
  renderTree();
  rememberTabs();
  if (!tabs.length) setView(false);  // все файлы закрыты: терминал снова на всю панель
}
function cycleTab(step) {
  if (tabs.length < 2) return;
  activate(tabs[(tabs.indexOf(activeTab) + step + tabs.length) % tabs.length]);
}

// Что показано справа от дерева
function showActive() {
  const t = activeTab, text = t && t.kind === 'text';
  barEl.hidden = !t;
  const mode = text && isMd(t) ? t.mode : 'edit';
  editorEl.hidden = !text || t.diff || mode === 'view';
  diffEl.hidden = !text || !t.diff;
  previewEl.hidden = !text || t.diff || mode === 'edit';
  msgEl.hidden = !!text;
  filesEl.classList.toggle('side', !!text && !t.diff && mode === 'side');
  modesEl.hidden = !text || !isMd(t) || t.diff;
  modesEl.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b.dataset.mode === mode));
  if (!t) { msgEl.textContent = 'Выбери файл в дереве слева.'; bannerEl.hidden = true; return; }
  pathEl.textContent = root && t.path.startsWith(root + '/') ? t.path.slice(root.length + 1) : t.path;
  pathEl.title = t.path;
  saveBtn.hidden = t.readonly;
  saveBtn.disabled = !isDirty(t) && !t.deleted;
  showBanner();
  if (text) {
    if (ed.getModel() !== t.model) {
      ed.setModel(t.model);
      if (t.view) ed.restoreViewState(t.view);
    }
    ed.updateOptions({ readOnly: t.readonly, wordWrap: isMd(t) ? 'on' : 'off' });
    if (t.diff) showDiff(t);
    if (mode !== 'edit') renderPreview(t);
  } else if (t.kind === 'image') showImage(t);
  else msgEl.textContent = `Бинарный файл, ${Math.ceil(t.size / 1024)} КБ. Открыть можно только в своей программе.`;
}
async function showImage(t) {
  if (!t.imageUrl) {
    try { t.imageUrl = URL.createObjectURL(await fsApi('raw', { path: t.path }, true)); }
    catch (e) { if (t === activeTab) msgEl.textContent = 'Картинка не открылась: ' + e.message; return; }
  }
  if (t !== activeTab) return;
  const img = new Image();
  img.src = t.imageUrl;
  img.alt = t.name;
  msgEl.replaceChildren(img);
}

function showBanner() {
  const t = activeTab, big = t.truncated ? 'Только чтение: файл больше 2 МБ, показано его начало.' : '';
  const text = t.deleted ? 'Файл удалён на диске.' : t.conflict ? 'Файл изменён на диске, а здесь есть несохранённые правки.' : big;
  bannerEl.hidden = !text;
  bannerEl.classList.toggle('warn', !!(t.deleted || t.conflict));
  if (!text) return;
  bannerEl.innerHTML = `<span>${esc(text)}</span>`
    + (t.conflict ? `<button class="btn" data-act="reload">Перезагрузить</button><button class="btn" data-act="overwrite">Перезаписать</button><button class="btn" data-act="diff" aria-pressed="${t.diff}">${t.diff ? 'Скрыть сравнение' : 'Сравнить'}</button>` : '')
    + (t.deleted ? '<button class="btn" data-act="overwrite">Сохранить заново</button><button class="btn" data-act="close">Закрыть вкладку</button>' : '');
}
bannerEl.addEventListener('click', e => {
  const act = e.target.dataset.act, t = activeTab;
  if (!act || !t) return;
  e.target.blur();
  if (act === 'reload') replaceText(t, t.conflict);
  else if (act === 'overwrite') save(t, true);
  else if (act === 'close') closeTab(t);
  else { t.diff = !t.diff; showActive(); }
});
function showDiff(t) {
  // Слева версия с диска, справа своя: править можно прямо в сравнении, это та же вкладка
  if (t.diskModel) t.diskModel.setValue(t.conflict.text);
  else t.diskModel = monaco.editor.createModel(t.conflict.text, t.model.getLanguageId());
  diffEd.setModel({ original: t.diskModel, modified: t.model });
}
function endDiff(t) {
  if (!t.diff) return;
  t.diff = false;
  diffEd.setModel(null);
}

// Подменить текст вкладки версией с диска. Правкой, а не setValue: Cmd+Z остаётся, курсор на месте
function replaceText(t, r) {
  endDiff(t);
  const visible = t === activeTab && ed.getModel() === t.model;
  const view = visible ? ed.saveViewState() : null;
  t.model.pushEditOperations([], [{ range: t.model.getFullModelRange(), text: r.text }], () => null);
  if (view) ed.restoreViewState(view);
  Object.assign(t, { savedVer: t.model.getAlternativeVersionId(), hash: r.hash, mtime: r.mtime_ns, size: r.size, conflict: null, deleted: false });
  renderTabs();
  if (t === activeTab) showActive();
}
function applyDisk(t, r) {
  t.mtime = r.mtime_ns;
  t.deleted = false;
  if (r.kind !== 'text') return;
  if (r.hash === t.hash) t.conflict = null;
  else if (!isDirty(t)) { replaceText(t, r); return; }
  else if (t.model.getValue() === r.text) Object.assign(t, { hash: r.hash, savedVer: t.model.getAlternativeVersionId(), conflict: null });
  else t.conflict = r;
  if (!t.conflict) endDiff(t);
  renderTabs();
  if (t === activeTab) showActive();
}
async function checkDisk() {
  const open = tabs.filter(t => t.kind === 'text');
  if (!open.length || document.hidden) return;
  let files;
  try { ({ files } = await fsApi('stat', { paths: open.map(t => t.path) })); } catch (e) { return; }
  for (const t of open) {
    const v = files[t.path];
    if (t.saving || !tabs.includes(t)) continue;
    if (t.conflict && !isDirty(t)) replaceText(t, t.conflict);  // правки откатили: спорить больше не о чем
    if (v === null) {
      if (!t.deleted) { t.deleted = true; renderTabs(); if (t === activeTab) showActive(); }
      continue;
    }
    if (v.mtime_ns === t.mtime && !t.deleted) continue;
    try {
      const r = await fsApi('read', { path: t.path });
      if (!t.saving && tabs.includes(t)) applyDisk(t, r);
    } catch (e) { /* файл только что исчез: увидим на следующем опросе */ }
  }
}

async function save(t, force = false) {
  if (!t || t.kind !== 'text' || t.saving) return;
  if (t.readonly) { toast('Этот файл только для чтения'); return; }
  if (!force && !isDirty(t) && !t.deleted) return;
  t.saving = true;
  const text = t.model.getValue(), ver = t.model.getAlternativeVersionId();
  try {
    const r = await fsApi('write', { path: t.path, text, base_hash: t.hash, force });
    endDiff(t);
    Object.assign(t, { hash: r.hash, mtime: r.mtime_ns, size: r.size, savedVer: ver, conflict: null, deleted: false });
    toast('Сохранено: ' + t.name);
  } catch (e) {
    if (e.status === 409 && e.data.deleted) t.deleted = true;
    else if (e.status === 409) {
      try { applyDisk(t, await fsApi('read', { path: t.path })); } catch (err) { toast('Не сохранено: ' + err.message); }
    } else toast('Не сохранено: ' + e.message);
  } finally {
    t.saving = false;
  }
  renderTabs();
  if (t === activeTab) showActive();
}
saveBtn.addEventListener('click', () => { saveBtn.blur(); save(activeTab); });

// Просмотр Markdown
modesEl.addEventListener('click', e => {
  const m = e.target.dataset.mode;
  if (!m || !activeTab) return;
  e.target.blur();
  activeTab.mode = mdMode = m;
  showActive();
});
let previewTimer = 0;
function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(() => { if (activeTab && !previewEl.hidden) renderPreview(activeTab); }, 200);
}
const dirOf = p => p.slice(0, p.lastIndexOf('/'));
function joinPath(base, rel) {
  const parts = rel.startsWith('/') ? [] : base.split('/').filter(Boolean);
  for (const p of rel.split('/')) {
    if (p === '..') parts.pop();
    else if (p && p !== '.') parts.push(p);
  }
  return '/' + parts.join('/');
}
const isLocalRef = src => !/^[a-z][a-z0-9+.-]*:|^\/\/|^#/i.test(src);
function localPaths(t, src) {
  let rel = src.split(/[?#]/)[0];
  try { rel = decodeURI(rel); } catch (e) {}
  return rel.startsWith('/') ? [joinPath(root, rel.slice(1))] : [joinPath(dirOf(t.path), rel), joinPath(root, rel)];  // Obsidian ищет от корня хранилища
}
async function loadImage(t, img, src) {
  if (t.images.has(src)) { img.src = t.images.get(src); return; }
  for (const path of localPaths(t, src)) {
    try {
      const url = URL.createObjectURL(await fsApi('raw', { path }, true));
      t.images.set(src, url);
      img.src = url;
      return;
    } catch (e) { /* следующий вариант пути */ }
  }
}
function renderPreview(t) {
  const source = t.model.getValue().replace(/!\[\[([^\]|]+)(?:\|[^\]]*)?\]\]/g, (m, name) => `![${name}](<${name}>)`);  // картинки Obsidian
  // Фрагмент собран в неактивном документе: ни скрипты, ни картинки в нём не запускаются до вставки
  const doc = DOMPurify.sanitize(marked.parse(source, { gfm: true }), {
    RETURN_DOM_FRAGMENT: true, FORBID_TAGS: ['style', 'form', 'iframe', 'object', 'embed'], FORBID_ATTR: ['style'],
  });
  doc.querySelectorAll('img').forEach(img => {
    const src = img.getAttribute('src') || '';
    if (isLocalRef(src)) {  // картинку из репо берём с токеном: в обычный src его не положить
      img.removeAttribute('src');
      loadImage(t, img, src);
    } else img.referrerPolicy = 'no-referrer';
  });
  doc.querySelectorAll('pre code[class*="language-"]').forEach(code => {
    const lang = code.className.match(/language-(\S+)/)[1];
    monaco.editor.colorize(code.textContent, lang, {}).then(html => { code.innerHTML = html; });
  });
  previewEl.replaceChildren(doc);
  syncPreview();
}
previewEl.addEventListener('click', e => {
  const a = e.target.closest('a[href]');
  if (!a) return;
  e.preventDefault();
  const href = a.getAttribute('href');
  if (href.startsWith('#')) { const el = previewEl.querySelector(`[id="${CSS.escape(href.slice(1))}"]`); if (el) el.scrollIntoView(); }
  else if (isLocalRef(href)) openFile(localPaths(activeTab, href)[0]);
  else window.open(href, '_blank', 'noopener');
});
function syncPreview() {
  if (!activeTab || previewEl.hidden || editorEl.hidden) return;
  const range = ed.getScrollHeight() - ed.getLayoutInfo().height;
  previewEl.scrollTop = range > 0 ? ed.getScrollTop() / range * (previewEl.scrollHeight - previewEl.clientHeight) : 0;
}

// Файлы над терминалом. Iframe терминала не перемещается и не скрывается: перемещение перезагрузило бы его,
// а скрытый померил бы себя как 2x1. Меняется только его высота, ttyd сам сообщает новый размер в tmux.
const FIT_DELAY_MS = 600;  // после подгонки размера в ttyd
function refitTerm() {
  setTimeout(() => { fitAt = 0; fitTerm(); }, FIT_DELAY_MS);
}
async function setView(files) {
  const changed = files !== filesOn;
  filesOn = files;
  remember('panelView', files ? 'files' : 'term');
  bodyEl.classList.toggle('files-on', files);
  filesEl.hidden = !files;
  filesBtn.setAttribute('aria-pressed', files);
  if (changed) refitTerm();
  if (!files) {
    if (filesEl.contains(document.activeElement)) document.activeElement.blur();
    return;
  }
  termEl.blur();
  await enterFiles();
}
filesBtn.addEventListener('click', () => { filesBtn.blur(); setView(!filesOn); });

// Граница файлов и терминала: доля файлов запоминается, пределы держит CSS (.panel-body)
const SPLIT_DEFAULT = '.55';
function setSplit(share) { bodyEl.style.setProperty('--split', share); }
{ const saved = +recall('feSplit'); if (saved) setSplit(saved); }
splitBar.addEventListener('pointerdown', e => {
  e.preventDefault();
  splitBar.setPointerCapture(e.pointerId);
  document.body.classList.add('splitting');
});
splitBar.addEventListener('pointermove', e => {
  if (!splitBar.hasPointerCapture(e.pointerId)) return;
  const box = bodyEl.getBoundingClientRect(), css = getComputedStyle(bodyEl);
  const lo = parseFloat(css.getPropertyValue('--files-min')) + parseFloat(css.getPropertyValue('--bar')), hi = box.height - parseFloat(css.getPropertyValue('--term-min'));
  setSplit((Math.max(lo, Math.min(e.clientY - box.top, hi)) / box.height).toFixed(3));
});
function endSplit() {
  if (!document.body.classList.contains('splitting')) return;
  document.body.classList.remove('splitting');
  remember('feSplit', bodyEl.style.getPropertyValue('--split'));
  refitTerm();
}
splitBar.addEventListener('pointerup', endSplit);
splitBar.addEventListener('lostpointercapture', endSplit);
splitBar.addEventListener('dblclick', () => {
  setSplit(SPLIT_DEFAULT);
  remember('feSplit', SPLIT_DEFAULT);
  refitTerm();
});
async function enterFiles() {
  if (!rootsLoaded) {
    try {
      const { roots } = await fsApi('roots', {});
      rootSel.replaceChildren(...roots.map(r => new Option(r.name, r.path)));
      rootsLoaded = true;
    } catch (e) { toast('Файлы недоступны: ' + e.message); return; }
    if (!wantRoot && !root) await setRoot(recall('feRoot') || rootSel.options[0].value, true);
    if (!root) await setRoot(rootSel.options[0].value, true);
    await restoreTabs();  // иначе вернувшаяся вкладка перекроет файл, открытый ссылкой из терминала
  }
  if (wantRoot) { const p = wantRoot; wantRoot = null; await setRoot(p, true); if (!root) await setRoot(rootSel.options[0].value, true); }
  refreshTree();
  checkDisk();
  showActive();
}
async function restoreTabs() {
  let saved;
  try { saved = JSON.parse(recall('feTabs') || 'null'); } catch (e) {}
  if (!saved || !saved.paths) return;
  for (const p of saved.paths) await openFile(p, true);
  const t = tabs.find(x => x.path === saved.active);
  if (t) activate(t);
}
// Вызывает основной скрипт при выборе плитки: корень дерева идёт за сессией.
// Папки другого Mac здесь нет, поэтому дерево остаётся на месте.
function editorSessionChanged(name) {
  const s = name && sessions.find(x => x.name === name);
  if (!s) return;
  noteEl.hidden = !s.remote;
  noteEl.textContent = s.remote ? 'Файлы второго Mac здесь не открываются.' : '';
  if (s.remote || !s.path) return;
  wantRoot = s.path;
  if (filesOn) enterFiles();
}

// Cmd+клик по файлу в терминале (ttyd-keys.js). Терминал живёт на другом порту и токена не знает:
// он присылает текст ссылки, файлы проверяем и открываем здесь.
const currentSession = () => sessions.find(s => s.name === selected);
async function openAt(path, line, col) {
  await setView(true);
  const t = await openFile(path);
  if (!tabs.length) setView(false);  // не открылся, а других файлов нет
  if (!t || t.kind !== 'text' || t.diff) return;
  if (line) {
    if (isMd(t) && t.mode === 'view') { t.mode = 'edit'; showActive(); }  // в просмотре Markdown строки нет
    ed.setPosition({ lineNumber: line, column: col || 1 });
    ed.revealPositionInCenter({ lineNumber: line, column: col || 1 });
  }
  ed.focus();
}
function chooseFile(items, line, col, title = 'Какой файл открыть?', button = 'Открыть', then = path => openAt(path, line, col)) {
  const rows = items.map((it, i) => `<li><label><input type="radio" name="fe-pick" value="${i}"${i ? '' : ' checked'}><div><b>${esc(it.name)}</b><span>${esc(it.rel)}</span></div></label></li>`);
  openDlg(title, `<ul class="dlg-list">${rows.join('')}</ul>`, button, false, () => {
    then(items[dlgBody.querySelector('input:checked').value].path);
  });
}
async function openLink(text, line, col) {
  const s = currentSession();
  if (!s) return;
  if (s.remote) { toast('Файлы второго Mac здесь не открываются'); return; }
  let r;
  try { r = (await fsApi('locate', { base: s.path, paths: [text] })).files[text]; }
  catch (e) { toast('Не открылся: ' + e.message); return; }
  if (r.status === 'file') openAt(r.path, line, col);
  else if (r.status === 'many') chooseFile(r.items, line, col);
  else if (r.status === 'outside') toast('Файл вне разрешённых папок: ' + r.path);
  else toast('Файла нет: ' + text);
}
// Показать файл в файловом менеджере ОС: Cmd+клик по пути на плитке (index.html), Cmd+Shift+клик в терминале.
// Путь ищется так же, как для редактора (от папки сессии, корня проекта, по имени), а открыть сервер даёт
// только файл внутри разрешённых папок (DISPATCHER_FS_ROOTS).
const MANAGER = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent) ? 'Finder'
  : /Win/.test(navigator.platform || navigator.userAgent) ? 'Проводнике' : 'файловом менеджере';
async function revealFile(path) {
  try { await fsApi('reveal', { path }); }
  catch (e) { toast(`Не показался в ${MANAGER}: ${e.message}`); }
}
async function revealPath(name, text) {
  const s = sessions.find(x => x.name === name);
  if (!s) return;
  if (s.remote) { toast('Файлы второго Mac здесь не открываются'); return; }
  let r;
  try { r = (await fsApi('locate', { base: s.path, paths: [text] })).files[text]; }
  catch (e) { toast('Не нашёлся: ' + e.message); return; }
  if (r.status === 'file') revealFile(r.path);
  else if (r.status === 'many') chooseFile(r.items, 0, 0, `Какой файл показать в ${MANAGER}?`, 'Показать', revealFile);
  else if (r.status === 'outside') toast('Файл вне разрешённых папок: ' + r.path);
  else toast('Файла нет: ' + text);
}
window.addEventListener('message', async e => {
  const m = e.data, term = termEl.contentWindow;
  if (e.source !== term || !m || typeof m !== 'object') return;
  if (m.type === 'dispatcher:open-link') { openLink(m.text, m.line, m.col); return; }
  if (m.type === 'dispatcher:reveal-link') { if (selected) revealPath(selected, m.text); return; }
  if (m.type === 'dispatcher:toast') { toast(String(m.text)); return; }
  if (m.type === 'dispatcher:paste') {  // картинка или файл в терминал: доска сохраняет их и отдаёт путь
    let text = '';
    try { ({ text } = await fsApi('paste', { name: selected, upload: m.upload })); } catch (err) { toast('Не вставилось: ' + err.message); }
    term.postMessage({ type: 'dispatcher:pasted', id: m.id, text }, e.origin);
    return;
  }
  if (m.type !== 'dispatcher:locate') return;
  const s = currentSession();
  let files = {};
  if (s && s.remote) files = Object.fromEntries(m.paths.map(p => [p, { status: 'remote' }]));  // проверить нечем, отказ покажет клик
  else if (s) { try { ({ files } = await fsApi('locate', { base: s.path, paths: m.paths })); } catch (err) { /* без подсветки */ } }
  term.postMessage({ type: 'dispatcher:located', id: m.id, files }, e.origin);
});

// Клавиши. Перехватываем на window до Monaco и до обработчиков доски.
function focusedEditor() {
  if (ed && ed.hasTextFocus()) return ed;
  const mod = diffEd && diffEd.getModifiedEditor();
  return mod && mod.hasTextFocus() ? mod : null;
}
// Пробел+Tab как в терминале (ttyd-keys.js): пробел придерживаем до отпускания или следующей клавиши,
// и если нажат Tab, он не попадает в текст. Обычный набор при этом не меняется.
let spacePending = null, spaceChord2 = false;
function flushSpace() {
  const target = spacePending;
  spacePending = null;
  if (target) target.trigger('keyboard', 'type', { text: ' ' });
}
window.addEventListener('keydown', e => {
  if (!filesOn || dlgOpen() || quickOpen()) return;
  const stop = () => { e.preventDefault(); e.stopPropagation(); };
  const cmd = e.metaKey || e.ctrlKey;
  if (cmd && !e.altKey && !e.shiftKey && e.code === 'KeyS') { stop(); flushSpace(); save(activeTab); return; }
  if (e.ctrlKey && e.key === 'Tab') { stop(); cycleTab(e.shiftKey ? -1 : 1); return; }  // браузер обычно забирает это сочетание себе
  if (e.altKey && !cmd && (e.code === 'BracketLeft' || e.code === 'BracketRight')) { stop(); cycleTab(e.code === 'BracketLeft' ? -1 : 1); return; }
  if (e.altKey && !cmd && e.code === 'KeyW') { stop(); if (activeTab) askClose(activeTab); return; }
  if (e.code === 'Space' && !cmd && !e.altKey && !e.shiftKey && !e.isComposing) {
    if (spaceChord2) { stop(); return; }
    const target = focusedEditor();
    if (!target) return;
    stop();
    flushSpace();
    if (e.repeat) target.trigger('keyboard', 'type', { text: ' ' });
    else spacePending = target;
    return;
  }
  if (e.key === 'Tab' && (spacePending || spaceChord2)) {
    stop();
    if (spacePending) setPanel(isCollapsed());
    spacePending = null;
    spaceChord2 = true;
    return;
  }
  if (!['Shift', 'Meta', 'Control', 'Alt'].includes(e.key)) flushSpace();
}, true);
window.addEventListener('keyup', e => {
  if (e.code !== 'Space' || !(spacePending || spaceChord2)) return;
  e.stopPropagation();
  spaceChord2 = false;
  flushSpace();
}, true);
window.addEventListener('blur', () => { spaceChord2 = false; flushSpace(); });
window.addEventListener('beforeunload', e => { if (tabs.some(isDirty)) e.preventDefault(); });

setInterval(checkDisk, POLL_MS);
setInterval(() => { if (filesOn && !document.hidden) refreshTree(); }, TREE_POLL_MS);
showActive();
// Открытые файлы возвращаются вместе с разделением панели; без них терминал на всю панель
if (recall('panelView') === 'files') setView(true).then(() => { if (!tabs.length) setView(false); });
