"""Доступ к доске с телефона в той же Wi-Fi: проброс <LAN-IP>:<порт> → 127.0.0.1:<порт доски>, внутри процесса доски.

Доска слушает только 127.0.0.1. Проброс принимает соединения на LAN-адресе мака и передаёт их доске, подменяя в
запросе Host и Origin на адрес доски — для неё запрос выглядит локальным, входа не требует. Это ОТКРЫТЫЙ доступ:
любой в этой сети получает доску и терминалы агентов. Поэтому:
- включается только кнопкой на доске, на самом компьютере (см. server.py), и не переживает перезапуск доски;
- каждый запрос помечается заголовком X-Board-Via: lan (пришедший снаружи такой заголовок выбрасывается) —
  по нему доска не даёт через проброс включать/выключать сам проброс и писать диспетчеру;
- выключение закрывает и слушающий сокет, и все открытые соединения (терминалы на телефоне отваливаются сразу).
Websocket терминала (/tty/ws) после рукопожатия идёт как есть; обычные запросы — по одному на соединение
(Connection: close), чтобы заголовки подменялись у каждого."""
import ipaddress, socket, subprocess, sys, threading

MARK = b'X-Board-Via: lan'
MAX_HEAD = 1 << 20


def _usable(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.version == 4 and a.is_private and not a.is_loopback and not a.is_link_local


def lan_ip():
    """IPv4-адрес мака в локальной сети или None. UDP connect ничего не отправляет — только выбирает маршрут."""
    for probe in ('192.168.255.255', '10.255.255.255', '172.31.255.255', '8.8.8.8'):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((probe, 9))
            ip = s.getsockname()[0]
            if _usable(ip):
                return ip
        except OSError:
            pass
        finally:
            s.close()
    cmds = [['ipconfig', 'getifaddr', f'en{i}'] for i in range(3)] if sys.platform == 'darwin' else [['hostname', '-I']]
    for cmd in cmds:
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout.split()
        except (OSError, subprocess.TimeoutExpired):
            continue
        for ip in out:
            if _usable(ip):
                return ip
    return None


class LanProxy:
    def __init__(self, upstream_port):
        self.up = ('127.0.0.1', upstream_port)
        self.board = f'127.0.0.1:{upstream_port}'.encode()
        self.lock = threading.Lock()
        self.srv = None
        self.addr = None
        self.conns = set()

    def status(self):
        with self.lock:
            return {'on': self.srv is not None, 'ip': self.addr[0] if self.addr else None, 'port': self.addr[1] if self.addr else None}

    def start(self, ip, port):
        with self.lock:
            if self.srv is not None:
                if self.addr == (ip, port):
                    return
                self._close()
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                srv.bind((ip, port))
                srv.listen(64)
            except OSError:
                srv.close()
                raise
            self.srv, self.addr = srv, (ip, port)
        threading.Thread(target=self._accept, args=(srv,), daemon=True, name='lan-proxy').start()

    def stop(self):
        with self.lock:
            self._close()

    def _close(self):
        if self.srv is not None:
            try:
                self.srv.close()
            except OSError:
                pass
        self.srv, self.addr = None, None
        for c in list(self.conns):
            self._drop(c)
        self.conns.clear()

    @staticmethod
    def _drop(s):
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            s.close()
        except OSError:
            pass

    def _track(self, s, srv):
        with self.lock:
            if self.srv is not srv:  # успели выключить
                self._drop(s)
                return False
            self.conns.add(s)
            return True

    def _forget(self, *socks):
        with self.lock:
            for s in socks:
                self.conns.discard(s)
        for s in socks:
            self._drop(s)

    def _accept(self, srv):
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return  # сокет закрыт — проброс выключен
            if self._track(c, srv):
                threading.Thread(target=self._handle, args=(c, srv), daemon=True).start()

    def _pipe(self, src, dst):
        try:
            while True:
                data = src.recv(65536)
                if not data:
                    break
                dst.sendall(data)
        except OSError:
            pass
        finally:
            self._forget(src, dst)

    def _handle(self, client, srv):
        up = None
        try:
            client.settimeout(30)
            head = b''
            while b'\r\n\r\n' not in head:
                chunk = client.recv(65536)
                if not chunk or len(head) > MAX_HEAD:
                    return self._forget(client)
                head += chunk
            top, _, rest = head.partition(b'\r\n\r\n')
            lines = top.split(b'\r\n')
            upgrade = any(l.lower().startswith(b'upgrade:') for l in lines[1:])
            out = [lines[0]]
            for l in lines[1:]:
                k = l.split(b':', 1)[0].strip().lower()
                if k == b'host':
                    out.append(b'Host: ' + self.board)
                elif k == b'origin':
                    out.append(b'Origin: http://' + self.board)
                elif k == b'x-board-via' or (k in (b'connection', b'keep-alive') and not upgrade):
                    continue
                else:
                    out.append(l)
            out.append(MARK)
            if not upgrade:
                out.append(b'Connection: close')
            client.settimeout(None)
            up = socket.create_connection(self.up, timeout=10)
            up.settimeout(None)
            if not self._track(up, srv):
                return self._forget(client)
            up.sendall(b'\r\n'.join(out) + b'\r\n\r\n' + rest)
            threading.Thread(target=self._pipe, args=(up, client), daemon=True).start()
            self._pipe(client, up)
        except OSError:
            self._forget(*(s for s in (client, up) if s))
