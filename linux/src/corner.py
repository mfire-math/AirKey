"""화면 끝(모서리·가장자리)으로 넘어가기·돌아오기와 기기별 커서 속도.
규칙은 윈도우판 Core.cs 의 Corner·CornerWatch·CornerPush·Pace 와 같아야 한다(한쪽을 고치면 둘 다). 위치 직접(AbsCursor)은 리눅스에 없음.

- 넘어가기: 에어 커서가 화면 모서리나 가장자리에 1.2초 머물면. 커서 자리는 에어 화면(사용자 것)에서만 보이므로
  본 프로그램(관리자)이 이 파일을 사용자 권한으로 따로 띄우고, 이 파일은 넘어갈 자리 번호만 한 줄씩 알려 준다.
  볼 자리는 본 프로그램이 표준 입력으로 'zones 0 4' 처럼 알려 준다(받기 전에는 네 모서리).
- 돌아오기: 상대 기기에서 같은 모서리(가장자리면 반대쪽 가장자리) 쪽으로 길게 밀면. 상대 커서 자리는 알 수 없어 민 거리로 셈한다.
"""
import os
import sys

NAMES = ["왼쪽 위", "오른쪽 위", "왼쪽 아래", "오른쪽 아래", "왼쪽", "오른쪽", "위", "아래"]   # 0~3 모서리, 4~7 가장자리(변)
COUNT = 8
CORNERS = (0, 1, 2, 3)


def is_edge(c):
    return c >= 4


def left(c):
    return c in (0, 2, 4)


def right(c):
    return c in (1, 3, 5)


def top(c):
    return c in (0, 1, 6)


def bottom(c):
    return c in (2, 3, 7)


def label(c):
    """예: 왼쪽 위 모서리, 왼쪽 가장자리"""
    return NAMES[c] + (" 가장자리" if is_edge(c) else " 모서리")


def toward(c):
    """예: 왼쪽 위로, 오른쪽으로"""
    return NAMES[c] + ("으로" if NAMES[c].endswith("쪽") else "로")


def back(c):
    """상대 기기에서 돌아오는 자리: 모서리는 그대로, 변은 반대쪽 변(옆에 놓인 화면처럼)"""
    return {4: 5, 5: 4, 6: 7, 7: 6}.get(c, c)


def _on(edge, corner):
    return (left, right, top, bottom)[edge - 4](corner)


def clash(a, b):
    """두 기기가 함께 쓸 수 없는 자리인지(같은 자리, 또는 변과 그 변 위의 모서리)"""
    return a == b or (is_edge(a) != is_edge(b) and (_on(a, b) if is_edge(a) else _on(b, a)))


def _at_corner(screens, x, y, reach, c):
    sx, sy, w, h = min(screens, key=lambda s: (s[0] if left(c) else -(s[0] + s[2]), s[1] if top(c) else -(s[1] + s[3])))
    cx, cy = (sx if left(c) else sx + w - 1), (sy if top(c) else sy + h - 1)
    return abs(x - cx) <= reach and abs(y - cy) <= reach


def _on_edge(screens, x, y, reach, c):
    """가장 바깥 모니터들의 그 변 위(변을 따라서는 그 모니터 안)"""
    if c in (4, 5):
        end = min(s[0] for s in screens) if c == 4 else max(s[0] + s[2] for s in screens)
        return any((s[0] if c == 4 else s[0] + s[2]) == end and abs(x - (end if c == 4 else end - 1)) <= reach
                   and s[1] <= y < s[1] + s[3] for s in screens)
    end = min(s[1] for s in screens) if c == 6 else max(s[1] + s[3] for s in screens)
    return any((s[1] if c == 6 else s[1] + s[3]) == end and abs(y - (end if c == 6 else end - 1)) <= reach
               and s[0] <= x < s[0] + s[2] for s in screens)


