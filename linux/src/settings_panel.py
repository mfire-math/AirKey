#!/usr/bin/env python3
"""기기·단축키 설정판(에어 바탕화면 '⌨ 기기·단축키 설정'). 일반 사용자로 실행한다."""
import copy
import json
import os
import subprocess

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

import corner as cn  # noqa: E402
import shortcuts as sc  # noqa: E402
from version import VERSION  # noqa: E402

HOME = os.path.expanduser("~")
HINT = "기기를 고르면 이 키보드와 트랙패드로 조작해요."
OFF = "에어 키보드가 꺼져 있어요. 에어를 다시 시작해 보세요."


def styled(widget, *names):
    for n in names:
        widget.get_style_context().add_class(n)
    return widget


def label(text, *names, **props):
    return styled(Gtk.Label(label=text, xalign=0, **props), *names)


def load_css():
    css = Gtk.CssProvider()
    css.load_from_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "panel.css"))
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def command(cmd):
    path = os.path.join(HOME, ".air-hid-cmd")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(cmd)
    os.replace(path + ".tmp", path)      # 본 프로그램이 빈 파일을 읽지 않게


def read_state():
    """본 프로그램이 알려 주는 지금 상태. 꺼져 있으면 None."""
    try:
        with open("/run/air-hid/state.json", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def update_icons():
    """바탕화면 아이콘을 지금 기기 목록에 맞춘다."""
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "make_icons.sh")
    try:
        subprocess.Popen(["bash", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


class Panel(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=f"에어 키보드 {VERSION}")
        self.set_default_size(860, 680)      # 11인치 에어(1366×768)에 들어가고 이름 12자가 한 줄에 보이는 크기
        self.path = sc.path_for(HOME)
        self.cfg = sc.load(self.path)
        self.waiting = None          # 새 키를 기다리는 항목 이름
        self.state = read_state()
        self.status = {}             # 기기 이름 → 상태 글자(남은 시간만 고칠 때)
        self.asked = None            # 이미 물어본 새 기기(같은 것을 두 번 묻지 않게)

        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.msg = label("", wrap=True, max_width_chars=60)
        notice = self.notice = styled(Gtk.Box(), "notice")
        notice.add(self.msg)
        notice.set_margin_start(8)
        notice.set_margin_end(8)
        page = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, border_width=16), "page")
        title = label("어떤 기기를 조작할까요?", "title")
        title.set_margin_start(8)
        for w in (title, notice, self.list):
            page.pack_start(w, False, False, 0)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.add(page)

        fab = styled(Gtk.MenuButton(label="+", popover=self.add_form(), halign=Gtk.Align.END,
                                    margin_end=28, margin_top=8, margin_bottom=16, tooltip_text="기기 추가"), "fab")
        fab.get_accessible().set_name("기기 추가")
        whole = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "page")
        whole.pack_start(scroll, True, True, 0)
        whole.pack_start(fab, False, False, 0)      # 카드와 겹치지 않게 아래 줄에 따로
        self.add(whole)
        self.connect("key-press-event", self.on_key)
        self.connect("focus-out-event", self.on_blur)
        GLib.timeout_add_seconds(1, self.poll)
        self.refresh()
        self.tell(HINT if self.state else OFF, error=self.state is None)

    def add_form(self):
        """+ 버튼을 누르면 나오는 기기 추가 창."""
        self.name = Gtk.Entry(placeholder_text="예: 내 아이패드", max_length=sc.NAME_MAX, width_chars=22)
        self.name.connect("activate", self.add_device)
        self.kinds = {}
        kinds = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for k, v in sc.LAYOUTS.items():
            first = next(iter(self.kinds.values()), None)
            b = styled(Gtk.RadioButton.new_with_label_from_widget(first, v), "choice")
            b.set_mode(False)                # 동그라미 대신 버튼 모양
            self.kinds[k] = b
            kinds.add(b)
        add = styled(Gtk.Button(label="추가"), "primary")
        add.connect("clicked", self.add_device)
        self.add_msg = label("", "caption", wrap=True, max_width_chars=26)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, border_width=8)
        for w in (label("새 기기", "name"), label("이름", "caption"), self.name, label("종류", "caption"), kinds, self.add_msg, add):
            box.add(w)
        box.show_all()
        self.popover = Gtk.Popover()
        self.popover.add(box)
        self.popover.connect("show", lambda _p: (self.stop_waiting(), self.add_msg.set_text(""), self.name.grab_focus()))
        return self.popover

    def poll(self):
        """지금 상태가 바뀌면 화면에 반영. 남은 시간만 바뀌면 글자만 고친다(열어 둔 메뉴가 닫히지 않게)."""
        old, self.state = self.state, read_state()
        def shape(st):
            return st and {k: v for k, v in st.items() if k not in ("left", "n", "message")}
        if shape(old) != shape(self.state):
            self.refresh()
        elif self.state and self.state["pairing"] in self.status:
            self.status[self.state["pairing"]].set_text(self.status_of(self.state["pairing"])[0])
        if self.state is None:
            if old is not None:
                self.tell(OFF, error=True)
        elif old is None:
            self.tell(HINT)
        elif self.state["n"] != old["n"] and not self.waiting:
            self.tell(self.state["message"])
        self.ask_new_device()
        return True

    def ask_new_device(self):
        """등록 중에 연결된 기기가 맞는지 묻는다(근처 다른 기기가 끼어들지 않게)."""
        c = (self.state or {}).get("confirm")
        key = c and c.get("id")
        if not c or key == self.asked:
            if not c:
                self.asked = None
            return
        self.asked = key
        self.present()
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.YES_NO, text=f"'{c['who']}'이(가) 연결됐어요.",
                              secondary_text=f"'{c['label']}'(으)로 등록할까요? 모르는 기기면 '아니요'를 누르세요.")
        yes = d.run() == Gtk.ResponseType.YES
        d.destroy()
        now = read_state()
        if now is None:
            self.asked = None            # 잠깐 못 읽었으면 다음에 다시 물음
            return
        if now.get("confirm") != c:
            return                   # 그사이 시간이 지나거나 끊김
        try:
            command(f"{'approve' if yes else 'reject'}:{c['id']}")
            self.tell("등록하는 중…" if yes else "거절했어요. 등록할 기기에서 다시 연결해 주세요.")
        except OSError:
            self.asked = None            # 다음 확인 때 다시 묻게
            self.tell("명령을 보내지 못했어요. 잠시 뒤 다시 물어볼게요.", error=True)

    def tell(self, text, error=False):
        self.msg.set_text(text)
        style = self.notice.get_style_context()
        (style.add_class if error else style.remove_class)("error")

    def status_of(self, name):
        """기기 상태 → (글, 준비됨 여부)"""
        st = self.state or {}
        if st.get("pairing") == name:
            return f"연결을 기다리는 중 · {st['left'] // 60}:{st['left'] % 60:02d}", True
        if st.get("active") == name:
            return "조작 중", True
        if st.get("connected") == name:
            return "연결됨", True
        return ("등록됨", True) if name in st.get("registered", ()) else ("등록이 필요해요", False)

    def refresh(self):
        for w in self.list.get_children():
            w.destroy()
        self.status = {}
        self.same_key, self.same_main = (Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL) for _ in range(2))   # 줄마다 버튼 자리를 맞춤
        row = Gtk.Box(spacing=14)
        row.pack_start(self.titles(sc.LOCAL, "다른 기기를 조작하다가 누르세요"), True, True, 0)
        row.pack_start(self.key_button(sc.LOCAL, self.cfg["local"]), False, False, 0)
        self.list.add(self.wrap(row))        # 못 돌아오면 곤란하니 맨 위에
        for d in self.cfg["devices"]:
            self.list.add(self.card(d))
        if not self.cfg["devices"]:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            empty.add(label("아직 기기가 없어요", "name"))
            empty.add(label("오른쪽 아래 + 를 눌러 맥·휴대폰·태블릿을 추가하세요.", "caption"))
            self.list.add(self.wrap(empty))
        self.list.show_all()

    @staticmethod
    def wrap(row):
        card = styled(Gtk.Box(), "card")
        card.pack_start(row, True, True, 0)
        return card

    @staticmethod
    def titles(name, under):
        """큰 이름과 그 아래 설명(글 또는 위젯)"""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        box.add(label(name, "name", ellipsize=Pango.EllipsizeMode.END))
        box.add(label(under, "caption") if isinstance(under, str) else under)
        return box

    def card(self, d):
        name, st = d["name"], self.state or {}
        ok, pairing = name in st.get("registered", ()), st.get("pairing") == name
        tile = styled(Gtk.Box(valign=Gtk.Align.CENTER), "tile")
        tile.pack_start(styled(Gtk.Label(label=name[0].upper()), "initial"), True, True, 0)
        text, ready = self.status_of(name)
        self.status[name] = label(text, *(("caption", "ready") if ready else ("caption",)))
        info = Gtk.Box(spacing=6)
        info.add(self.status[name])
        speed, scroll, reverse = sc.tune_of(d)
        info.add(label("· " + sc.LAYOUTS[d["os"]] + (f" · {cn.label(d['corner'])}" if "corner" in d else "")
                       + (" · 스크롤 반대" if reverse else "") + (f" · 속도 {speed}%" if speed != 100 else "") + (f" · 스크롤 {scroll}%" if scroll != 100 else ""),
                       "caption", ellipsize=Pango.EllipsizeMode.END))
        row = Gtk.Box(spacing=14)
        row.pack_start(tile, False, False, 0)
        row.pack_start(self.titles(name, info), True, True, 0)
        row.pack_start(self.key_button(name, d["key"]), False, False, 0)
        if st.get("active") == name:
            main = self.button("조작 중", self.use, name)
        elif pairing:
            main = self.button("그만두기", self.cancel, name)
        else:
            main = styled(self.button("조작하기", self.use, name) if ok else self.button("등록하기", self.pair, name), "primary")
        main.set_sensitive(self.state is not None and st.get("active") != name)
        self.same_main.add_widget(main)
        row.pack_start(main, False, False, 0)

        pop = Gtk.Popover()
        menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        other = next(k for k in sc.LAYOUTS if k != d["os"])
        items = [self.button(f"{sc.LAYOUTS[other]}용으로 바꾸기", self.change_os, name)]
        if ok:
            items.append(self.button("다시 등록", self.pair, name))       # 꺼져 있으면 ok 가 거짓이라 안 나옴
        mark = lambda on, text: ("✓ " if on else "") + text
        corners = Gtk.Grid(row_spacing=6, column_spacing=6, column_homogeneous=True)     # 화면 자리 그대로 3×3(가운데 = 안 씀)
        for c, (col, line) in zip((0, 6, 1, 4, None, 5, 2, 7, 3), ((x, y) for y in range(3) for x in range(3))):
            text = mark(d.get("corner") == c, cn.NAMES[c]) if c is not None else mark("corner" not in d, "안 씀")
            corners.attach(self.button(text, self.set_corner, (name, c)), col, line, 1, 1)
        speed, scroll, reverse = sc.tune_of(d)
        items += [label("모서리·가장자리로 넘어가기", "caption"), corners,
                  label("커서 속도", "caption"), self.choices(sc.SPEEDS, speed, self.set_speed, name),
                  label("스크롤 속도", "caption"), self.choices(sc.SCROLL_SPEEDS, scroll, self.set_scroll, name),
                  self.button(mark(reverse, "스크롤 반대로"), self.set_reverse, name),
                  styled(self.button("삭제", self.remove_device, name), "danger")]
        for b in items:
            for one in [b] if isinstance(b, Gtk.Button) else b.get_children() if isinstance(b, Gtk.Grid) else []:
                one.set_valign(Gtk.Align.FILL)
                one.connect("clicked", lambda _b: pop.popdown())
            menu.add(b)
        menu.show_all()
        pop.add(menu)
        more = styled(Gtk.MenuButton(label="⋯", popover=pop, valign=Gtk.Align.CENTER, tooltip_text="더 보기"), "more")
        more.get_accessible().set_name(f"{name} 더 보기")
        row.pack_start(more, False, False, 0)
        card = self.wrap(row)
        return styled(card, "active") if st.get("active") == name else card

    def key_button(self, name, key):
        waiting = name == self.waiting
        b = styled(self.button("새 키를 누르세요" if waiting else sc.text(key), self.start, name), "key")
        b.set_tooltip_text("눌러서 단축키 바꾸기")
        self.same_key.add_widget(b)
        return styled(b, "waiting") if waiting else b

    def choices(self, values, now, fn, name):
        """백분율 고르기(한 줄에 셋)"""
        grid = Gtk.Grid(row_spacing=6, column_spacing=6, column_homogeneous=True)
        for i, v in enumerate(values):
            grid.attach(self.button(("✓ " if v == now else "") + f"{v}%", fn, (name, v)), i % 3, i // 3, 1, 1)
        return grid

    @staticmethod
    def button(text, fn, name):
        b = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda _b: GLib.idle_add(lambda: fn(name) and False))   # 화면을 다시 그리면 이 버튼이 사라지므로 처리가 끝난 뒤
        return b

    def store(self, cfg, msg):
        self.waiting = None
        try:
            sc.save(self.path, cfg)
            self.cfg = cfg
            self.tell(msg)
            ok = True
        except (OSError, ValueError):
            self.tell("저장하지 못했어요. 다시 시도해 주세요.", error=True)
            ok = False
        self.refresh()
        return ok

    # ---- 단축키
    def start(self, name):
        self.waiting = None if self.waiting == name else name
        self.tell(f"'{name}'에 쓸 숫자나 기호 키 하나만 누르세요(Ctrl·Option 은 빼고). 취소는 Esc" if self.waiting else HINT)
        self.set_focus(None)
        self.refresh()

    def stop_waiting(self):
        if self.waiting:
            self.start(self.waiting)

    def on_blur(self, *_):
        self.stop_waiting()
        return False

    def on_key(self, _win, ev):
        if not self.waiting:
            return False
        if ev.keyval == Gdk.KEY_Escape:
            self.start(self.waiting)
            return True
        if ev.is_modifier:           # 버튼에 적힌 대로 Ctrl·Option 부터 눌러도 괜찮게
            return True
        key = sc.CODES.get(ev.hardware_keycode - 8)
        if not key:
            self.tell("그 키는 못 써요. 숫자나 기호 키를 누르세요.", error=True)
            return True
        other = sc.key_map(self.cfg).get(key)
        if other and other != self.waiting:
            self.tell(f"{sc.ALLOWED[key]} 키는 '{other}'에서 쓰고 있어요. 다른 키를 누르세요.", error=True)
            return True
        cfg = copy.deepcopy(self.cfg)
        if self.waiting == sc.LOCAL:
            cfg["local"] = key
        else:
            sc.device(cfg, self.waiting)["key"] = key
        self.store(cfg, "저장했어요. 바로 쓸 수 있어요.")
        return True

    # ---- 기기
    def add_device(self, _w):
        name, key = self.name.get_text().strip(), sc.free_key(self.cfg)
        if not sc.valid_name(name) or name == sc.LOCAL or sc.device(self.cfg, name):
            self.add_msg.set_text("이름이 비었거나 이미 있어요.")
            return
        if not key:
            self.add_msg.set_text("남은 단축키가 없어요. 안 쓰는 기기를 삭제하세요.")
            return
        kind = next(k for k, b in self.kinds.items() if b.get_active())
        cfg = copy.deepcopy(self.cfg)
        cfg["devices"].append({"name": name, "os": kind, "key": key})
        if self.store(cfg, f"'{name}'을(를) 추가했어요. 이제 '등록하기'를 누르세요."):
            update_icons()
            self.name.set_text("")
            self.popover.popdown()
        else:
            self.add_msg.set_text("저장하지 못했어요.")

    def send(self, cmd, text):
        try:
            command(cmd)
            self.tell(text)
        except OSError:
            self.tell("명령을 보내지 못했어요. 다시 눌러 주세요.", error=True)

    def pair(self, name):
        self.stop_waiting()
        self.send(f"pair:{name}", f"3분 안에 '{name}'의 블루투스 설정에서 'MacBook Air Keyboard'를 눌러 연결하세요.")

    def cancel(self, _name):
        self.send("cancel", "등록을 그만뒀어요.")

    def use(self, name):
        self.stop_waiting()
        self.send(f"use:{name}", f"'{name}'에 연결하는 중… 에어로 돌아올 때는 {sc.text(self.cfg['local'])}")

    def change_os(self, name):
        cfg = copy.deepcopy(self.cfg)
        d = sc.device(cfg, name)
        d["os"] = next(k for k in sc.LAYOUTS if k != d["os"])
        self.store(cfg, f"'{name}'을(를) {sc.LAYOUTS[d['os']]}용으로 바꿨어요. 다음에 조작할 때부터 적용돼요.")

    def set_corner(self, pick):
        name, c = pick
        other = sc.clashing(self.cfg, name, c) if c is not None else None
        if other:
            self.tell(f"그 자리는 '{other['name']}'의 {cn.label(other['corner'])}와 겹쳐요. 다른 자리를 고르세요.", error=True)
            return
        cfg = copy.deepcopy(self.cfg)
        d = sc.device(cfg, name)
        if c is None:
            d.pop("corner", None)
        else:
            d["corner"] = c
        later = "" if name in (self.state or {}).get("registered", ()) else " 등록을 마친 뒤부터 돼요."
        self.store(cfg, f"화면 {cn.label(c)}에 커서를 1초쯤 대고 있으면 '{name}'(으)로 넘어가요. 돌아올 때는 {cn.toward(cn.back(c))} 길게 미세요. 단축키도 그대로 돼요." + later
                   if c is not None else f"'{name}'은(는) 화면 끝으로 넘어가지 않아요.")

    def set_option(self, name, key, value, default, msg):
        """기기별 선택 설정 하나. 기본값이면 지워 둔다(예전 판이 읽어도 되게)."""
        cfg = copy.deepcopy(self.cfg)
        d = sc.device(cfg, name)
        if d is None:
            return
        if value == default:
            d.pop(key, None)
        else:
            d[key] = value
        self.store(cfg, msg)

    def set_speed(self, pick):
        name, v = pick
        self.set_option(name, "speed", v, 100, f"'{name}' 커서 속도를 {v}%로 했어요.")

    def set_scroll(self, pick):
        name, v = pick
        self.set_option(name, "scroll_speed", v, 100, f"'{name}' 스크롤 속도를 {v}%로 했어요.")

    def set_reverse(self, name):
        on = not sc.tune_of(sc.device(self.cfg, name))[2]
        self.set_option(name, "scroll_reverse", on, False, f"'{name}' 스크롤을 {'반대로' if on else '원래 방향으로'} 했어요.")

    def remove_device(self, name):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                              text=f"'{name}'을(를) 삭제할까요?", secondary_text="에어에 저장된 블루투스 등록도 함께 지워져요.")
        d.add_button("취소", Gtk.ResponseType.CANCEL)
        styled(d.add_button("삭제", Gtk.ResponseType.OK), "danger")
        d.set_default_response(Gtk.ResponseType.CANCEL)
        answer = d.run()
        d.destroy()
        if answer != Gtk.ResponseType.OK:
            return
        cfg = copy.deepcopy(self.cfg)
        cfg["devices"] = [x for x in cfg["devices"] if x["name"] != name]
        if self.store(cfg, f"'{name}'을(를) 삭제했어요. 그 기기의 블루투스 설정에서도 지워 주세요."):
            self.send(f"forget:{name}", self.msg.get_text())
            update_icons()


if __name__ == "__main__":
    def activate(app):           # 아이콘을 또 눌러도 창은 하나만(두 창이 서로 설정을 덮어쓰지 않게)
        if app.get_active_window():
            app.get_active_window().present()
            return
        load_css()
        Panel(app).show_all()

    main = Gtk.Application(application_id="kr.mfire.airhid")
    main.connect("activate", activate)
    main.run()
