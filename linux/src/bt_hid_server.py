#!/usr/bin/env python3
"""맥북 에어(리눅스)를 블루투스 HID 키보드·트랙패드로. 2·3단계: 실제 키보드·트랙패드 입력을 원격 모드에서만 맥으로 보낸다.

실행(에어에서): 자동 시작(scripts/install.sh) 또는 sudo python3 src/bt_hid_server.py
- 기기 고르기: 바탕화면 아이콘 / Ctrl+Option+1·2·3(설정판에서 바꿈) / ~/.air-hid-cmd 에 use:기기이름·local·pair:기기이름
- 키 입력은 화면·파일 어디에도 남기지 않는다. 로컬/원격 전환: Ctrl+Option+₩ 또는 터미널 r Enter.
- 먼저 scripts/setup_bluez.sh 로 bluetoothd 의 input 플러그인을 꺼야 PSM 17·19 를 쓸 수 있다.
"""
import argparse
import json
import os
import pwd
import queue
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

try:
    import dbus
    import dbus.service
    import dbus.mainloop.glib
    from gi.repository import GLib
except ImportError as e:
    sys.exit(f"필요한 모듈 없음: {e}\n  sudo apt install python3-dbus python3-gi")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hid_descriptor as hd  # noqa: E402
import hid_keys as hk  # noqa: E402
from input_bridge import Bridge  # noqa: E402
from hosts import Hosts  # noqa: E402
from version import VERSION  # noqa: E402

BUS = "org.bluez"
PROFILE_PATH = "/kr/mfire/airhid/profile"
AGENT_PATH = "/kr/mfire/airhid/agent"
TEST_TEXT = "hello air 123"
ASK = {"on": threading.Event(), "q": queue.Queue()}   # 페어링 숫자 입력은 콘솔 스레드가 받아 넘김
STATE_DIR = "/run/air-hid"        # 설정판이 읽는 지금 상태(관리자만 씀)
HOSTS_FILE = "/var/lib/air-hid/hosts.json"
LAST = {"n": 0, "text": ""}       # 마지막 알림(설정판에도 보여 줌)
KEYBOARD_CLASS = ("5", "64")   # 주 분류 5(주변기기) / 부 분류 64=0x40(키보드). "0x40"으로 주면 0으로 읽혀 갤럭시 목록에 안 나옴(12-16)


def ask(prompt):
    """페어링 중 질문 — 콘솔 스레드가 다음 줄을 이쪽으로 넘겨준다."""
    ASK["on"].set()
    print(prompt, end="", flush=True)
    try:
        return ASK["q"].get(timeout=60).strip()
    except queue.Empty:
        raise dbus.DBusException("org.bluez.Error.Canceled", "60초 안에 입력 없음")
    finally:
        ASK["on"].clear()


