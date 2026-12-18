import json, os, sys, unittest, xml.dom.minidom
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import hid_descriptor as hd, hid_keys as hk


def items(desc):
    """HID 보고서 형식을 짧은 항목 단위로 쪼갬(길이가 맞는지 확인용)."""
    i, out = 0, []
    while i < len(desc):
        b = desc[i]; size = {0: 0, 1: 1, 2: 2, 3: 4}[b & 3]
        out.append((b & 0xFC, desc[i + 1:i + 1 + size])); i += 1 + size
    assert i == len(desc)
    return out


# 윈도우판(windows/AirKeyCheck)도 같은 글로 같은 값이 나와야 함
GOLDEN = "한글 Ab, `값`\n뭐? “닭” ㅋㅋ 2\\3\t끝!"
GOLDEN_KEYS = "00A 00E 016 015 010 009 02C T 204 005 036 02C 035 T 015 00E 014 017 T 035 228 T 004 011 00D 238 02C 234 008 00E 009 015 234 02C 01D 01D 02C 01F 031 020 02B 215 010 01B 21E"


def golden(strokes):
    return " ".join("T" if s is None else f"{s[0]:X}{s[1]:02X}" for s in strokes)


class T(unittest.TestCase):
    def test_descriptor_parses_and_balanced(self):
        it = items(hd.REPORT_MAP)
        self.assertEqual(sum(t == 0xA0 for t, _ in it), sum(t == 0xC0 for t, _ in it))

    def test_report_bits(self):
        # 키보드 입력 8+8+48=64비트, 마우스 3+5+8*3+8=40비트 → 보고서 길이와 맞아야 함
        def input_bits(rid):
            bits = cur = size = count = 0
            for t, d in items(hd.REPORT_MAP):
                v = int.from_bytes(d, "little") if d else 0
                if t == 0x84: cur = v
                elif t == 0x74: size = v
                elif t == 0x94: count = v
                elif t == 0x80 and cur == rid: bits += size * count
            return bits
        self.assertEqual(input_bits(1), 64)
        self.assertEqual(len(hk.keyboard_report()) - 2, 8)
        self.assertEqual(input_bits(2), 40)
        self.assertEqual(input_bits(3), 16)

    def test_sdp_xml(self):
        xml.dom.minidom.parseString(hd.sdp_record())

    def test_text(self):
        r = hk.text_reports("Ha")
        self.assertEqual(r[0], bytes([0xA1, 1, 0x02, 0, 0x0B, 0, 0, 0, 0, 0]))
        self.assertEqual(r[1], hk.keyboard_report())
        self.assertEqual(len(hk.text_reports("hello air 123")), 26)


# ---- 2·3단계: evdev 없이(맥에서) 키보드·트랙패드 변환만 시험 ----
import types
fake = types.ModuleType("evdev"); ec = types.SimpleNamespace(
    EV_KEY=1, EV_ABS=3, EV_SYN=0, SYN_REPORT=0, SYN_DROPPED=3, ABS_X=0, ABS_Y=1, ABS_MT_POSITION_X=0x35, KEY_A=30,
    BTN_LEFT=0x110, BTN_TASK=0x117, BTN_TOUCH=0x14a, BTN_TOOL_FINGER=0x145, BTN_TOOL_DOUBLETAP=0x14d,
    EV_REL=2, REL_X=0, REL_Y=1, REL_HWHEEL=6, REL_WHEEL=8, BTN_MISC=0x100, KEY_OK=0x160, KEY_PLAYPAUSE=164,
    BTN_RIGHT=0x111, BTN_MIDDLE=0x112, BTN_TOOL_PEN=0x140,
    BTN_TOOL_TRIPLETAP=0x14e, BTN_TOOL_QUADTAP=0x14f, BTN_TOOL_QUINTTAP=0x148, KEY={})
fake.ecodes = ec; sys.modules["evdev"] = fake; sys.modules["evdev.ecodes"] = ec
import input_bridge as ib


class Ev:
    def __init__(self, t, c, v): self.type, self.code, self.value = t, c, v


class Pad:
    def capabilities(self):
        R = types.SimpleNamespace
        return {3: [(0, R(min=-4800, max=5200)), (1, R(min=-200, max=5800))]}


