// Сессии агентов в tmux сами открываются вкладкой терминала в окне VS Code своего проекта:
// окно берёт сессию, если её папка лежит внутри одной из папок окна, — и новую, и ту, что уже была
// без вкладки при старте окна. Фокус окна не нужен. Сессии, чья папка не подходит ни одному окну,
// открывает окно ~/Code/dispatcher. Вкладку, которую закрыли руками, это окно больше не открывает.
// Команда «tmux: Открыть сессию агента» подключает любую сессию, у которой ещё нет вкладки.
const vscode = require('vscode');
const { execFile } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const TMUX = '/opt/homebrew/bin/tmux';
const SKIP = /^dispatcher/;  // сам диспетчер и его сессии сами не открываем
const POLL_MS = 3000;
// Каждое окно пишет сюда свои папки, чтобы окно диспетчера знало, какие сессии ничьи
const WINDOWS_DIR = path.join(os.homedir(), '.config', 'sess', 'vscode-windows');
const FALLBACK = real(path.join(os.homedir(), 'Code', 'dispatcher'));
const DISMISSED_KEY = 'tmuxSessions.dismissed';
// Ничью сессию окно диспетчера берёт не сразу: при старте окна проектов ещё не успели записаться в реестр
const ORPHAN_MS = 10000;

function real(p) {
  try { return fs.realpathSync(p); } catch (e) { return p; }
}

function inside(dir, folders) {
  return folders.some(f => dir === f || dir.startsWith(f + path.sep));
}

function listSessions() {
  return new Promise(resolve => {
    execFile(TMUX, ['list-sessions', '-F', '#{session_attached}\t#{session_path}\t#{pane_current_path}\t#S'], (err, out) => {
      if (err) return resolve([]);
      resolve(out.split('\n').filter(Boolean).map(l => {
        const [att, spath, cwd, ...rest] = l.split('\t');
        return { name: rest.join('\t'), attached: att !== '0', dirs: [real(spath), real(cwd)] };
      }));
    });
  });
}

function myFolders() {
  return (vscode.workspace.workspaceFolders || []).filter(f => f.uri.scheme === 'file').map(f => real(f.uri.fsPath));
}

function register(folders) {
  try {
    fs.mkdirSync(WINDOWS_DIR, { recursive: true });
    fs.writeFileSync(path.join(WINDOWS_DIR, `${process.pid}.json`), JSON.stringify({ folders }));
  } catch (e) { /* без реестра окно диспетчера просто не подхватит ничьи сессии */ }
}

function unregister() {
  try { fs.unlinkSync(path.join(WINDOWS_DIR, `${process.pid}.json`)); } catch (e) {}
}

function otherFolders() {
  const all = [];
  let files = [];
  try { files = fs.readdirSync(WINDOWS_DIR); } catch (e) { return all; }
  for (const f of files) {
    const pid = parseInt(f, 10);
    if (!pid || pid === process.pid) continue;
    try { process.kill(pid, 0); } catch (e) { try { fs.unlinkSync(path.join(WINDOWS_DIR, f)); } catch (e2) {} continue; }
    try { all.push(...JSON.parse(fs.readFileSync(path.join(WINDOWS_DIR, f), 'utf8')).folders); } catch (e) {}
  }
  return all;
}

// Вкладку создаём без имени: тогда VS Code пишет на ней заголовок, который ставит tmux (метка сессии
// со значком состояния, см. set-titles-string в ~/.tmux.conf). Какая вкладка чья — помним сами.
const tabs = new Map();  // вкладка → имя сессии

function tabFor(name) {
  for (const [t, n] of tabs) if (n === name) return t;
  return undefined;
}

function attach(name, show) {
  const t = tabFor(name);
  if (t) { if (show) t.show(); return; }
  const term = vscode.window.createTerminal({
    iconPath: new vscode.ThemeIcon('terminal-tmux'),
    shellPath: '/bin/zsh',
    shellArgs: ['-lic', `work ${name}`],
  });
  tabs.set(term, name);
  if (show) term.show(true);
}

function activate(context) {
  const dismissed = new Set(context.workspaceState.get(DISMISSED_KEY, []));
  const saveDismissed = () => context.workspaceState.update(DISMISSED_KEY, [...dismissed]);
  let known = new Set();  // сессии, которые есть сейчас: закрытая вкладка такой сессии — отказ от неё
  const orphanSince = new Map();  // ничья сессия → когда её впервые увидели без вкладки

  const tick = async () => {
    const folders = myFolders();
    register(folders);
    const sessions = await listSessions();
    known = new Set(sessions.map(s => s.name));
    // сессия закрылась — забываем отказ, новая сессия с тем же именем снова откроется
    let changed = false;
    for (const n of dismissed) if (!known.has(n)) { dismissed.delete(n); changed = true; }
    if (changed) saveDismissed();
    const fallback = folders.includes(FALLBACK);
    const others = fallback ? otherFolders() : [];
    const now = Date.now();
    for (const s of sessions) {
      const free = !s.attached && !SKIP.test(s.name) && !dismissed.has(s.name) && !tabFor(s.name);
      if (free && s.dirs.some(d => inside(d, folders))) { attach(s.name, false); continue; }
      if (!free || !fallback || s.dirs.some(d => inside(d, others))) { orphanSince.delete(s.name); continue; }
      if (!orphanSince.has(s.name)) orphanSince.set(s.name, now);
      else if (now - orphanSince.get(s.name) >= ORPHAN_MS) { orphanSince.delete(s.name); attach(s.name, false); }
    }
  };

  context.subscriptions.push(vscode.window.onDidCloseTerminal(t => {
    const name = tabs.get(t);
    tabs.delete(t);
    // Руками закрыл вкладку или отцепился (Ctrl+B d) — в этом окне больше не открываем.
    // При закрытии и перезагрузке окна (Shutdown) и при замене старой вкладки (Extension) отказом это не считается.
    const reason = t.exitStatus && t.exitStatus.reason;
    const byUser = reason === vscode.TerminalExitReason.User || reason === vscode.TerminalExitReason.Process;
    if (name && byUser && known.has(name) && !dismissed.has(name)) {
      dismissed.add(name);
      saveDismissed();
    }
  }));

  // Вкладки прошлой версии названы именем сессии намертво и заголовок tmux не показывают.
  // Закрываем их и открываем заново без имени: tmux-клиент переподключится, задача в сессии не прервётся.
  const legacy = async () => {
    const names = new Set((await listSessions()).map(s => s.name));
    for (const t of vscode.window.terminals) {
      if (tabs.has(t) || !names.has(t.name)) continue;
      const name = t.name;
      t.dispose();
      setTimeout(() => attach(name, false), 1500);  // после закрытия клиент успеет отцепиться
    }
  };
  legacy().then(tick);
  const timer = setInterval(tick, POLL_MS);
  context.subscriptions.push({ dispose: () => { clearInterval(timer); unregister(); } });

  context.subscriptions.push(vscode.commands.registerCommand('tmuxSessions.open', async () => {
    const sessions = await listSessions();
    if (!sessions.length) return vscode.window.showInformationMessage('Сессий tmux нет');
    const pick = await vscode.window.showQuickPick(
      sessions.map(s => ({ label: s.name, description: s.attached ? 'уже открыта' : 'без вкладки' })),
      { placeHolder: 'Какую сессию открыть' });
    if (!pick) return;
    if (dismissed.delete(pick.label)) saveDismissed();
    attach(pick.label, true);
  }));
}

module.exports = { activate, deactivate() { unregister(); } };
