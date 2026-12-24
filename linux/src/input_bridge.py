"""에어의 키보드·트랙패드·마우스(evdev, 내장 + USB 외장) → HID 보고서.

- 기본은 '로컬'(에어에서 그대로 씀). Ctrl+Option+₩ 로 '원격' ↔ '로컬' 전환(단축키는 설정판에서 바꿈 — shortcuts.py).
- 원격일 때만 장치를 독점(grab)해 에어 화면엔 입력이 안 가고 맥으로만 간다.
- 연결이 끊기면 자동으로 로컬로 돌아오고 독점을 푼다. 프로그램이 죽어도 커널이 독점을 푼다.
- 키 값은 화면·파일 어디에도 남기지 않는다.
"""
import os
import pwd
import select
import subprocess
import time

import evdev
from evdev import ecodes as E

import clip_type
import corner as cn
import keymap as km
import shortcuts as sc
from backlight import Backlight

BUS_VIRTUAL = 0x06      # 프로그램이 만든 가짜 입력 장치(제외)
CTRL = {"KEY_LEFTCTRL", "KEY_RIGHTCTRL"}
ALT = {"KEY_LEFTALT", "KEY_RIGHTALT"}


def signed(b):
    return b - 256 if b > 127 else b


def clamp(v):
    return max(-127, min(127, int(v)))


class Input:
    """열어 둔 입력 장치 하나. keys=키보드로 읽기, pointer=Trackpad·Mouse(없으면 None)."""

    def __init__(self, dev, keys, pointer):
        self.dev, self.keys, self.pointer = dev, keys, pointer


def classify(dev):
    """장치 종류 → (키보드인가, None|"pad"|"mouse"). 무선 수신기는 둘 다일 수 있음."""
    if dev.info.bustype == BUS_VIRTUAL:
        return False, None
    caps = dev.capabilities()
    keys = caps.get(E.EV_KEY, [])
    absolute = [a for a, _ in caps.get(E.EV_ABS, [])]
    pointer = None
    if E.ABS_X in absolute and E.ABS_Y in absolute and E.BTN_TOOL_FINGER in keys and E.BTN_TOOL_PEN not in keys:
        pointer = "pad"
    elif E.REL_X in caps.get(E.EV_REL, []) and E.BTN_LEFT in keys:
        pointer = "mouse"
    return E.KEY_A in keys or E.KEY_PLAYPAUSE in keys, pointer


class Keyboard:
    """os='mac': 오른쪽 ⌘ = Ctrl+Space(맥 '이전 입력 소스') / os='windows': 왼쪽 ⌘ = Ctrl, 오른쪽 ⌘ = 한/영(LANG1)."""

    def __init__(self, os_name="mac"):
        self.os = os_name
        self.mod = 0
        self.keys = []          # 누른 순서, 최대 6개
        self.consumer = 0

    def reset(self):
        self.mod, self.keys, self.consumer = 0, [], 0

    def report(self):
        k = (self.keys + [0] * 6)[:6]
        return bytes([0xA1, 0x01, self.mod, 0] + k)

    def consumer_report(self):
        return bytes([0xA1, 0x03, self.consumer & 0xFF, self.consumer >> 8])

    def handle(self, name, value):
        """value 1=누름 0=뗌 2=반복(무시 — 반복은 맥이 함). 보낼 보고서 목록을 돌려줌."""
        if value == 2:
            return []
        if name in ("KEY_RIGHTMETA", "KEY_HANGEUL"):      # HANGEUL = 외장 한글 키보드의 한/영
            if not value:
                return []
            if self.os == "windows":
                return [bytes([0xA1, 0x01, self.mod, 0, 0x90, 0, 0, 0, 0, 0]), self.report()]
            return [bytes([0xA1, 0x01, self.mod | 0x01, 0, 0x2C, 0, 0, 0, 0, 0]), self.report()]
        if name == "KEY_LEFTMETA" and self.os == "windows":
            name = "KEY_LEFTCTRL"          # 윈도우에선 ⌘C·⌘V 그대로 쓰게
        if name in km.MODIFIERS:
            bit = km.MODIFIERS[name]
            self.mod = self.mod | bit if value else self.mod & ~bit
            return [self.report()]
        if name in km.KEYS:
            u = km.KEYS[name]
            if value and u not in self.keys:
                self.keys.append(u)
            elif not value and u in self.keys:
                self.keys.remove(u)
            return [self.report()]
        if name in km.CONSUMER:
            self.consumer = km.CONSUMER[name] if value else 0
            return [self.consumer_report()]
        return []