def notify(msg):
    """에어 화면 오른쪽 위 알림(터미널을 닫아도 보이게). 실패해도 무시."""
    user = os.environ.get("SUDO_USER")
    if not user:
        return
    try:
        uid = pwd.getpwnam(user).pw_uid
        subprocess.Popen(["runuser", "-u", user, "--", "env", "DISPLAY=:0",
                          f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus",
                          "notify-send", "-a", "에어 키보드", "-t", "4000", "--", "에어 키보드", msg],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (KeyError, OSError):
        pass


def announce(msg):
    say(msg)
    LAST.update(n=LAST["n"] + 1, text=msg)
    notify(msg)


def host_name(addr):
    """맥 블루투스 주소 → 이름(예: lee의 MacBook Pro)."""
    try:
        out = subprocess.run(["bluetoothctl", "info", addr], capture_output=True, text=True, timeout=5).stdout
        for line in out.splitlines():
            if line.strip().startswith("Name:"):
                return line.split(":", 1)[1].strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return addr


def say(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ---------- D-Bus: 프로필(SDP 레코드 등록용)과 페어링 도우미 ----------

class Profile(dbus.service.Object):
    """SDP 레코드만 올린다. 실제 연결은 아래 L2CAP 소켓이 받는다."""

    @dbus.service.method("org.bluez.Profile1", in_signature="", out_signature="")
    def Release(self):
        say("프로필 해제됨")

    @dbus.service.method("org.bluez.Profile1", in_signature="oha{sv}", out_signature="")
    def NewConnection(self, path, fd, props):
        os.close(fd.take())   # 여기로 오면 안 됨 — 닫기만

    @dbus.service.method("org.bluez.Profile1", in_signature="o", out_signature="")
    def RequestDisconnection(self, path):
        pass


class Agent(dbus.service.Object):
    """페어링 승인. 맥 화면에 숫자가 뜨면 에어 터미널에서 그 숫자를 넣는다(keyboard 모드)."""

    def __init__(self, bus, path, link, noio):
        super().__init__(bus, path)
        self.link, self.noio = link, noio

    def _allowed(self, device):
        """설정판 '등록'을 누른 뒤 3분 안이거나, 이미 등록된 기기만 승인."""
        addr = device[-17:].replace("_", ":").upper()
        return self.link.pairing_open() or self.link.hosts.label_of(addr) is not None

    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Release(self):
        pass

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="u")
    def RequestPasskey(self, device):
        if not self._allowed(device):
            raise dbus.DBusException("org.bluez.Error.Rejected", "대상 아님")
        code = ask(f"\n>>> {device[-17:]} 페어링: 맥 화면에 나온 숫자 6자리를 입력하고 Enter: ")
        if not code.isdigit():
            raise dbus.DBusException("org.bluez.Error.Rejected", "숫자 아님")
        return dbus.UInt32(int(code))

    @dbus.service.method("org.bluez.Agent1", in_signature="ouq", out_signature="")
    def DisplayPasskey(self, device, passkey, entered):
        say(f"페어링 숫자 {passkey:06d} (입력 {entered}자)")

    @dbus.service.method("org.bluez.Agent1", in_signature="ou", out_signature="")
    def RequestConfirmation(self, device, passkey):
        if not self._allowed(device):
            raise dbus.DBusException("org.bluez.Error.Rejected", "대상 아님")
        if self.noio:            # 서비스로 돌 때는 물어볼 터미널이 없음 — 등록 3분 안(또는 등록된 기기)이면 승인, 새 기기는 연결된 뒤 설정판에서 확인
            return
        ans = ask(f"\n>>> 맥 화면 숫자가 {passkey:06d} 와 같으면 y: ").lower()
        if ans != "y":
            raise dbus.DBusException("org.bluez.Error.Rejected", "사용자 거절")

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="")
    def RequestAuthorization(self, device):
        if not self._allowed(device):
            raise dbus.DBusException("org.bluez.Error.Rejected", "대상 아님")

    @dbus.service.method("org.bluez.Agent1", in_signature="os", out_signature="")
    def AuthorizeService(self, device, uuid):
        if not self._allowed(device):
            raise dbus.DBusException("org.bluez.Error.Rejected", "대상 아님")

    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Cancel(self):
        say("페어링 취소됨")


def adapter_path(bus):
    om = dbus.Interface(bus.get_object(BUS, "/"), "org.freedesktop.DBus.ObjectManager")
    for path, ifaces in om.GetManagedObjects().items():
        if "org.bluez.Adapter1" in ifaces:
            return path
    sys.exit("블루투스 어댑터를 못 찾음(bluetoothctl show 확인)")


def set_keyboard_class():
    """btmgmt 는 입력이 /dev/null(systemd)이면 영원히 멈춰서 가짜 터미널을 물려 준다(12-16 실기). 실패하면 이유를 돌려줌."""
    master, slave = os.openpty()
    try:
        r = subprocess.run(["btmgmt", "class", *KEYBOARD_CLASS], stdin=slave, capture_output=True, text=True, timeout=5)
        return None if r.returncode == 0 else (r.stderr.strip() or r.stdout.strip() or f"코드 {r.returncode}")
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    finally:
        os.close(master)
        os.close(slave)