def hit(screens, x, y, reach, zones=None):
    """(x, y) 에서 reach 화소 안에 있는 자리(zones 가운데 앞의 것부터, None = 네 모서리). screens=[(x, y, 너비, 높이)].
    모니터가 여러 대면 왼쪽은 가장 왼쪽, 오른쪽은 가장 오른쪽 모니터만(모서리는 위아래로 쌓였으면 그 끝의 것)."""
    if not screens:
        return None
    for c in CORNERS if zones is None else zones:
        if (_on_edge if is_edge(c) else _at_corner)(screens, x, y, reach, c):
            return c
    return None


class Watch:
    """에어 커서가 자리에 잠깐 머물렀는지. 한 번 넘어가거나 돌아온 뒤에는 그 자리에서 떨어졌다 와야 다시 센다."""
    DWELL, REACH, AWAY, GAP = 1200, 2, 150, 200         # 밀리초, 화소, 화소, 밀리초

    def __init__(self):
        self.seen = 0
        self.reset()

    def reset(self):
        self.armed, self.at = False, None

    def step(self, screens, x, y, busy, now, zones=None):
        """zones: 이 자리들만 센다(None = 네 모서리)"""
        if now - self.seen > self.GAP:                  # 한동안 못 봤으면 머문 시간을 처음부터
            self.at = None
        self.seen = now
        if not self.armed:
            self.armed = hit(screens, x, y, self.AWAY, zones) is None
            return None
        c = None if busy else hit(screens, x, y, self.REACH, zones)
        if c is None:
            self.at = None
            return None
        if not self.at or self.at[0] != c:
            self.at = (c, now)
            return None
        if now - self.at[1] < self.DWELL:
            return None
        self.reset()
        return c


class Push:
    """상대 기기에서 자리(corner = 돌아오는 자리, back() 을 거친 것) 쪽으로 길게 밀었는지. 상대 커서가 가장 먼 곳에 있다고 치고 민 거리로 셈한다.
    변이면 변에 수직인 쪽만 센다(다른 쪽은 늘 닿은 것으로).
    → 넘어온 직후 관성으로 되돌아가지 않고, 상대 화면이 이보다 작으면 조금 더 밀어야 할 뿐 잘못 돌아오지 않음."""
    WIDE, HIGH, SLACK, EXTRA, PAUSE = 2000, 1200, 40, 1500, 700   # 화소, 밀리초

    def __init__(self, corner):
        self.corner = corner
        self.x = self.WIDE if left(corner) or right(corner) else 0
        self.y = self.HIGH if top(corner) or bottom(corner) else 0
        self.extra, self.last, self.done = 0, 0, False

    def _tx(self, v):
        return -v if left(self.corner) else v if right(self.corner) else 0

    def _ty(self, v):
        return -v if top(self.corner) else v if bottom(self.corner) else 0

    def _past(self, d, t):
        """끝까지 d 남았을 때 t 만큼 움직이면 끝(SLACK)을 지난 몫(0~1, 이미 닿아 있으면 1)"""
        if d <= self.SLACK:
            return 1.0
        return 0.0 if t <= 0 else min(1.0, max(0.0, (self.SLACK - (d - t)) / t))

    def move(self, dx, dy, busy, now, hand=None):
        """돌아올 때가 되면 한 번만 True. hand=기기별 속도를 넣기 전 손이 움직인 양(None = dx, dy) —
        끝에 닿은 뒤 더 민 거리는 손 거리로 세어 속도와 상관없이 같게."""
        tx, ty = self._tx(dx), self._ty(dy)              # 그 자리 쪽이 +
        hx, hy = hand if hand is not None else (dx, dy)
        px, py = self._tx(hx), self._ty(hy)
        there = self.x <= self.SLACK and self.y <= self.SLACK
        after = min(self._past(self.x, tx), self._past(self.y, ty))     # 큰 움직임 한 번으로 닿아도 넘친 만큼 셈
        self.x = max(0, min(self.WIDE, self.x - tx))
        self.y = max(0, min(self.HIGH, self.y - ty))
        if busy or self.x > self.SLACK or self.y > self.SLACK or now - self.last > self.PAUSE:
            self.extra = 0
        elif not there:
            self.extra = max(0, round(after * (px + py)))
        else:
            self.extra = max(0, self.extra + px + py)    # 제자리에서 흔드는 것은 쌓이지 않게 되돌아온 만큼 뺌
        if tx or ty:                                     # 변을 따라 움직이는 것은 미는 것이 아님(쉰 것으로)
            self.last = now
        if self.done and (self.x > self.SLACK or self.y > self.SLACK):
            self.done = False
        if self.done or self.extra < self.EXTRA:
            return False
        self.done = True
        return True

    def restart(self):
        """키·버튼을 누른 뒤 — 더 민 거리를 처음부터 다시 셈"""
        self.done, self.extra = False, 0