class Trackpad:
    """bcm5974 절대좌표 → 상대 이동. 한 손가락=이동, 두 손가락=스크롤, 누르기=클릭(두 손가락이면 오른쪽)."""

    def __init__(self, dev, speed=1.0, scroll_speed=1.0, invert_scroll=False):
        ax = dict(dev.capabilities()[E.EV_ABS])
        self.w = max(1, ax[E.ABS_X].max - ax[E.ABS_X].min)
        self.h = max(1, ax[E.ABS_Y].max - ax[E.ABS_Y].min)
        self.speed, self.scroll_speed = speed, scroll_speed
        self.sign = -1 if invert_scroll else 1
        self.boost = 1.0             # 조작 중인 기기의 스크롤 속도(Bridge 가 정함)
        self.nx = self.ny = None     # 마지막 좌표. 커널은 바뀐 축만 알려 주므로 reset 에서 지우지 않음
        self.reset()

    def reset(self):
        self.x = self.y = None
        self.fingers = 0
        self.buttons = 0
        self.down = set()       # 지금 눌린 BTN_TOOL_* / BTN_TOUCH
        self.acc_v = self.acc_h = 0.0
        self.rx = self.ry = 0.0

    def _fingers(self, dev_keys=None):
        dev_keys = self.down if dev_keys is None else dev_keys
        for code, n in ((E.BTN_TOOL_QUINTTAP, 5), (E.BTN_TOOL_QUADTAP, 4), (E.BTN_TOOL_TRIPLETAP, 3),
                        (E.BTN_TOOL_DOUBLETAP, 2), (E.BTN_TOOL_FINGER, 1)):
            if code in dev_keys:
                return n
        return 0

    def handle(self, ev):
        """ev 하나 처리. SYN 에서 보낼 마우스 보고서 목록을 돌려줌."""
        if ev.type == E.EV_KEY and ev.code == E.BTN_RIGHT:      # 오른쪽 버튼이 따로 있는 노트북
            self.buttons = 0x02 if ev.value else 0
            return [self.report(0, 0, 0, 0)]
        if ev.type == E.EV_KEY and ev.code != E.BTN_LEFT:
            (self.down.add if ev.value else self.down.discard)(ev.code)
            return []
        if ev.type == E.EV_ABS and ev.code == E.ABS_X:
            self.nx = ev.value
        elif ev.type == E.EV_ABS and ev.code == E.ABS_Y:
            self.ny = ev.value
        elif ev.type == E.EV_KEY and ev.code == E.BTN_LEFT:
            if ev.value:
                self.buttons = 0x02 if self._fingers() >= 2 else 0x01
            else:
                self.buttons = 0
            return [self.report(0, 0, 0, 0)]
        elif ev.type == E.EV_SYN and ev.code == E.SYN_REPORT:
            return self._frame(self.down)
        return []

    def _frame(self, dev_keys):
        f = self._fingers(dev_keys)
        touching = E.BTN_TOUCH in dev_keys and f > 0 and self.nx is not None and self.ny is not None
        if not touching or f != self.fingers or self.x is None:
            # 손가락 수가 바뀌면 기준점만 새로 잡음(튀지 않게)
            self.fingers = f if touching else 0
            self.x, self.y = (self.nx, self.ny) if touching else (None, None)
            self.acc_v = self.acc_h = 0.0
            return []
        dx, dy = self.nx - self.x, self.ny - self.y
        self.x, self.y = self.nx, self.ny
        if f == 1:
            return self._move(dx, dy)
        if f == 2:
            return self._scroll(dx, dy)
        return []

    def _move(self, dx, dy):
        k = 900.0 / self.w * self.speed                # 패드 가로 전체 ≈ 900 화소
        mx, my = dx * k, dy * k
        v = (mx * mx + my * my) ** 0.5
        acc = 1.0 + min(1.5, v / 12.0)                 # 빨리 밀수록 조금 더 멀리
        self.rx += mx * acc
        self.ry += my * acc
        ix, iy = int(self.rx), int(self.ry)
        self.rx -= ix
        self.ry -= iy
        out = []
        while ix or iy:
            sx, sy = clamp(ix), clamp(iy)
            out.append(self.report(sx, sy, 0, 0))
            ix, iy = ix - sx, iy - sy
        return out

    def _scroll(self, dx, dy):
        step = self.h / 40.0 / self.scroll_speed / self.boost    # 패드 세로 전체 ≈ 40칸
        self.acc_v += dy / step
        self.acc_h += dx / step
        v, h = int(self.acc_v), int(self.acc_h)
        self.acc_v -= v
        self.acc_h -= h
        if not v and not h:
            return []
        return [self.report(0, 0, clamp(v * self.sign), clamp(-h * self.sign))]

    def report(self, dx, dy, wheel, pan):
        return bytes([0xA1, 0x02, self.buttons, dx & 0xFF, dy & 0xFF, wheel & 0xFF, pan & 0xFF])