def setup_adapter(bus, path, name):
    props = dbus.Interface(bus.get_object(BUS, path), "org.freedesktop.DBus.Properties")
    a = "org.bluez.Adapter1"
    props.Set(a, "Powered", dbus.Boolean(True))
    props.Set(a, "Alias", dbus.String(name))
    props.Set(a, "Pairable", dbus.Boolean(True))
    props.Set(a, "DiscoverableTimeout", dbus.UInt32(180))
    props.Set(a, "Discoverable", dbus.Boolean(False))   # 검색은 설정판 '등록' 때만
    # 기기 분류를 키보드로(맥 검색 목록에 키보드로 보이게). 재시작하면 원래대로.
    err = set_keyboard_class()
    if err:
        say(f"⚠️ btmgmt class 실패: {err}")
    cls = props.Get(a, "Class")
    say(f"어댑터 {props.Get(a, 'Address')} 이름='{name}' 분류=0x{int(cls):06x} (끝이 540 이면 키보드)")
    return props


def set_discoverable(props, on):
    """입력·접속 스레드에서 부르므로 D-Bus 는 메인 스레드에 맡긴다."""
    def run():
        try:
            props.Set("org.bluez.Adapter1", "Discoverable", dbus.Boolean(on))
        except dbus.DBusException as e:
            announce(f"블루투스를 검색에 보이게 하지 못했어요({e.get_dbus_name()})")
        return False
    GLib.idle_add(run)


class State:
    """지금 상태를 /run/air-hid/state.json 에 — 바뀔 때만 쓴다. 입력 스레드에서만 부름."""

    def __init__(self, link, bridge):
        self.link, self.bridge, self.last = link, bridge, None
        self.path = os.path.join(STATE_DIR, "state.json")

    def write(self):
        link = self.link
        link.expire_pairing()
        peer = link.hosts.label_of(link.peer) if link.peer else None
        now = {"registered": link.hosts.names(), "connected": peer, "active": peer if self.bridge.remote else None,
               "pairing": link.pair_label, "left": link.pair_left(), "n": LAST["n"], "message": LAST["text"],
               "confirm": {"label": link.pair_label, "who": link.pending[1], "id": link.pending[2]} if link.pending and link.pair_label else None}
        if now == self.last:
            return
        try:
            os.makedirs(STATE_DIR, mode=0o755, exist_ok=True)
            with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(now, f, ensure_ascii=False)
            os.chmod(self.path + ".tmp", 0o644)
            os.replace(self.path + ".tmp", self.path)
            self.last = now
        except OSError as e:
            if self.last != {}:
                say(f"상태 파일을 못 씀: {e}")
            self.last = {}

    def remove(self):
        try:
            os.remove(self.path)
        except OSError:
            pass


# ---------- L2CAP: 제어(17)·인터럽트(19) 채널 ----------

def close_socks(*socks):
    """shutdown 을 먼저 해야 다른 스레드가 recv 중이어도 실제로 끊긴다."""
    for s in socks:
        if not s:
            continue
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            s.close()
        except OSError:
            pass