class Pace:
    """기기별 커서 속도(%). 남은 소수점은 다음 움직임에 더해 느리게 해도 조금씩 움직임이 사라지지 않게(윈도우판 Pace 와 같게)."""

    def __init__(self, percent=100):
        self.percent, self.rx, self.ry = percent, 0.0, 0.0

    def scale(self, dx, dy):
        if self.percent == 100:
            return dx, dy
        self.rx += dx * self.percent / 100
        self.ry += dy * self.percent / 100
        x, y = int(self.rx), int(self.ry)                # 0 쪽으로 자름(C# Math.Truncate)
        self.rx -= x
        self.ry -= y
        return x, y


def start(user):
    """에어 화면을 보는 도우미를 그 사용자 권한으로 띄운다(본 프로그램이 부름). 화면에 로그인하기 전이면 곧 끝난다."""
    import pwd
    import subprocess
    pw = pwd.getpwnam(user)
    p = subprocess.Popen(["runuser", "-u", user, "--", "env", "DISPLAY=:0", f"HOME={pw.pw_dir}", f"XDG_RUNTIME_DIR=/run/user/{pw.pw_uid}",
                          sys.executable, "-I", os.path.abspath(__file__)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    os.set_blocking(p.stdout.fileno(), False)
    return p


def watch_screen():
    """사용자 권한으로 따로 실행됨: 50밀리초마다 커서를 보고 넘어갈 자리 번호를 한 줄씩. 표준 입력 'reset'=다시 떨어졌다 오기, 'zones …'=볼 자리, 닫히면 끝."""
    import time
    import gi
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib
    display = Gdk.Display.get_default()
    if display is None:
        sys.exit(1)
    pointer = display.get_default_seat().get_pointer()
    root = Gdk.get_default_root_window()
    m = Gdk.ModifierType           # 버튼이나 Ctrl·Shift·Option·⌘ 을 누르는 동안은 머문 시간을 세지 않음
    pressed = m.BUTTON1_MASK | m.BUTTON2_MASK | m.BUTTON3_MASK | m.SHIFT_MASK | m.CONTROL_MASK | m.MOD1_MASK | m.MOD4_MASK | m.SUPER_MASK
    watch = Watch()
    zones = [None]                 # 볼 자리(본 프로그램이 알려 줌)
    rest = [b""]                   # 아직 끝나지 않은 명령 줄

    def tick():
        _, x, y, mask = root.get_device_position(pointer)
        screens = []
        for i in range(display.get_n_monitors()):
            g = display.get_monitor(i).get_geometry()
            screens.append((g.x, g.y, g.width, g.height))
        c = watch.step(screens, x, y, bool(mask & pressed), int(time.monotonic() * 1000), zones[0])
        if c is not None:
            try:
                print(c, flush=True)
            except OSError:              # 본 프로그램이 꺼짐
                os._exit(0)
        return True

    def command(fd, cond):
        data = os.read(fd, 256) if cond & GLib.IO_IN else b""
        if not data:                     # 본 프로그램이 꺼짐
            os._exit(0)
        *lines, rest[0] = (rest[0] + data).split(b"\n")        # 줄이 끝나지 않은 조각은 다음에 이어 붙임
        for line in lines:
            if line == b"reset":
                watch.reset()
            elif line.startswith(b"zones "):
                zones[0] = [int(p) for p in line.split()[1:] if p.isdigit() and int(p) < COUNT]    # 비었으면 아무 데도 안 봄
                watch.reset()
        return True

    GLib.timeout_add(50, tick)
    GLib.io_add_watch(0, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, command)
    GLib.MainLoop().run()


if __name__ == "__main__":
    watch_screen()