class Mouse:
    """일반 마우스(상대 이동) → 마우스 보고서. 움직임은 SYN 에서 한 번에 보냄."""
    BUTTONS = {E.BTN_LEFT: 0x01, E.BTN_RIGHT: 0x02, E.BTN_MIDDLE: 0x04}

    def __init__(self, sign=1):
        self.sign = sign
        self.reset()

    def reset(self):
        self.buttons = 0
        self.move = {E.REL_X: 0, E.REL_Y: 0, E.REL_WHEEL: 0, E.REL_HWHEEL: 0}

    def handle(self, ev):
        if ev.type == E.EV_REL and ev.code in self.move:
            self.move[ev.code] += ev.value
        elif ev.type == E.EV_KEY and ev.code in self.BUTTONS:
            bit = self.BUTTONS[ev.code]
            self.buttons = self.buttons | bit if ev.value else self.buttons & ~bit
            return [self.report(0, 0, 0, 0)]
        elif ev.type == E.EV_SYN and ev.code == E.SYN_REPORT:
            left = [self.move[c] for c in (E.REL_X, E.REL_Y, E.REL_WHEEL, E.REL_HWHEEL)]
            left[2], left[3] = left[2] * self.sign, left[3] * self.sign
            self.move = dict.fromkeys(self.move, 0)
            out = []
            while any(left):
                part = [clamp(v) for v in left]
                out.append(self.report(*part))
                left = [v - p for v, p in zip(left, part)]
            return out
        return []

    def report(self, dx, dy, wheel, pan):
        return bytes([0xA1, 0x02, self.buttons, dx & 0xFF, dy & 0xFF, wheel & 0xFF, pan & 0xFF])


class Tune:
    """기기별 커서 속도·스크롤 속도·스크롤 반대(윈도우판 Hooks 의 Pace·ScrollRate·Reverse 와 같게). 보낼 마우스 보고서에 덧씌운다.
    한 칸이 안 되는 스크롤 몫은 모아 두되, 방향이 바뀌면 버린다(윈도우판 Outbox.Same)."""

    def __init__(self, speed=100, scroll=100, reverse=False):
        self.pace = cn.Pace(speed)
        self.k, self.sign = scroll / 100, -1 if reverse else 1
        self.rw = self.rp = 0.0

    def plain(self):
        return self.pace.percent == 100 and self.k == 1 and self.sign == 1

    def _roll(self, rest, v):
        v *= self.sign
        if rest and (rest > 0) != (v > 0):
            rest = 0.0
        rest += v * self.k
        n = int(rest)
        return n, rest - n

    def apply(self, rep, held, scroll=True):
        """(보낼 보고서들, 보낸 가로, 세로). 버튼만 바뀐 보고서는 그대로 하나.
        scroll=False: 스크롤 속도는 이미 넣은 것(트랙패드는 칸으로 자르기 전에 Trackpad.boost 로) — 방향만 바꿈."""
        dx, dy, w, p = (signed(b) for b in rep[3:7])
        if self.plain():
            return [rep[:2] + bytes([held]) + rep[3:]], dx, dy
        if dx or dy:
            dx, dy = self.pace.scale(dx, dy)
        if not scroll:
            w, p = w * self.sign, p * self.sign
        if w and scroll:
            w, self.rw = self._roll(self.rw, w)
        if p and scroll:
            p, self.rp = self._roll(self.rp, p)
        left, out, moved = [dx, dy, w, p], [], any(rep[3:7])
        if not moved:
            return [rep[:2] + bytes([held]) + rep[3:]], 0, 0
        while any(left):
            part = [clamp(v) for v in left]
            out.append(bytes([rep[0], rep[1], held] + [v & 0xFF for v in part]))
            left = [v - q for v, q in zip(left, part)]
        return out, dx, dy