class HidLink:
    def __init__(self, hosts):
        self.hosts = hosts
        self.pair_label = None
        self.pair_until = 0.0
        self.pending = None     # 등록 중 연결된 새 기기 (주소, 이름, 번호) — 설정판에서 '예'를 눌러야 등록
        self.asks = 0           # 확인 요청 번호(창을 띄운 사이 다른 기기로 바뀌어도 엉뚱한 기기를 승인하지 않게)
        self.expect = None      # 조작 중인 기기 주소 — 그사이 다른 기기가 붙으면 그쪽엔 보내지 않음
        self.only = None        # 기기를 바꾸거나 등록을 준비하는 동안 받을 주소(""=아무도 안 받음, None=평소대로)
        self.on_discoverable = None   # main 에서 넣어 줌
        self.on_fatal = lambda: os._exit(1)
        self.target = None
        self.ctrl = None
        self.intr = None
        self.peer = None
        self.last = None        # 마지막으로 붙었던 기기(다시 연결용)
        self.peer_name = None
        self.lock = threading.Lock()

    def connected(self):
        return self.intr is not None

    def pairing_open(self):
        return self.pair_label is not None and time.monotonic() < self.pair_until

    def pair_left(self):
        return max(0, int(self.pair_until - time.monotonic())) if self.pair_label else 0

    def expire_pairing(self):
        if self.pair_label and not self.pairing_open():
            label = self.pair_label
            self.end_pairing()
            announce(f"'{label}' 등록 시간이 지났어요 — '등록'을 다시 눌러 주세요")

    def start_pairing(self, label):
        self.only = ""          # 정리하는 동안 방금 끊은 기기가 다시 못 붙게
        try:
            self.disconnect()       # 다른 기기가 붙어 있으면 새 기기를 못 받음
            old = self.hosts.addr(label)
            self.drop_links()
            if old:                 # '다시 등록': 옛 페어링 정보가 남아 있으면 BlueZ 가 새 페어링을 거절함
                self.unpair(old)
                self.hosts.forget(label)     # 그만두거나 시간이 지나도 '등록됨'으로 남지 않게
            self.pair_label, self.pair_until = label, time.monotonic() + 180
        finally:
            self.only = None
        if self.on_discoverable:
            self.on_discoverable(True)
        announce(f"🔵 '{label}' 등록 대기 3분 — 그 기기의 블루투스 설정에서 'MacBook Air Keyboard' 를 연결하세요")

    def end_pairing(self):
        self.pair_label, self.pair_until = None, 0.0
        if self.pending:            # 확인받지 못한 기기는 끊고 페어링도 지움
            self.reject(quiet=True)
        if self.on_discoverable:
            self.on_discoverable(False)

    def approve(self, ask):
        """설정판에서 '예': 물어본 그 기기(ask=요청 번호)를 등록"""
        p, label = self.pending, self.pair_label
        if not p or p[2] != ask or not label or not self.pairing_open():
            return
        if not self.is_peer(p[0]):
            self.reject(quiet=True)
            announce("그사이 연결이 끊겼어요 — 그 기기에서 다시 연결해 주세요")
            return
        self.pending = None
        self.hosts.add(label, p[0])
        self.peer_name, self.last = label, p[0]
        self.end_pairing()
        announce(f"📝 '{label}' 등록 완료")

    def reject(self, quiet=False, ask=None):
        """설정판에서 '아니요'(또는 등록을 그만둠): 끊고 페어링 정보를 지운다"""
        if not self.pending or ask is not None and self.pending[2] != ask:
            return
        p, self.pending = self.pending, None
        if self.is_peer(p[0]):
            self.disconnect()
        self.unpair(p[0])
        if not quiet:
            announce(f"'{p[1]}' 연결을 거절했어요 — 등록할 기기에서 다시 연결해 주세요")

    def forget(self, label):
        if self.pair_label == label:
            self.end_pairing()
        addr = self.hosts.addr(label)
        if not addr:
            return
        if self.peer and self.peer.upper() == addr:
            self.disconnect()
        self.hosts.forget(label)
        if (self.last or "").upper() == addr:
            self.last = None
        self.unpair(addr)
        announce(f"'{label}' 등록 지움")

    @staticmethod
    def drop_links():
        """등록 전에 남은 블루투스 연결(소리 등)까지 끊는다 — 붙어 있는 기기가 있으면 새 기기가 못 찾을 수 있음."""
        try:
            out = subprocess.run(["bluetoothctl", "devices", "Connected"], capture_output=True, text=True,
                                 errors="replace", timeout=5).stdout
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "Device":
                    subprocess.run(["bluetoothctl", "disconnect", parts[1]], capture_output=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            say("남은 블루투스 연결을 못 끊음")

    @staticmethod
    def unlink(addr):
        try:
            if subprocess.run(["bluetoothctl", "disconnect", addr], capture_output=True, timeout=5).returncode:
                say("앞 기기의 블루투스 연결은 못 끊음")
        except (OSError, subprocess.TimeoutExpired):
            say("앞 기기의 블루투스 연결은 못 끊음")

    @staticmethod
    def unpair(addr):
        try:
            subprocess.run(["bluetoothctl", "remove", addr], capture_output=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            say("블루투스 페어링 정보는 못 지움")

    def disconnect(self):
        with self.lock:
            socks, name = (self.intr, self.ctrl), self.peer_name
            had = self.peer is not None
            self.ctrl = self.intr = self.peer = None
        close_socks(*socks)
        if had:
            say(f"연결 끊음: {name}")

    def switch_to(self, addr):
        """다른 기기로 옮김: 지금 연결을 끊고 에어가 먼저 그 기기에 연결."""
        if self.pairing_open() and self.hosts.label_of(addr) != self.pair_label:
            self.end_pairing()      # 다른 기기를 골랐으면 등록 대기는 그만
        if self.peer and self.peer.upper() == addr.upper():
            return True
        self.only = addr.upper()     # 방금 끊은 기기가 그사이 다시 붙지 않게
        try:
            old = self.peer
            self.disconnect()
            if old and old.upper() != addr.upper():
                self.unlink(old)     # 블루투스 연결까지 끊음 — 두 기기에 동시에 딸려 있으면 시간을 나눠 써서 커서가 튐(12-18 M3 실측)
            time.sleep(0.5)
            return self.is_peer(addr) or self.reconnect(addr) or self.is_peer(addr)     # 그사이 상대가 먼저 붙었으면 그대로 씀
        finally:
            self.only = None

    def is_peer(self, addr):
        return (self.peer or "").upper() == addr.upper()

    def refused(self, addr):
        return self.only is not None and self.only != addr.upper()

    def reconnect(self, addr=None):
        """에어 쪽에서 먼저 연결해 본다(addr 없으면 마지막 기기 → 등록 목록 첫 번째)."""
        addr = addr or self.target or self.last or next((self.hosts.addr(n) for n in self.hosts.names()), None)
        if not addr:
            say("등록된 기기가 없음 — 설정판에서 '등록'부터")
            return False
        say(f"{self.hosts.label_of(addr) or addr} 에 연결 시도")
        c = i = None
        try:
            c = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP)
            c.settimeout(8); c.connect((addr, hd.PSM_CTRL)); c.settimeout(None)
            i = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP)
            i.settimeout(8); i.connect((addr, hd.PSM_INTR)); i.settimeout(None)
        except OSError as e:
            say(f"다시 연결 실패: {e}")
            close_socks(i, c)
            return False
        self._attach(c, i, addr)
        return True

    def _attach(self, c, i, addr):
        i.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", 2, 0))   # 상대가 안 받으면 2초 뒤 끊고 에어로(잠긴 채 멈추지 않게)
        with self.lock:
            old = (self.intr, self.ctrl)
            self.ctrl, self.intr, self.peer = c, i, addr
            if self.hosts.label_of(addr) is not None:
                self.last = addr         # 다시 연결할 기기는 등록된 것만
            self.peer_name = self.hosts.label_of(addr) or addr
        close_socks(*old)
        label = self.hosts.label_of(addr)
        name = label or host_name(addr)
        label = self.hosts.label_of(addr)    # 이름을 찾는 사이 등록됐을 수 있음
        self.peer_name = label or name
        wanted = self.pair_label         # 만료 처리가 다른 스레드라 한 번만 읽음(이름 찾기가 오래 걸릴 수 있어 그 뒤에)
        if label is None and wanted and self.pairing_open():     # 새 기기는 설정판에서 확인받은 뒤에 등록(근처 다른 기기가 끼어들지 않게)
            old = self.pending
            self.asks += 1
            self.pending = (addr, name, self.asks)               # 먼저 바꿔 둬야 그사이 그만두면 end_pairing 이 이 기기도 정리
            if old and old[0].upper() != addr.upper():
                self.unpair(old[0])                              # 확인 전에 끊긴 앞 기기의 페어링은 지움
            announce(f"❓ '{name}' 연결됨 — 설정판에서 '{wanted}'(으)로 등록할지 확인하세요")
        elif label is None:                                       # 그사이 등록을 그만둠 → 등록 안 된 이 연결만 끊음(그사이 붙은 다른 연결은 그대로)
            with self.lock:
                if self.intr is i:
                    self.ctrl = self.intr = self.peer = None
            close_socks(i, c)
            self.unpair(addr)
            return
        else:
            announce(f"✅ 연결됨: {name}")
        threading.Thread(target=self.ctrl_loop, args=(c,), daemon=True).start()
        threading.Thread(target=self.intr_loop, args=(i,), daemon=True).start()

    def listen(self):
        self.s_ctrl = self._bind(hd.PSM_CTRL)
        self.s_intr = self._bind(hd.PSM_INTR)
        say("PSM 17·19 대기 중 — 맥: 시스템 설정 > 블루투스 에서 이 기기를 연결하세요")

    @staticmethod
    def _bind(psm):
        s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((socket.BDADDR_ANY, psm))
        except OSError as e:
            sys.exit(f"PSM {psm} 사용 불가({e}). scripts/setup_bluez.sh 로 input 플러그인을 껐는지 확인, sudo 로 실행했는지 확인")
        s.listen(1)
        return s

    def accept_loop(self):
        """듣는 소켓이 죽으면(블루투스 다시 시작 등) 다시 연결받을 수 없으므로 프로그램째 다시 켜지게 한다."""
        try:
            self._accept_forever()
        except Exception as e:
            say(f"접속 받기 오류로 다시 시작: {type(e).__name__} {e}")
        finally:
            self.on_fatal()

    def _accept_forever(self):
        while True:
            c, (addr, _) = self.s_ctrl.accept()
            known = self.hosts.label_of(addr) is not None
            if self.refused(addr):
                c.close()
                continue
            if not known and not self.pairing_open():
                say(f"등록 안 된 기기 {addr} 접속 → 끊음(설정판에서 '등록'을 누른 뒤 연결)")
                c.close()
                continue
            if known and self.pairing_open() and self.hosts.label_of(addr) != self.pair_label:
                say(f"{self.hosts.label_of(addr)} 접속 → '{self.pair_label}' 등록 중이라 끊음")
                c.close()
                continue
            if self.peer and self.peer.upper() != addr.upper():
                say(f"{self.hosts.label_of(addr) or addr} 접속 → 지금 {self.peer_name} 사용 중이라 끊음")
                c.close()
                continue
            say(f"제어 채널 연결: {addr}")
            self.s_intr.settimeout(10)   # 제어만 열고 인터럽트가 안 오면 10초 뒤 포기(다음 접속 받게)
            try:
                i, (addr2, _) = self.s_intr.accept()
            except socket.timeout:
                say(f"{addr}: 인터럽트 채널이 10초 안에 안 옴 → 끊고 다시 대기")
                c.close()
                continue
            finally:
                self.s_intr.settimeout(None)
            if addr2 != addr:
                say(f"인터럽트 채널 기기가 다름({addr2}) → 끊음")
                c.close(); i.close()
                continue
            if self.refused(addr) or (self.peer and self.peer.upper() != addr.upper()):     # 기다리는 사이 다른 기기에 붙었음
                close_socks(i, c)
                continue
            self._attach(c, i, addr)

    def ctrl_loop(self, c):
        """호스트가 보내는 HID 제어 요청에 답한다(내용은 기록만, 키 값 없음)."""
        try:
            while True:
                msg = c.recv(64)
                if not msg:
                    break
                t, p = msg[0] >> 4, msg[0] & 0x0F
                if t == 0x1 and p == 0x5:        # HID_CONTROL: VIRTUAL_CABLE_UNPLUG
                    say("호스트가 연결 해제(가상 케이블 뽑음)")
                    break
                elif t == 0x4 and (p & 0x3) != 0x1:   # GET_REPORT 인데 입력 보고서가 아니면 지원 안 함
                    c.send(bytes([0x03]))
                elif t == 0x4:                   # GET_REPORT(입력)
                    rid = msg[1] if len(msg) > 1 else hd.KEYBOARD_REPORT_ID
                    empty = {hd.KEYBOARD_REPORT_ID: hk.keyboard_report(),
                             hd.MOUSE_REPORT_ID: bytes([0xA1, hd.MOUSE_REPORT_ID, 0, 0, 0, 0, 0]),
                             hd.CONSUMER_REPORT_ID: bytes([0xA1, hd.CONSUMER_REPORT_ID, 0, 0])}
                    c.send(empty.get(rid, bytes([0x02])))   # 모르는 보고서 번호 → ERR_INVALID_REPORT_ID
                elif t == 0x6:                   # GET_PROTOCOL → 보고서 방식(1)
                    c.send(bytes([0xA0, 0x01]))
                elif t in (0x5, 0x7, 0x9):       # SET_REPORT / SET_PROTOCOL / SET_IDLE
                    c.send(bytes([0x00]))
                elif t == 0x8:                   # GET_IDLE
                    c.send(bytes([0xA0, 0x00]))
                else:
                    say(f"모르는 제어 요청 0x{msg[0]:02x}")
                    c.send(bytes([0x03]))        # ERR_UNSUPPORTED_REQUEST
        except OSError as e:
            say(f"제어 채널 끊김: {e}")
        self.drop(c)

    def intr_loop(self, i):
        """호스트 → 장치(LED 등). 내용은 무시하고 끊김만 감지."""
        try:
            while i.recv(64):
                pass
        except OSError:
            pass
        self.drop(i)

    def drop(self, sock):
        """sock 이 지금 연결의 것일 때만 정리(이미 새로 붙은 연결은 건드리지 않음)."""
        with self.lock:
            mine = sock in (self.ctrl, self.intr)
            socks, name = ((self.intr, self.ctrl), self.peer_name) if mine else ((sock,), None)
            if mine:
                self.ctrl = self.intr = self.peer = None
        close_socks(*socks)          # 닫기·알림은 오래 걸릴 수 있어 잠금 밖에서
        if mine:
            announce(f"연결 끊김: {name}")

    def send(self, report):
        sock = self.intr             # 잠금 밖에서 보내야 막혀 있을 때도 끊김 정리가 바로 됨
        if not sock or self.expect and not self.is_peer(self.expect):
            return False
        try:
            sock.send(report)
            return True
        except OSError:
            pass
        self.drop(sock)               # '뗌'이 빠진 채 이어 쓰지 않게 끊고 에어로 돌아감(끊기면 상대가 모두 뗀 것으로 봄)
        return False


