"""기기 목록과 전환 단축키(Ctrl+Option+키). 설정판(settings_panel.py)이 저장하고, 본 프로그램이 1초 안에 다시 읽는다."""
import json
import os
import stat

import corner as cn

LOCAL = "에어로 돌아오기"
PASTE = "복사한 글 넣기"      # 조작 중에만 Ctrl+Option+V(바꾸지 않음)
PASTE_KEY = "KEY_V"
PASTE_TEXT = "Ctrl + Option + V"
# 키 배치는 두 가지: mac=오른쪽 ⌘ 이 Ctrl+Space / windows=⌘ 이 Ctrl, 오른쪽 ⌘ 이 한/영
LAYOUTS = {"mac": "맥 · 아이패드 · 아이폰", "windows": "윈도우 · 갤럭시"}
NAME_MAX = 12
# 기기별 선택 설정(넣은 기기만): corner=넘어가는 자리(corner.py 0~7), speed=커서 속도(%), scroll_speed=스크롤 속도(%), scroll_reverse=스크롤 반대로
# 목록은 윈도우판 Settings.Speeds·ScrollSpeeds 와 같게
SPEEDS = (50, 75, 100, 125, 150, 200)
SCROLL_SPEEDS = (50, 75, 100, 150, 200, 300)
OPTIONS = {"corner", "speed", "scroll_speed", "scroll_reverse"}


def defaults():
    return {"local": "KEY_GRAVE", "devices": []}


# 숫자·기호만 허용: 리눅스가 Ctrl+Alt+글자(터미널·잠금)·F1~F12(콘솔 전환)를 이미 쓰기 때문
ALLOWED = {f"KEY_{n}": str(n) for n in range(10)}
ALLOWED.update({
    "KEY_GRAVE": "₩", "KEY_MINUS": "-", "KEY_EQUAL": "=", "KEY_LEFTBRACE": "[", "KEY_RIGHTBRACE": "]",
    "KEY_BACKSLASH": "\\", "KEY_SEMICOLON": ";", "KEY_APOSTROPHE": "'", "KEY_COMMA": ",", "KEY_DOT": ".",
    "KEY_SLASH": "/",
})
# 리눅스 키 번호(화면의 hardware_keycode - 8)
CODES = {2: "KEY_1", 3: "KEY_2", 4: "KEY_3", 5: "KEY_4", 6: "KEY_5", 7: "KEY_6", 8: "KEY_7", 9: "KEY_8",
         10: "KEY_9", 11: "KEY_0", 12: "KEY_MINUS", 13: "KEY_EQUAL", 26: "KEY_LEFTBRACE", 27: "KEY_RIGHTBRACE",
         39: "KEY_SEMICOLON", 40: "KEY_APOSTROPHE", 41: "KEY_GRAVE", 43: "KEY_BACKSLASH", 51: "KEY_COMMA",
         52: "KEY_DOT", 53: "KEY_SLASH"}


def path_for(home):
    return os.path.join(home, ".config", "air-hid", "shortcuts.json")


def valid_name(name):
    return isinstance(name, str) and 0 < len(name) <= NAME_MAX and name == name.strip() and name.isprintable()


def valid(cfg):
    """이름·키 배치·키가 올바르고, 이름·키가 서로 겹치지 않고, 넘어가는 자리가 서로 부딪히지 않아야 한다(cn.clash)."""
    if not isinstance(cfg, dict) or set(cfg) != {"local", "devices"} or not isinstance(cfg["devices"], list):
        return False
    for d in cfg["devices"]:
        if not (isinstance(d, dict) and set(d) - OPTIONS == {"name", "os", "key"} and valid_name(d["name"])
                and d["name"] not in (LOCAL, PASTE) and isinstance(d["os"], str) and d["os"] in LAYOUTS):
            return False
        if "corner" in d and not (type(d["corner"]) is int and 0 <= d["corner"] < cn.COUNT):
            return False
        if ("speed" in d and not (type(d["speed"]) is int and d["speed"] in SPEEDS)
                or "scroll_speed" in d and not (type(d["scroll_speed"]) is int and d["scroll_speed"] in SCROLL_SPEEDS)
                or "scroll_reverse" in d and type(d["scroll_reverse"]) is not bool):
            return False
    corners = [d["corner"] for d in cfg["devices"] if "corner" in d]
    if any(cn.clash(a, b) for i, a in enumerate(corners) for b in corners[i + 1:]):
        return False
    keys = [cfg["local"]] + [d["key"] for d in cfg["devices"]]
    names = [d["name"] for d in cfg["devices"]]
    return (all(isinstance(k, str) and k in ALLOWED for k in keys)
            and len(set(keys)) == len(keys) and len(set(names)) == len(names))


def key_map(cfg):
    """키 → 기기 이름 또는 LOCAL."""
    return {cfg["local"]: LOCAL, **{d["key"]: d["name"] for d in cfg["devices"]}}


def device(cfg, name):
    return next((d for d in cfg["devices"] if d["name"] == name), None)


def at_corner(cfg, corner):
    """그 자리를 쓰는 기기(없으면 None)"""
    return next((d for d in cfg["devices"] if d.get("corner") == corner), None)


def clashing(cfg, name, corner):
    """name 말고 그 자리와 부딪히는 자리를 쓰는 기기(없으면 None)"""
    return next((d for d in cfg["devices"] if d["name"] != name and "corner" in d and cn.clash(d["corner"], corner)), None)


def tune_of(d):
    """(커서 속도, 스크롤 속도, 스크롤 반대) — 없으면 100%·100%·원래 방향"""
    d = d or {}
    return d.get("speed", 100), d.get("scroll_speed", 100), d.get("scroll_reverse", False)


def free_key(cfg):
    used = key_map(cfg)
    return next((k for k in CODES.values() if k not in used), None)


def read_user_file(path, uid=None, limit=8192):
    """관리자 권한으로 사용자 파일을 읽을 때: 링크·파이프를 따라가지 않고, uid 를 주면 그 사용자의 일반 파일만. 아니면 OSError."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or (uid is not None and st.st_uid != uid):
            raise PermissionError(path)
        return f.read(limit).decode("utf-8")


def load(path, uid=None):
    """잘못됐거나 없으면 기본값."""
    try:
        cfg = json.loads(read_user_file(path, uid))
    except (OSError, ValueError):
        return defaults()
    return cfg if valid(cfg) else defaults()


def save(path, cfg):
    if not valid(cfg):
        raise ValueError("이름이나 단축키가 겹치거나 쓸 수 없음")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def text(key):
    return f"Ctrl + Option + {ALLOWED[key]}"