class T2(unittest.TestCase):
    def test_keyboard_mods_and_keys(self):
        k = ib.Keyboard()
        self.assertEqual(k.handle("KEY_LEFTMETA", 1)[0], bytes([0xA1, 1, 0x08, 0, 0, 0, 0, 0, 0, 0]))
        self.assertEqual(k.handle("KEY_C", 1)[0][4], 0x06)
        self.assertEqual(k.handle("KEY_C", 2), [])          # 반복은 안 보냄
        self.assertEqual(k.handle("KEY_C", 0)[0], bytes([0xA1, 1, 0x08, 0, 0, 0, 0, 0, 0, 0]))
        self.assertEqual(k.handle("KEY_VOLUMEUP", 1)[0], bytes([0xA1, 3, 0xE9, 0]))
        self.assertEqual(k.handle("KEY_VOLUMEUP", 0)[0], bytes([0xA1, 3, 0, 0]))

    def test_hangul_key(self):
        k = ib.Keyboard()
        r = k.handle("KEY_RIGHTMETA", 1)
        self.assertEqual(r[0], bytes([0xA1, 1, 0x01, 0, 0x2C, 0, 0, 0, 0, 0]))   # Ctrl+Space
        self.assertEqual(r[1], k.report())
        self.assertEqual(k.handle("KEY_RIGHTMETA", 0), [])
        w = ib.Keyboard("windows")
        self.assertEqual(w.handle("KEY_RIGHTMETA", 1)[0][4], 0x90)                # 한/영
        self.assertEqual(w.handle("KEY_LEFTMETA", 1)[0][2], 0x01)                 # ⌘ → Ctrl
        self.assertEqual(w.handle("KEY_LEFTMETA", 0)[0][2], 0x00)

    def test_paste(self):
        """두벌식 입력기를 흉내 내 원래 글로 돌아오는지 + 윈도우판과 같은 결과인지(GOLDEN)."""
        import clip_type as c
        import unicodedata
        F, M = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ", "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
        L = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"
        KEY = dict(zip("rRseEfaqQtTdwWczxvg", F)); KEY.update(zip("koiOjpuPhynbml", "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅛㅜㅠㅡㅣ"))
        MIX = {("ㅗ","ㅏ"):"ㅘ",("ㅗ","ㅐ"):"ㅙ",("ㅗ","ㅣ"):"ㅚ",("ㅜ","ㅓ"):"ㅝ",("ㅜ","ㅔ"):"ㅞ",("ㅜ","ㅣ"):"ㅟ",("ㅡ","ㅣ"):"ㅢ",
               ("ㄱ","ㅅ"):"ㄳ",("ㄴ","ㅈ"):"ㄵ",("ㄴ","ㅎ"):"ㄶ",("ㄹ","ㄱ"):"ㄺ",("ㄹ","ㅁ"):"ㄻ",("ㄹ","ㅂ"):"ㄼ",("ㄹ","ㅅ"):"ㄽ",
               ("ㄹ","ㅌ"):"ㄾ",("ㄹ","ㅍ"):"ㄿ",("ㄹ","ㅎ"):"ㅀ",("ㅂ","ㅅ"):"ㅄ"}
        US = {v: k for k, v in c._PLAIN.items()}; UP = {v: k for k, v in c._SHIFTED.items()}

        def host(strokes, hangul):
            out, cur = "", []            # cur = [첫, 가운데, 받침]
            def flush():
                nonlocal out, cur
                if cur: out += chr(0xAC00 + (F.index(cur[0]) * 21 + M.index(cur[1])) * 28 + L.index(cur[2] or " ")) if len(cur) == 3 else cur[0]
                cur = []
            for s in strokes:
                if s is None: flush(); hangul = not hangul; continue
                mod, key = s
                if key == 0x28: flush(); out += "\n"; self.assertEqual(mod, 2); continue
                ch = US[key]
                if mod: ch = ch.upper() if ch.isalpha() else UP[ch]
                j = KEY.get(ch) if hangul else None
                if not j: flush(); out += ch; continue
                if j in M:
                    if len(cur) == 1 and cur[0] in F: cur = [cur[0], j, ""]
                    elif len(cur) == 3 and not cur[2] and (cur[1], j) in MIX: cur[1] = MIX[cur[1], j]
                    elif len(cur) == 3 and cur[2]:
                        last = next((k for k, v in MIX.items() if v == cur[2] and k[0] not in M), ("", cur[2]))
                        cur[2] = last[0]; flush(); cur = [last[1], j, ""]
                    else: flush(); cur = [j]
                elif len(cur) == 3 and not cur[2] and j in L: cur[2] = j
                elif len(cur) == 3 and (cur[2], j) in MIX: cur[2] = MIX[cur[2], j]
                else: flush(); cur = [j]
            flush()
            return out, hangul

        every = "".join(chr(0xAC00 + i) for i in range(11172))
        for text in (every, "안녕하세요 Hello, 세계! 값이 닭고기 왜 의사 꿔\n\tㅋㅋ 100% (A~z) `x` {}[]|\\:;'\"<>?/_+=-", "abc 가", "12 3"):
            strokes, skipped = c.plan(text)
            first = next((ch for ch in text if ch.isalpha()), "a")
            start = not first.isascii()
            self.assertEqual(host(strokes, start), (text, start))        # 글이 그대로, 끝나면 처음 한/영 상태로
            self.assertEqual(skipped, 0)
        self.assertEqual(c.plan(unicodedata.normalize("NFD", "값")), c.plan("값"))
        self.assertEqual(c.plan("“가”…")[0], c.plan('"가"...')[0])
        self.assertEqual(c.plan("a😀漢é")[1], 3)
        self.assertEqual(golden(c.plan(GOLDEN)[0]), GOLDEN_KEYS)

    def test_paste_typing(self):
        """조작 중 Ctrl+Option+V → 글자가 가고, 치는 중에 키를 누르면 멈추고 모두 뗀다."""
        E = types.SimpleNamespace(EV_KEY=1, KEY_LEFTCTRL=29, KEY_LEFTALT=56, KEY_V=47, KEY_ESC=1)
        keymap, ec.KEY = ec.KEY, {29: "KEY_LEFTCTRL", 56: "KEY_LEFTALT", 47: "KEY_V", 1: "KEY_ESC"}
        sent, said, queue = [], [], []

        class Dev:
            fd = os.pipe()[0]
            def read(self): return [queue.pop(0)] if queue else []
            def active_keys(self): return []
        b = ib.Bridge.__new__(ib.Bridge)
        b.link = types.SimpleNamespace(send=lambda r: sent.append(r) or True, connected=lambda: True)
        b.say, b.kbd, b.remote, b.held, b.pending, b.user = said.append, ib.Keyboard("mac"), True, set(), None, "x"
        b.cfg = ib.sc.defaults()
        b.inputs = {"k": ib.Input(Dev(), True, None)}
        old = ib.clip_type.read, ib.select.select
        ib.clip_type.read = lambda u: "ab가"
        ib.select.select = lambda r, w, x, t: (r if queue else [], [], [])
        try:
            for code, v in ((E.KEY_LEFTCTRL, 1), (E.KEY_LEFTALT, 1), (E.KEY_V, 1), (E.KEY_V, 0), (E.KEY_LEFTALT, 0)):
                b._event(b.inputs["k"], Ev(E.EV_KEY, code, v))
            self.assertEqual(said, [])                          # 다 떼기 전에는 시작하지 않음
            b._event(b.inputs["k"], Ev(E.EV_KEY, E.KEY_LEFTCTRL, 0))
            keys = [(r[2], r[4]) for r in sent if r[1] == 1 and r[4]]
            self.assertEqual(keys, [(0, 4), (0, 5), (1, 0x2C), (0, 0x15), (0, 0x0E), (1, 0x2C)])
            self.assertIn("다 넣었어요", said[-1])
            sent.clear()
            real = b._drain
            b._drain = lambda: (real(), queue.append(Ev(E.EV_KEY, E.KEY_ESC, 1)))
            b.paste()
            self.assertIn("멈췄어요", said[-1])
            self.assertLess(len([r for r in sent if r[1] == 1 and r[4]]), 3)
            self.assertFalse(any(sent[-3][2:]))                 # 마지막은 모두 떼기
            b.remote = False
            b.held = {"KEY_LEFTCTRL", "KEY_LEFTALT"}
            self.assertIsNone(b._shortcut("KEY_V", 1))          # 에어를 쓰는 중에는 건드리지 않음
        finally:
            ib.clip_type.read, ib.select.select = old
            ec.KEY = keymap

    def test_hosts(self):
        import tempfile, hosts
        h = hosts.Hosts(os.path.join(tempfile.mkdtemp(), "h", "hosts.json"))
        h.add("M3", "aa:bb:cc:dd:ee:ff"); h.add("윈도우", "11:22:33:44:55:66")
        h2 = hosts.Hosts(h.path)
        self.assertEqual(h2.addr("M3"), "AA:BB:CC:DD:EE:FF")
        h2.add("M1", "AA:BB:CC:DD:EE:FF")                                         # 같은 기기 다른 이름 → 옮김
        self.assertIsNone(h2.addr("M3")); self.assertEqual(h2.label_of("aa:bb:cc:dd:ee:ff"), "M1")
        self.assertEqual(h2.forget("M1"), "AA:BB:CC:DD:EE:FF"); self.assertIsNone(hosts.Hosts(h.path).addr("M1"))

    def test_trackpad_move_scroll_click(self):
        p = ib.Trackpad(Pad())
        def frame(x, y, tools):
            out = []
            for c in tools: out += p.handle(Ev(1, c, 1))
            out += p.handle(Ev(3, 0, x)) + p.handle(Ev(3, 1, y)) + p.handle(Ev(0, 0, 0))
            return out
        one = [0x14a, 0x145]
        self.assertEqual(frame(0, 0, one), [])                 # 첫 접촉은 기준점만
        r = frame(200, 0, one)
        self.assertTrue(r and r[0][3] > 0 and r[0][4] == 0)   # 오른쪽 이동
        p.handle(Ev(1, 0x145, 0))
        two = [0x14a, 0x14d]
        self.assertEqual(frame(0, 0, two), [])                 # 손가락 수 바뀜 → 기준점
        r = frame(0, 600, two)
        self.assertTrue(r and r[0][5] != 0 and r[0][3] == 0)  # 스크롤만
        c = p.handle(Ev(1, 0x110, 1))
        self.assertEqual(c[0][2], 0x02)                        # 두 손가락 클릭 = 오른쪽


    def test_shortcuts_file(self):
        import tempfile, shortcuts as sc
        p = sc.path_for(tempfile.mkdtemp())
        self.assertEqual(sc.load(p), sc.defaults())                               # 없으면 기본값
        new = {"local": "KEY_GRAVE", "devices": [{"name": n, "os": o, "key": k} for n, o, k in
               (("M3", "mac", "KEY_1"), ("M1", "mac", "KEY_2"), ("윈도우", "windows", "KEY_3"))]}
        three = json.dumps(new)
        self.assertEqual(sc.free_key(new), "KEY_4")
        new["devices"].append({"name": "아이패드", "os": "mac", "key": "KEY_4"})
        sc.save(p, new)
        self.assertEqual(sc.load(p, os.getuid()), new)
        self.assertEqual(sc.load(p, os.getuid() + 1), sc.defaults())              # 다른 사용자 파일은 무시
        for field, v in (("key", "KEY_1"), ("key", "KEY_T"), ("key", []), ("name", "M3"), ("name", ""),
                         ("name", "a\nb"), ("name", sc.LOCAL), ("os", "x"), ("os", [])):
            bad = json.loads(three); bad["devices"].append({**new["devices"][3], field: v})
            with self.assertRaises(ValueError): sc.save(p, bad)
        for bad in ("{", "[]", '{"local": "KEY_GRAVE", "devices": [1]}'):
            with open(p, "w") as f: f.write(bad)
            self.assertEqual(sc.load(p), sc.defaults())
        self.assertEqual(set(sc.CODES.values()), set(sc.ALLOWED))

    def test_switch_after_release(self):
        import shortcuts as sc
        names = ["KEY_LEFTCTRL", "KEY_LEFTALT", "KEY_GRAVE", "KEY_2", "KEY_9", "KEY_F12"]
        ec.KEY = dict(enumerate(names))
        b = ib.Bridge.__new__(ib.Bridge)
        b.kbd, b.remote, b.held, b.pending = ib.Keyboard(), False, set(), None
        kb = ib.Input(None, True, None)
        done, sent = [], []
        b.cfg = {"local": "KEY_GRAVE", "devices": [{"name": "M3", "os": "mac", "key": "KEY_9"}, {"name": "M1", "os": "mac", "key": "KEY_2"}]}
        b.link = types.SimpleNamespace(send=sent.append)
        b.use = done.append
        b.set_remote = lambda on, why="": done.append(on)
        def press(*ks):
            for k in ks: b._event(kb, Ev(1, names.index(k), 1))
            self.assertEqual(done, [])                                            # 누르는 동안엔 전환 안 함
            for k in ks[::-1]: b._event(kb, Ev(1, names.index(k), 0))
            r = done[:]; done.clear(); return r
        self.assertEqual(press("KEY_LEFTCTRL", "KEY_LEFTALT", "KEY_GRAVE"), [True])
        self.assertEqual(press("KEY_LEFTCTRL", "KEY_LEFTALT", "KEY_9"), ["M3"])   # 설정판에서 바꾼 키
        self.assertEqual(press("KEY_LEFTCTRL", "KEY_LEFTALT", "KEY_2"), ["M1"])
        self.assertEqual(press("KEY_LEFTCTRL", "KEY_LEFTALT", "KEY_F12"), [])     # 옛 단축키는 없어짐
        self.assertEqual(press("KEY_GRAVE"), [])
        b.remote = True
        self.assertEqual(press("KEY_LEFTCTRL", "KEY_LEFTALT", "KEY_2"), ["M1"])
        self.assertEqual(sent[-1], ib.Keyboard().report())                        # 상대 기기에 눌린 키가 안 남음


    def test_mouse(self):
        m = ib.Mouse()
        self.assertEqual(m.handle(Ev(1, 0x111, 1))[0][2], 0x02)
        m.handle(Ev(2, 0, 300)); m.handle(Ev(2, 1, -5)); m.handle(Ev(2, 8, 1))
        r = m.handle(Ev(0, 0, 0))                                                 # 큰 이동은 나눠 보냄
        self.assertEqual([x[3] for x in r], [127, 127, 46])
        self.assertEqual((r[0][2], r[0][4], r[0][5]), (0x02, 0xFB, 1))            # 버튼 유지한 채 끌기
        self.assertEqual(m.handle(Ev(0, 0, 0)), [])
        self.assertEqual(m.handle(Ev(1, 0x111, 0))[0][2], 0)

    def test_classify(self):
        def dev(caps, bus=3):
            return types.SimpleNamespace(info=types.SimpleNamespace(bustype=bus), capabilities=lambda: caps)
        self.assertEqual(ib.classify(dev({1: [30]})), (True, None))
        self.assertEqual(ib.classify(dev({1: [0x110], 2: [0, 1]})), (False, "mouse"))
        self.assertEqual(ib.classify(dev({1: [30, 0x110], 2: [0, 1]})), (True, "mouse"))      # 무선 수신기
        self.assertEqual(ib.classify(dev({1: [0x110, 0x145], 3: [(0, 0), (1, 0)]})), (False, "pad"))
        self.assertEqual(ib.classify(dev({1: [0x14a], 3: [(0, 0), (1, 0)]})), (False, None))  # 터치스크린
        self.assertEqual(ib.classify(dev({1: [116]})), (False, None))                         # 전원 버튼
        self.assertEqual(ib.classify(dev({1: [30]}, bus=6)), (False, None))

    def test_backlight(self):
        import tempfile
        from backlight import Backlight, find
        with tempfile.TemporaryDirectory() as base:
            for name, kind in (("raw0", "raw"), ("fw0", "firmware")):
                os.mkdir(f"{base}/{name}")
                for f, v in (("type", kind), ("max_brightness", "100"), ("brightness", "80")):
                    open(f"{base}/{name}/{f}", "w").write(v)
            path = find(base)
            self.assertTrue(path.endswith("fw0"))
            now = lambda: int(open(f"{path}/brightness").read())
            b = Backlight(path)
            b.dim(); b.dim()                       # 기기끼리 옮기면 두 번 불림
            self.assertEqual(now(), 50)
            b.restore(); self.assertEqual(now(), 80)
            b.dim(); open(f"{path}/brightness", "w").write("60")
            b.restore(); self.assertEqual(now(), 60)      # 직접 바꾼 밝기는 유지
            open(f"{path}/brightness", "w").write("20")
            b.dim(); self.assertEqual(now(), 20)
            b.restore(); self.assertEqual(now(), 20)
        self.assertIsNone(find("/없는폴더"))

    def test_remote_switching(self):
        import shortcuts as sc
        M3, S21 = "AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02"
        def made(switch_ok=True, drops=False):
            b = ib.Bridge.__new__(ib.Bridge)
            log = []
            dev = types.SimpleNamespace(grabbed=False, active_keys=lambda: [0x145], read=lambda: log.append("비움") or [])
            dev.grab = lambda: setattr(dev, "grabbed", True); dev.ungrab = lambda: setattr(dev, "grabbed", False)
            link = types.SimpleNamespace(peer=M3, peer_name="M3", send=lambda r: True, reconnect=lambda: False)
            link.connected = lambda: link.peer is not None
            link.hosts = types.SimpleNamespace(addr={"M3": M3, "s21": S21}.get, label_of={M3: "M3", S21: "s21"}.get)
            def switch(addr):
                log.append(("연결 중 독점", dev.grabbed)); link.peer = addr if switch_ok and not drops else None; return switch_ok
            link.switch_to = switch
            b.link, b.kbd, b.remote, b.held, b.pending, b.inputs = link, ib.Keyboard(), False, {"x"}, None, {"a": ib.Input(dev, True, ib.Mouse())}
            b.screen = types.SimpleNamespace(dim=lambda: log.append("어둡게"), restore=lambda: log.append("밝게"))
            b.say, b.keys_file, b.cmd_uid, b.cfg = log.append, "/없음", None, sc.defaults()
            return b, dev, log
        b, dev, log = made()
        b.set_remote(True)
        self.assertEqual((b.remote, dev.grabbed, b.held), (True, True, set()))     # 손가락을 얹고 있어도 전환
        self.assertIn("비움", log)
        b.use("s21")
        self.assertEqual((b.remote, dev.grabbed, b.link.peer), (True, True, S21))
        self.assertIn(("연결 중 독점", False), log)                                 # 연결을 기다리는 동안 에어를 쓸 수 있음
        for kw in ({"switch_ok": False}, {"drops": True}):                         # 실패하거나 붙자마자 끊겨도 먹통이 안 됨
            b, dev, log = made(**kw)
            b.set_remote(True); b.use("s21")
            self.assertEqual((b.remote, dev.grabbed, log.count("밝게")), (False, False, 1))
        b, dev, log = made()
        b.set_remote(True)
        b.held, b.pending = {"KEY_LEFTCTRL"}, (sc.LOCAL, {"KEY_LEFTCTRL"})
        b._event(b.inputs["a"], Ev(0, 3, 0))                                       # 신호가 빠지면 눌림 상태를 새로 시작
        self.assertEqual((b.held, b.pending), (set(), None))
        b.pending = (sc.LOCAL, {"KEY_LEFTCTRL"}); b.set_remote(False)
        self.assertIsNone(b.pending)
        b, dev, log = made()
        dev.active_keys = lambda: [0x110]
        b._wait_released = lambda: ib.Bridge._wait_released(b, 0.05)
        b.set_remote(True)
        self.assertEqual((b.remote, dev.grabbed), (False, False))                  # 버튼을 누른 채로는 넘어가지 않음
        b, dev, log = made()
        b.link.peer = "AA:BB:CC:DD:EE:09"                                           # 등록 확인 전인 새 기기
        b.set_remote(True)
        self.assertEqual((b.remote, dev.grabbed), (False, False))                  # 확인 전에는 입력을 안 보냄
        b, dev, log = made()
        b.set_remote(True)
        self.assertEqual(b.remote_addr, M3)                                         # 다른 기기가 붙었는지 볼 기준

    def test_pairing_needs_confirm(self):
        """등록 중 연결된 새 기기는 설정판에서 '예'를 눌러야 등록(근처 다른 기기 끼어들기 방지)"""
        if "dbus" not in sys.modules:
            try:
                import dbus  # noqa: F401
            except ImportError:                                                    # 맥에서 시험할 때는 가짜로
                fake = types.ModuleType("dbus"); fake.service = types.ModuleType("dbus.service")
                fake.service.Object = object; fake.service.method = lambda *a, **k: (lambda f: f)
                fake.mainloop = types.ModuleType("dbus.mainloop"); fake.mainloop.glib = types.ModuleType("dbus.mainloop.glib")
                gi = types.ModuleType("gi"); gi.repository = types.ModuleType("gi.repository"); gi.repository.GLib = None
                sys.modules.update({"dbus": fake, "dbus.service": fake.service, "dbus.mainloop": fake.mainloop,
                                    "dbus.mainloop.glib": fake.mainloop.glib, "gi": gi, "gi.repository": gi.repository})
        import bt_hid_server as bs
        A, done = "AA:BB:CC:DD:EE:09", []
        bs.announce = done.append; bs.host_name = lambda a: "남의 폰"
        hosts = types.SimpleNamespace(added={}, label_of=lambda a: None, add=lambda l, a: hosts.added.update({l: a}))
        sock = lambda: types.SimpleNamespace(setsockopt=lambda *a: None, shutdown=lambda *a: None, close=lambda: None)
        def link():
            k = bs.HidLink(hosts)
            k.unpair = lambda a: done.append("지움 " + a)
            k.ctrl_loop = k.intr_loop = lambda s: None
            k.pair_label, k.pair_until = "아이패드", bs.time.monotonic() + 60
            k._attach(sock(), sock(), A)
            return k
        k = link()
        self.assertEqual((k.pending[:2], hosts.added, k.pair_label), ((A, "남의 폰"), {}, "아이패드"))     # 아직 등록 안 함
        k.approve(k.asks + 1)                                                       # 다른 요청 번호(그사이 바뀐 기기)
        self.assertEqual(hosts.added, {})
        k.approve(k.asks)
        self.assertEqual((k.pending, hosts.added, k.pair_label, k.peer_name), (None, {"아이패드": A}, None, "아이패드"))
        hosts.added.clear(); k = link(); k.reject(ask=k.asks)
        self.assertEqual((k.pending, k.peer, hosts.added, k.pair_label), (None, None, {}, "아이패드"))  # 끊고, 다시 기다림
        self.assertIn("지움 " + A, done)
        done.clear(); k = link(); k.end_pairing()                                   # 확인 없이 그만두거나 시간이 지남
        self.assertEqual((k.pending, k.peer, hosts.added), (None, None, {})); self.assertIn("지움 " + A, done)
        k = link(); k.peer = None; done.clear(); k.approve(k.asks)                                      # 그사이 끊김
        self.assertEqual((k.pending, hosts.added), (None, {})); self.assertIn("지움 " + A, done)     # 끊긴 기기 페어링도 지움
        k = link(); k.pending = k.pair_label = None                                 # 등록된 기기를 쓰는 중이라고 침
        cut = []; k.unlink = cut.append; k.reconnect = lambda a: True; nap, bs.time.sleep = bs.time.sleep, lambda t: None
        try:
            k.switch_to("AA:BB:CC:DD:EE:01")
        finally:
            bs.time.sleep = nap
        self.assertEqual(cut, [A])                                                   # 앞 기기는 블루투스 연결까지 끊음
        k.peer = "AA:BB:CC:DD:EE:01"; k.switch_to("AA:BB:CC:DD:EE:01"); self.assertEqual(cut, [A])     # 같은 기기면 그대로
        k = link(); k.expect = "AA:BB:CC:DD:EE:01"
        self.assertFalse(k.send(b"x"))                                             # 조작하던 기기가 아니면 안 보냄
        k.pair_label = k.pending = None; done.clear(); k._attach(sock(), sock(), A)  # 이름 찾는 사이 등록을 그만둠
        self.assertEqual((k.peer, k.pending), (None, None)); self.assertIn("지움 " + A, done)

    def test_drain_resting_finger_cfg(self):
        import tempfile, shortcuts as sc
        b = ib.Bridge.__new__(ib.Bridge)
        sent, left = [], [[1], [1], [1], []]
        pad = ib.Trackpad(Pad())
        dev = types.SimpleNamespace(read=lambda: left.pop(0), active_keys=lambda: [0x14a, 0x145, 0x110])
        b.inputs = {"p": types.SimpleNamespace(dev=dev, pointer=pad, keys=False)}
        b.held, b.pending, b.remote, b.kbd = set(), None, True, ib.Keyboard()
        b.link = types.SimpleNamespace(send=sent.append)
        b._drain(); self.assertEqual(left, [])                                     # 빌 때까지 읽음
        b._event(b.inputs["p"], Ev(0, 3, 0))
        self.assertEqual(pad.down, {0x14a, 0x145})                                 # 얹어 둔 손가락은 그대로 이어짐
        b.keys_file, b.cmd_uid, b.cfg_sig = sc.path_for(tempfile.mkdtemp()), os.getuid(), ()
        b._load_cfg(); self.assertEqual(b.cfg, sc.defaults())
        new = {"local": "KEY_GRAVE", "devices": [{"name": "M3", "os": "mac", "key": "KEY_1"}]}
        sc.save(b.keys_file, new); b._load_cfg(); self.assertEqual(b.cfg, new)

    def test_command_file(self):
        import tempfile, shortcuts as sc
        d = tempfile.mkdtemp(); secret = os.path.join(d, "secret")
        with open(secret, "w") as f: f.write("use:M3")
        b = ib.Bridge.__new__(ib.Bridge)
        done = []
        b.inputs, b.held, b.pending = {}, set(), None
        b.cmd_file, b.cmd_uid, b.remote = os.path.join(d, "cmd"), os.getuid(), False
        b.cfg = {"local": "KEY_GRAVE", "devices": [{"name": "M3", "os": "mac", "key": "KEY_1"}]}
        b.use, b.say = done.append, lambda m: done.append("안내")
        b.link = types.SimpleNamespace(start_pairing=lambda n: done.append("등록 " + n), end_pairing=lambda: done.append("취소"), forget=lambda n: done.append("삭제 " + n),
                                       approve=lambda ask: done.append(f"승인 {ask}"), reject=lambda ask: done.append(f"거절 {ask}"))
        def run(data=None, make=None):
            if make: make()
            else:
                with open(b.cmd_file, "wb") as f: f.write(data)
            b._check_cmd_file(); r = done[:]; done.clear()
            self.assertFalse(os.path.lexists(b.cmd_file)); return r
        self.assertEqual(run(b"use:M3"), ["M3"]); self.assertEqual(run(b"pair:M3"), ["등록 M3"])
        self.assertEqual(run(b"cancel"), ["취소"]); self.assertEqual(run("use:없음".encode()), ["안내"])
        self.assertEqual(run(b"approve:3"), ["승인 3"]); self.assertEqual(run(b"reject:4"), ["거절 4"]); self.assertEqual(run(b"approve"), [])
        self.assertEqual(run(b"\xff\xfe"), [])                                     # 깨진 글자
        self.assertEqual(run(make=lambda: os.symlink(secret, b.cmd_file)), [])     # 링크는 따라가지 않음
        self.assertEqual(run(make=lambda: os.mkfifo(b.cmd_file)), [])              # 파이프에 멈추지 않음

    def test_trackpad_missing_axis(self):
        p = ib.Trackpad(Pad())
        for c in (0x14a, 0x145): p.handle(Ev(1, c, 1))
        p.handle(Ev(3, 0, 10))
        self.assertEqual(p.handle(Ev(0, 0, 0)), [])                                # 세로 좌표가 아직 안 옴
        p.handle(Ev(3, 1, 10)); p.handle(Ev(0, 0, 0)); p.handle(Ev(3, 0, 300))
        self.assertTrue(p.handle(Ev(0, 0, 0)))

    def test_hosts_migrate(self):
        import tempfile, hosts
        d = tempfile.mkdtemp(); old, new = os.path.join(d, "old.json"), os.path.join(d, "v", "hosts.json")
        with open(old, "w") as f: json.dump({"M3": {"addr": "aa:bb:cc:dd:ee:ff"}, "x": {"addr": "; rm"}, "y": 1}, f)
        self.assertEqual(hosts.Hosts(new, old, os.getuid()).names(), ["M3"])       # 이상한 항목은 버림
        os.remove(old)
        h = hosts.Hosts(new, old, os.getuid()); self.assertEqual(h.names(), ["M3"])
        h.forget("M3")
        with open(old, "w") as f: json.dump({"M3": {"addr": "aa:bb:cc:dd:ee:ff"}}, f)
        self.assertEqual(hosts.Hosts(new, old, os.getuid()).names(), [])           # 지운 기기가 옛 목록에서 되살아나지 않음

    def test_unplug_releases(self):
        sent = []
        b = ib.Bridge.__new__(ib.Bridge)
        m = ib.Mouse(); m.handle(Ev(1, 0x110, 1))
        dev = types.SimpleNamespace(close=lambda: None)
        b.kbd, b.remote, b.held, b.pending = ib.Keyboard(), True, {"KEY_LEFTCTRL"}, ("M3", {"KEY_1"})
        b.kbd.handle("KEY_LEFTCTRL", 1)
        b.link = types.SimpleNamespace(send=sent.append)
        b.inputs = {"a": ib.Input(dev, True, None), "b": ib.Input(dev, False, m)}
        b.unplugged("a")
        self.assertEqual((list(b.inputs), b.held, b.pending, m.buttons), (["b"], set(), None, 0))
        self.assertEqual(sent[0], ib.Keyboard().report())
        self.assertEqual(sent[-1], bytes([0xA1, 2, 0, 0, 0, 0, 0]))


    def test_other_os_report_map_same(self):
        root = os.path.join(os.path.dirname(__file__), "..")
        for p in ("windows/AirKeyTest/Program.cs", "windows/AirKey/HidService.cs", "mac/AirKeyTest/main.swift"):
            if not os.path.exists(os.path.join(root, p)):
                self.skipTest("리눅스판만 받은 폴더")
            with open(os.path.join(root, p), encoding="utf-8") as f:
                self.assertIn(f'eportMapHex = "{hd.REPORT_MAP.hex()}"', f.read())


unittest.main()