class Bridge:
    tune = Tune()                # 조작 중인 기기의 속도(시험에서 __init__ 없이 만들어도 되게, 100%면 바꾸지 않음)
    watch_zones = watch_cfg = None   # 도우미에 알린 볼 자리와 그때의 설정
    push = watcher = None        # 아래 __init__ 설명 참고(시험에서 __init__ 없이 만들어도 되게)
    remote = False
    corner_quiet = 0.0           # 이때까지는 모서리 신호를 무시(돌아온 직후 늦게 온 옛 신호)

    def __init__(self, link, say, speed=1.0, scroll_speed=1.0, invert_scroll=False):
        self.link, self.say = link, say
        self.pad_opts = (speed, scroll_speed, invert_scroll)
        self.kbd = Keyboard()
        self.screen = Backlight()
        print(f"화면 밝기 장치: {self.screen.path or '없음'}", flush=True)
        self.remote = False
        self.remote_addr = None  # 조작을 시작한 기기 — 다른 기기가 붙으면 돌아옴
        self.toggle = False      # 터미널 r — 입력 스레드에서 처리하려고 표시만
        self.on_tick = lambda: None
        self.inputs = {}         # 장치 경로 → Input
        self.ignored = {}        # 안 쓰는 장치 경로 → 만들어진 시각(다시 꽂으면 새로 봄)
        self.next_scan = 0.0
        # 원격 조종 파일: 에어 사용자(sudo 부른 사람)가 ~/.air-hid-cmd 에 remote/local 을 쓰면 전환(ssh 로도 가능)
        user = os.environ.get("SUDO_USER") or "root"
        self.user = user
        self.cmd_uid = pwd.getpwnam(user).pw_uid
        self.cmd_file = os.path.join(pwd.getpwnam(user).pw_dir, ".air-hid-cmd")
        self.held = set()        # 전환 단축키 판단용(이름만, 기록 안 함)
        self.pending = None      # (할 일, 눌린 키들) — 단축키를 다 뗀 뒤 전환(눌린 채 독점하면 에어에 키가 눌린 채 남음)
        self.push = None         # 조작 중인 기기에서 모서리로 길게 밀어 돌아오기(안 쓰면 None)
        self.watcher, self.watch_next = None, 0.0    # 에어 커서가 모서리에 머무는지 보는 도우미(사용자 권한)
        self.watch_wait, self.watch_born = 5, 0.0     # 화면에 로그인하기 전이면 곧 끝나므로 다시 띄우는 간격을 늘림
        self.keys_file = sc.path_for(pwd.getpwnam(user).pw_dir)
        self.cfg, self.cfg_sig = None, ()
        self._load_cfg()
        self.scan()
        print(", ".join(f"{n} = {sc.text(k)}" for k, n in sc.key_map(self.cfg).items()) + ". 지금은 로컬", flush=True)

    def set_remote(self, on, why="", addr=None):
        """why=None 이면 알리지 않음(기기를 바꾸는 중). addr=고른 기기(그사이 다른 기기가 붙었으면 넘어가지 않음)"""
        if on == self.remote:
            return
        if on:
            if not self.link.connected() and not self.link.reconnect():
                self.say("연결된 기기가 없어요 — 그 기기의 블루투스가 켜져 있는지 확인하세요")
                return
            peer = self.link.peer
            if addr and (peer or "").upper() != addr.upper():
                self.say("그사이 다른 기기가 연결됐어요 — 다시 골라 주세요")
                return
            if not peer or self.link.hosts.label_of(peer) is None:      # 확인 전인 새 기기에는 입력을 보내지 않음
                self.say("등록을 마친 기기만 조작할 수 있어요 — 설정판에서 확인해 주세요")
                return
            if not self._wait_released():
                self.say("눌려 있는 키나 버튼이 있어요 — 모두 떼고 다시 해 주세요")
                return
        else:
            self._release_all()
            self.pending = None      # 저절로 돌아온 뒤 남은 단축키로 다시 넘어가지 않게
        for inp in list(self.inputs.values()):
            try:
                inp.dev.grab() if on else inp.dev.ungrab()
            except OSError:
                pass
        self.remote = on
        self.remote_addr = self.link.expect = peer if on else None
        if on:
            self._drain()
            label = self.link.hosts.label_of(self.link.peer)
            dev = sc.device(sc.load(self.keys_file, self.cmd_uid), label)
            self._release_all()
            self.kbd.os = dev["os"] if dev else "mac"
            self.push = cn.Push(cn.back(dev["corner"])) if dev and "corner" in dev else None
            self.tune = Tune(*sc.tune_of(dev))
            self.screen.dim()
        else:
            self.push = None
            self._tell_watcher(b"reset\n")          # 모서리로 돌아왔을 때 바로 또 넘어가지 않게
            self._corner_read(act=False)               # 이미 와 있던 옛 신호는 버림
            self.corner_quiet = time.monotonic() + 0.5
            self.screen.restore()
        if why is not None:
            who = self.link.peer_name or "기기"
            back = sc.text(self.cfg["local"]) + (f" 또는 {cn.toward(self.push.corner)} 길게 밀기" if self.push else "")
            self.say((f"🟢 '{who}' 조작 중 — 돌아오기: {back}, 복사한 글 넣기: {sc.PASTE_TEXT}" if on else "⚪ 에어로 돌아왔어요") + (f" ({why})" if why else ""))

    def _wait_released(self, limit=2.0):
        """키·버튼을 누른 채 독점하면 에어에 눌린 채 남으므로 다 뗄 때까지 잠깐 기다린다(트랙패드에 얹은 손가락은 괜찮음)."""
        end = time.monotonic() + limit
        while True:
            down = False
            for inp in self.inputs.values():
                try:
                    down |= any(k < E.BTN_MISC or E.BTN_LEFT <= k <= E.BTN_TASK or k >= E.KEY_OK for k in inp.dev.active_keys())
                except OSError:
                    pass
            if not down or time.monotonic() > end:
                return not down
            time.sleep(0.03)

    def _drain(self):
        """연결을 기다리는 동안 에어에서 친 것이 상대 기기로 뒤늦게 가지 않게 버린다."""
        for inp in self.inputs.values():
            try:
                for _ in range(200):           # 한 번에 일부만 읽히므로 빌 때까지(끝없이 돌지는 않게)
                    if not list(inp.dev.read()):
                        break
            except OSError:                    # 다 비었거나(BlockingIOError) 빠진 장치
                pass
            if inp.pointer:
                inp.pointer.reset()
        self.held.clear()
        self.pending = None

    def scan(self):
        """꽂고 뺀 USB 키보드·마우스를 반영(2초마다)."""
        self.next_scan = time.monotonic() + 2
        paths = evdev.list_devices()
        self.ignored = {p: t for p, t in self.ignored.items() if p in paths}
        for path in paths:
            if path in self.inputs:
                continue
            try:
                made = os.stat(path).st_ctime_ns
                if self.ignored.get(path) == made:
                    continue
                dev = evdev.InputDevice(path)
                keys, pointer = classify(dev)
                if pointer:
                    pointer = Trackpad(dev, *self.pad_opts) if pointer == "pad" else Mouse(-1 if self.pad_opts[2] else 1)
            except OSError:              # 꽂자마자 뺀 경우도
                continue
            if not keys and not pointer:
                dev.close()
                self.ignored[path] = made
                continue
            if self.remote:
                try:
                    dev.grab()
                except OSError:
                    pass
            self.inputs[path] = Input(dev, keys, pointer)
            print(f"입력 장치: {dev.name} ({path})", flush=True)

    def unplugged(self, path):
        """뺀 장치 정리. 누른 채 빠졌을 수 있어 눌린 키를 모두 뗀다."""
        inp = self.inputs.pop(path)
        try:
            inp.dev.close()
        except OSError:
            pass
        self.held.clear()
        self.pending = None
        if self.remote:
            self._release_all()
        print(f"입력 장치 빠짐: {path}", flush=True)

    def use(self, label):
        addr = self.link.hosts.addr(label)
        if not addr:
            self.say(f"'{label}' 은 아직 등록 안 됨 — 바탕화면 '에어 키보드'에서 등록하세요")
            return
        if self.remote:
            if (self.link.peer or "").upper() == addr:
                return
            self.set_remote(False, None)     # 연결을 기다리는 동안(길면 16초) 에어를 쓸 수 있게 먼저 돌려줌
        if not self.link.switch_to(addr):
            self._drain()
            self.say(f"'{label}' 연결 실패 — 그 기기의 블루투스가 켜져 있는지 확인하세요")
            return
        self.set_remote(True, addr=addr)

    def _release_all(self):
        self.kbd.reset()
        self.link.send(self.kbd.report())
        self.link.send(self.kbd.consumer_report())
        self.link.send(bytes([0xA1, 0x02, 0, 0, 0, 0, 0]))
        for inp in self.inputs.values():
            if inp.pointer:
                inp.pointer.reset()
                if isinstance(inp.pointer, Trackpad):       # 이미 얹은 손가락은 커널이 다시 알려 주지 않음
                    inp.pointer.down = {k for k in self._pressed(inp) if k >= E.BTN_MISC and k != E.BTN_LEFT}

    @staticmethod
    def _pressed(inp):
        try:
            return inp.dev.active_keys()
        except OSError:
            return []

    def _shortcut(self, name, value):
        """Ctrl+Option+설정한 키 → 기기 이름 또는 sc.LOCAL(아니면 None)."""
        if value != 1 or not (self.held & CTRL and self.held & ALT):
            return None
        if self.remote and name == sc.PASTE_KEY:
            return sc.PASTE
        return sc.key_map(self.cfg).get(name)

    # ---- 모서리

    def _corners(self):
        """모서리를 쓰는 기기가 있으면 도우미를 띄워 두고(죽으면 5초 뒤 다시), 없으면 끈다."""
        want = any("corner" in d for d in self.cfg["devices"])
        if self.watcher and self.watcher.poll() is not None:
            self._stop_watcher()                        # 스스로 끝남(로그인 전 등)
        elif self.watcher and not want:
            self._stop_watcher(quiet=True)              # 모서리를 다 끔 — 실패가 아님
        if want and not self.watcher and time.monotonic() >= self.watch_next:
            try:
                self.watcher = cn.start(self.user)
                self.watch_born, self.watch_zones = time.monotonic(), None
            except (OSError, KeyError, subprocess.SubprocessError) as e:
                self._again(f"모서리 도우미를 못 띄움({type(e).__name__})")
        zones = [d["corner"] for d in self.cfg["devices"] if "corner" in d and self.link.hosts.addr(d["name"])]   # 등록 안 된 기기 자리가 다른 자리를 가리지 않게
        if self.watcher and (zones != self.watch_zones or self.cfg is not self.watch_cfg):   # 설정이 바뀔 때만 볼 자리를 다시 알림
            self.watch_zones, self.watch_cfg = zones, self.cfg
            self._tell_watcher(("zones " + " ".join(map(str, zones)) + "\n").encode())      # 도우미는 머문 시간을 처음부터 다시 셈
            self._corner_read(act=False)                    # 옛 설정으로 센 신호는 버림(이미 왔거나, 도우미가 읽기 전 곧 올 것까지)
            self.corner_quiet = max(self.corner_quiet, time.monotonic() + 0.3)

    def _again(self, why):
        """도우미가 안 됨 — 다시 띄울 때까지 기다리는 시간을 되풀이할수록 늘림(5초 → 최대 60초)"""
        print(f"{why} — {self.watch_wait}초 뒤 다시", flush=True)
        self.watch_next = time.monotonic() + self.watch_wait
        self.watch_wait = min(60, self.watch_wait * 2)

    def _stop_watcher(self, quiet=False):
        """표준 입력을 닫으면 도우미가 스스로 끝남. 입력을 오래 멈추지 않게 짧게만 기다리고, 안 끝나면 강제로."""
        w, self.watcher = self.watcher, None
        early = not quiet and time.monotonic() - self.watch_born <= 30
        if not early:
            self.watch_wait, self.watch_next = 5, 0.0
        for f in (w.stdin, w.stdout):
            try:
                f.close()
            except OSError:
                pass
        try:
            w.wait(0.2)
        except subprocess.TimeoutExpired:
            w.kill()                     # 거둬들이는 것은 파이썬이 나중에(도우미는 입력이 닫혀 스스로 끝남)
        if early:
            self._again(f"모서리 도우미가 곧바로 끝남(코드 {w.returncode})")

    def _tell_watcher(self, msg):
        try:
            self.watcher.stdin.write(msg)
            self.watcher.stdin.flush()
        except (AttributeError, OSError):    # 없거나 끝남 — 다음 차례에 다시 띄움
            pass

    def _corner_read(self, act=True):
        """도우미가 알린 모서리. 여러 개가 쌓였으면 마지막 것만(act=False 면 버리기만)."""
        if not self.watcher:
            return
        try:
            data = os.read(self.watcher.stdout.fileno(), 256)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            self._stop_watcher()
            return
        last = [int(p) for p in data.split() if p.isdigit()][-1:]
        if act and last:
            self._corner_hit(last[0])

    def _corner_hit(self, c):
        """에어 커서가 모서리에 머묾 → 그 모서리를 쓰는 등록된 기기로. 키·버튼을 누르는 중이면 넘어가지 않음."""
        before = self.cfg
        self._load_cfg()
        if self.cfg is not before:      # 기다리는 사이 설정판에서 바꿨으면 옛 설정으로 센 신호는 버림(같은 자리를 다른 기기에 줬을 수도)
            return
        d = sc.at_corner(self.cfg, c)
        if (self.remote or not d or time.monotonic() < self.corner_quiet or self.held or self.pending or self._buttons() or not self.link.hosts.addr(d["name"])
                or self.link.pairing_open() or self.link.pending):         # 등록하는 중에는 끊지 않음
            return
        print(f"{cn.label(c)}로 넘어감", flush=True)
        self.use(d["name"])

    def _buttons(self):
        held = 0                        # 마우스로 끄는 중에 트랙패드를 건드려도 버튼이 안 풀리게 합침
        for other in self.inputs.values():
            held |= other.pointer.buttons if other.pointer else 0
        return held

    # ---- 복사한 글 넣기

    def paste(self):
        """에어에서 복사해 둔 글을 상대 기기에 대신 쳐 준다. 글 내용은 어디에도 남기지 않는다."""
        try:
            text = clip_type.read(self.user)
        except (OSError, ValueError, subprocess.SubprocessError):
            self.say("복사한 글을 읽지 못했어요")
            return
        if not text:
            self.say("복사한 글이 없어요(그림과 파일은 넣을 수 없어요)")
        elif len(text) > clip_type.MAX:
            self.say(f"글이 너무 길어요 — 한 번에 {clip_type.MAX}자까지 넣을 수 있어요")
        else:
            strokes, skipped = clip_type.plan(text)
            self.say("복사한 글을 넣는 중 — 아무 키나 누르면 멈춰요")
            self._drain()                    # 읽는 동안 누른 키로 바로 멈추지 않게
            if self._type(strokes):
                self.say("복사한 글을 다 넣었어요" + (f"(넣을 수 없는 글자 {skipped}개는 뺐어요)" if skipped else ""))
            elif self.link.connected():
                self.say("글 넣기를 멈췄어요")
            self._release_all()

    def _type(self, strokes):
        """다 치면 True, 키를 누르거나 연결이 끊기면 False."""
        for k in strokes:
            if k is clip_type.TOGGLE:
                reps, rest = self.kbd.handle("KEY_HANGEUL", 1), 0.25       # 입력 언어가 바뀔 시간
            else:
                reps, rest = [bytes([0xA1, 0x01, k[0], 0, k[1], 0, 0, 0, 0, 0]), self.kbd.report()], 0.01
            for rep, wait in zip(reps, (0.01, rest)):
                if not self.link.send(rep) or self._key_pressed(wait):
                    return False
        return True

    def _key_pressed(self, wait):
        """wait 초 동안 쉬면서 새로 누른 키가 있는지 본다. 그동안의 입력은 보내지 않고, 눌림 상태만 따라간다."""
        end, hit = time.monotonic() + wait, False
        while True:
            fds = {inp.dev.fd: inp for inp in self.inputs.values()}
            r, _, _ = select.select(list(fds), [], [], max(0, end - time.monotonic()))
            for fd in r:
                try:
                    events = list(fds[fd].dev.read())
                except BlockingIOError:
                    continue
                except OSError:               # 뺀 장치는 다음 _step 이 정리
                    return True
                for ev in events:
                    if ev.type == E.EV_KEY and (ev.code < E.BTN_MISC or ev.code >= E.KEY_OK) and fds[fd].keys:
                        name = E.KEY.get(ev.code)
                        name = name[0] if isinstance(name, list) else name
                        if ev.value == 1:
                            self.held.add(name)
                            hit = True
                        elif ev.value == 0:
                            self.held.discard(name)
                    elif fds[fd].pointer:
                        fds[fd].pointer.handle(ev)
            if hit or time.monotonic() >= end:
                return hit

    def run(self):
        """이 스레드만 죽으면 입력을 독점한 채 먹통이 되므로, 문제가 생기면 프로그램째 끝내 systemd 가 다시 켜게 한다."""
        try:
            while True:
                self._step()
        except Exception as e:      # 종류와 자리만 남김(내용에 입력이 섞이지 않게)
            at = e.__traceback__
            while at.tb_next:
                at = at.tb_next
            print(f"입력 처리 오류로 다시 시작: {type(e).__name__} {os.path.basename(at.tb_frame.f_code.co_filename)}:{at.tb_lineno}", flush=True)
        finally:
            self.screen.restore()
            os._exit(1)

    def _step(self):
        if time.monotonic() >= self.next_scan:
            self.scan()
        if self.remote and not self.link.is_peer(self.remote_addr or ""):     # 끊겼거나 그사이 다른 기기가 붙음
            self.set_remote(False, "연결 끊김")
        self._load_cfg()
        self._check_cmd_file()
        if self.toggle:
            self.toggle = False
            self.set_remote(not self.remote, "터미널 r")
        self.on_tick()
        self._corners()
        fds = {inp.dev.fd: path for path, inp in self.inputs.items()}
        w = self.watcher.stdout.fileno() if self.watcher else None
        r, _, _ = select.select(list(fds) + ([w] if w is not None else []), [], [], 1.0)
        for fd in r:
            if fd == w:
                if self.watcher:
                    self._corner_read()
                continue
            inp = self.inputs.get(fds[fd])
            if not inp:
                continue
            try:
                events = list(inp.dev.read())
            except BlockingIOError:
                continue
            except OSError:
                self.unplugged(fds[fd])
                continue
            for ev in events:
                self._event(inp, ev)

    def _load_cfg(self):
        """트랙패드를 움직이면 1초에 100번쯤 불리므로 파일이 바뀌었을 때만 읽는다."""
        try:
            st = os.lstat(self.keys_file)
            sig = (st.st_mtime_ns, st.st_ino, st.st_size)
        except OSError:
            sig = None
        if sig != self.cfg_sig:
            self.cfg, self.cfg_sig = sc.load(self.keys_file, self.cmd_uid), sig
            if self.remote:              # 조작 중에 설정판에서 자리·속도를 바꾸면 바로
                label = self.link.hosts.label_of(self.link.peer or "")
                dev = sc.device(self.cfg, label) if label else None
                c = cn.back(dev["corner"]) if dev and "corner" in dev else None
                if (self.push.corner if self.push else None) != c:
                    self.push = cn.Push(c) if c is not None else None
                if sc.tune_of(dev) != (self.tune.pace.percent, round(self.tune.k * 100), self.tune.sign < 0):
                    self.tune = Tune(*sc.tune_of(dev))

    def _check_cmd_file(self):
        if not os.path.lexists(self.cmd_file):
            return
        try:
            cmd = sc.read_user_file(self.cmd_file, self.cmd_uid, 200).strip()
        except (OSError, ValueError):
            cmd = ""
        try:
            os.remove(self.cmd_file)
        except OSError:
            pass
        if cmd in ("remote", "local"):
            self.set_remote(cmd == "remote", "버튼")
        elif cmd == "cancel":
            self.link.end_pairing()
        what, _, name = cmd.partition(":")
        if what in ("approve", "reject") and name.isdigit():
            (self.link.approve if what == "approve" else self.link.reject)(ask=int(name))
        if what == "forget":
            self.link.forget(name)
        elif what in ("use", "pair"):
            if not sc.device(self.cfg, name):
                self.say("목록에 없는 기기예요 — 바탕화면 '에어 키보드'에서 확인하세요")
            elif what == "use":
                self.use(name)
            else:
                if self.remote:
                    self.set_remote(False, None)
                self.link.start_pairing(name)
                self._drain()

    def _event(self, inp, ev):
        if ev.type == E.EV_SYN and ev.code == E.SYN_DROPPED:      # 밀려서 신호가 빠짐 → '뗌'을 놓쳤을 수 있으니 모두 뗌
            before = {p: i.pointer.buttons for p, i in self.inputs.items() if i.pointer}
            if self.remote:
                self._release_all()
            for p, i in self.inputs.items():        # 누른 채인 버튼은 그대로(끄는 중에 밀어도 돌아오지 않게)
                if i.pointer:
                    down = self._pressed(i)
                    if isinstance(i.pointer, Mouse):
                        i.pointer.buttons = sum(bit for code, bit in Mouse.BUTTONS.items() if code in down)
                    elif E.BTN_LEFT in down or E.BTN_RIGHT in down:     # 두 손가락으로 누른 오른쪽 클릭은 그대로
                        i.pointer.buttons = before[p] or (0x02 if E.BTN_RIGHT in down else 0x01)
                    else:
                        i.pointer.buttons = 0
            names = [E.KEY.get(k) for i in self.inputs.values() if i.keys for k in self._pressed(i)]
            self.held = {n[0] if isinstance(n, list) else n for n in names if n}
            self.pending = None
            if self.push:
                self.push.restart()
            return
        button = ev.type == E.EV_KEY and E.BTN_MISC <= ev.code < E.KEY_OK      # 마우스 버튼·손가락 수
        if inp.keys and ev.type == E.EV_KEY and not button:
            name = E.KEY.get(ev.code)
            name = name[0] if isinstance(name, list) else name
            if not name:
                return
            if ev.value == 1:
                self.held.add(name)
                if self.push:
                    self.push.restart()          # 상대 모서리에서 친 뒤 조금 밀었다고 돌아오지 않게
            elif ev.value == 0:
                self.held.discard(name)
            action = self._shortcut(name, ev.value)
            if action:
                self.pending = (action, {name} | (self.held & (CTRL | ALT)))
                return
            if self.pending and not self.pending[1] & self.held:
                if self.remote:          # 마지막 뗌도 보내야 상대 기기에 Ctrl·Option 이 눌린 채 남지 않음
                    for rep in self.kbd.handle(name, ev.value):
                        self.link.send(rep)
                action, self.pending = self.pending[0], None
                if action == sc.PASTE:
                    if self.remote:
                        self.paste()
                elif action == sc.LOCAL:
                    self.set_remote(not self.remote, "단축키")
                else:
                    self.use(action)
                return
            if self.remote:
                for rep in self.kbd.handle(name, ev.value):
                    self.link.send(rep)
        elif inp.pointer:
            if isinstance(inp.pointer, Trackpad):
                inp.pointer.boost = self.tune.k if self.remote else 1.0     # 트랙패드 스크롤은 칸으로 자르기 전에 기기별 속도를
            reps = inp.pointer.handle(ev)       # 손가락 상태는 로컬일 때도 따라감
            if self.remote:
                held = self._buttons()
                busy, sx, sy, hx, hy = bool(self.held or held or self.pending), 0, 0, 0, 0
                pad = isinstance(inp.pointer, Trackpad)
                for rep in reps:
                    out, dx, dy = self.tune.apply(rep, held, scroll=not pad)     # 기기별 속도
                    for one in out:
                        self.link.send(one)
                    sx, sy, hx, hy = sx + dx, sy + dy, hx + signed(rep[3]), hy + signed(rep[4])
                # 한 번 움직인 것은(보고서 여러 개로 나뉘어도) 한 번에 셈. 버튼을 누르면(이동 0) 다시 셈, 스크롤만 한 것은 셈에 넣지 않음
                if self.push and reps and (hx or hy or busy) and self.push.move(sx, sy, busy, int(time.monotonic() * 1000), (hx, hy)):   # 더 민 거리는 손 거리로
                    self.set_remote(False, "모서리")