def console(link, bridge):
    """t Enter=고정 시험 문자열, r Enter=원격/로컬 전환, q Enter=끝."""
    while True:
        try:
            line = input()
        except EOFError:
            return          # 터미널 없이(백그라운드) 실행 중 — 콘솔만 끄고 프로그램은 계속
        if ASK["on"].is_set():
            ASK["q"].put(line)
            continue
        cmd = line.strip().lower()
        if cmd == "q":
            break
        if cmd == "r":
            bridge.toggle = True
            continue
        if cmd != "t":
            continue
        if not link.send(hk.keyboard_report()):
            say("아직 연결 안 됨")
            continue
        for rep in hk.text_reports(TEST_TEXT):
            link.send(rep)
            time.sleep(0.02)
        say(f"보냄: '{TEST_TEXT}'")
    bridge.screen.restore()
    os._exit(0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", choices=["keyboard", "noio"], default="noio",
                    help="noio=숫자 없이 승인(기본, 설정판 '등록' 3분 안에만) / keyboard=맥 숫자를 에어 터미널에 입력")
    ap.add_argument("--name", default="MacBook Air Keyboard")
    ap.add_argument("--speed", type=float, default=1.6, help="트랙패드 포인터 속도(기본 1.6, 12-15 사용자: 더 빠르게)")
    ap.add_argument("--scroll-speed", type=float, default=1.0, help="두 손가락 스크롤 속도")
    ap.add_argument("--invert-scroll", action="store_true", help="스크롤 방향 반대로")
    args = ap.parse_args()
    if os.geteuid() != 0:
        sys.exit("sudo 로 실행하세요(PSM 17·19 와 기기 분류 설정에 필요)")

    dbus.mainloop.glib.threads_init()
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    path = adapter_path(bus)

    user = os.environ.get("SUDO_USER") or "root"
    pw = pwd.getpwnam(user)
    hosts = Hosts(HOSTS_FILE, os.path.join(pw.pw_dir, ".config", "air-hid", "hosts.json"), pw.pw_uid)
    say(f"에어키 리눅스판 {VERSION} 시작")
    say(f"등록된 기기: {', '.join(hosts.names()) or '없음'}")
    link = HidLink(hosts)
    link.listen()

    Profile(bus, PROFILE_PATH)
    pm = dbus.Interface(bus.get_object(BUS, "/org/bluez"), "org.bluez.ProfileManager1")
    pm.RegisterProfile(PROFILE_PATH, hd.HID_UUID, {
        "ServiceRecord": hd.sdp_record(args.name),
        "Role": "server",
        "RequireAuthentication": True,
        "RequireAuthorization": False,
    })
    say("HID SDP 레코드 등록")

    Agent(bus, AGENT_PATH, link, args.agent == "noio")
    am = dbus.Interface(bus.get_object(BUS, "/org/bluez"), "org.bluez.AgentManager1")
    am.RegisterAgent(AGENT_PATH, "KeyboardOnly" if args.agent == "keyboard" else "NoInputNoOutput")
    am.RequestDefaultAgent(AGENT_PATH)
    say(f"페어링 도우미 등록({args.agent})")

    props = setup_adapter(bus, path, args.name)
    link.on_discoverable = lambda on: set_discoverable(props, on)

    bridge = Bridge(link, announce, args.speed, args.scroll_speed, args.invert_scroll)
    state = State(link, bridge)
    bridge.on_tick = state.write
    state.remove()

    def stop():                  # 서비스가 꺼질 때(에어 종료·재설치) 화면 밝기를 되돌리고 끝냄
        bridge.screen.restore()
        state.remove()
        os._exit(0)

    def fatal():
        bridge.screen.restore()
        state.remove()
        os._exit(1)                  # systemd 가 5초 뒤 다시 켬(입력 독점은 꺼지면서 풀림)
    link.on_fatal = fatal
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, stop)
    threading.Thread(target=link.accept_loop, daemon=True).start()
    threading.Thread(target=bridge.run, daemon=True).start()
    threading.Thread(target=console, args=(link, bridge), daemon=True).start()
    say("명령: r Enter=원격/로컬 전환, t Enter=시험 문자열, q Enter=끝(Ctrl+C 도 됨)")
    try:
        GLib.MainLoop().run()
    except KeyboardInterrupt:
        bridge.screen.restore()


if __name__ == "__main__":
    main()
