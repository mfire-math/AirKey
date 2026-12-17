"""복사한 글 → 키 입력. 받는 기기에 아무것도 설치하지 않으므로 글자를 대신 쳐 준다(그림·파일은 안 됨).

- 한글은 두벌식 자판 순서로 친다. 한글과 영문이 바뀌는 자리에서 한/영 전환을 넣고, 끝나면 처음 상태로 되돌린다.
- 받는 기기의 한/영 상태는 알 수 없다 → 글에 처음 나오는 글자(한글/영문)에 맞춰져 있다고 본다.
- 줄바꿈은 Shift+Enter(메신저에서 바로 보내지지 않게).
윈도우판 Core.cs 의 ClipTyper 와 같은 규칙이어야 함(tests/test_hid.py 의 GOLDEN 을 두 시험이 함께 씀).
"""
import os
import pwd
import subprocess
import sys
import unicodedata

MAX = 2000          # 이보다 길면 치지 않음(한글 2000자가 2분쯤)
SHIFT = 0x02
TOGGLE = None       # 한/영 전환 자리

_FIRST = "r R s e E f a q Q t T d w W c z x v g".split()
_MID = "k o i O j p u P h hk ho hl y n nj np nl b m ml l".split()
_LAST = " r R rt s sw sg e f fr fa fq ft fx fv fg a q qt t T d w c z x v g".split(" ")[1:]
_JAMO = ("r R rt s sw sg e E f fr fa fq ft fx fv fg a q Q qt t T d w W c z x v g".split()      # ㄱ~ㅎ (U+3131~)
         + _MID)                                                                               # ㅏ~ㅣ
_PLAIN = dict(zip("abcdefghijklmnopqrstuvwxyz", range(0x04, 0x1E)))
_PLAIN.update(zip("1234567890", range(0x1E, 0x28)))
_PLAIN.update({" ": 0x2C, "\t": 0x2B, "-": 0x2D, "=": 0x2E, "[": 0x2F, "]": 0x30, "\\": 0x31, ";": 0x33, "'": 0x34, "`": 0x35,
               ",": 0x36, ".": 0x37, "/": 0x38})
_SHIFTED = dict(zip('!@#$%^&*()_+{}|:"~<>?', '1234567890-=[]\\;\'`,./'))
_SAME = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "...", " ": " ", "　": " "}


def _key(ch):
    if ch == "\n":
        return (SHIFT, 0x28)
    if ch in _SHIFTED:
        return (SHIFT, _PLAIN[_SHIFTED[ch]])
    if "A" <= ch <= "Z":
        return (SHIFT, _PLAIN[ch.lower()])
    return (0, _PLAIN[ch]) if ch in _PLAIN else None


def _hangul(ch):
    """한글 한 글자 → 두벌식 자판의 영문 글쇠들(아니면 None)."""
    n = ord(ch) - 0xAC00
    if 0 <= n < 11172:
        last = n % 28
        return _FIRST[n // 588] + _MID[n % 588 // 28] + (_LAST[last - 1] if last else "")
    n = ord(ch) - 0x3131
    return _JAMO[n] if 0 <= n < len(_JAMO) else None


def plan(text):
    """→ ([(수정키, 키) 또는 TOGGLE, …], 칠 수 없어 건너뛴 글자 수)"""
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    out, skipped, start, now = [], 0, None, None       # start·now: True=한글 상태
    for ch in text:
        keys = _hangul(ch)
        for c in keys or _SAME.get(ch, ch):
            k = _key(c)
            if k is None:
                skipped += 1
                continue
            # ` 는 한글 상태의 맥에서 ₩ 로 나와 영문에서 쳐야 함. 숫자와 나머지 기호는 어느 상태든 같음
            need = True if keys else False if c.isalpha() or c == "`" else None
            if need is not None:
                if start is None:
                    start = now = need
                elif now != need:
                    out.append(TOGGLE)
                    now = need
            out.append(k)
    if now != start:
        out.append(TOGGLE)
    return out, skipped


def read(user):
    """에어 화면에서 복사해 둔 글. 화면은 사용자 것이라 그 사용자로 읽는다. 글이 없으면 ""."""
    pw = pwd.getpwnam(user)
    r = subprocess.run(["runuser", "-u", user, "--", "env", "DISPLAY=:0", f"HOME={pw.pw_dir}", f"XDG_RUNTIME_DIR=/run/user/{pw.pw_uid}",
                        "PYTHONIOENCODING=utf-8", sys.executable, "-I", os.path.abspath(__file__)],
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=6)
    if r.returncode:
        raise OSError(f"코드 {r.returncode}")
    return r.stdout.decode("utf-8")


if __name__ == "__main__":      # 사용자 권한으로 따로 실행됨
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk
    if Gdk.Display.get_default() is None:
        sys.exit(1)
    sys.stdout.write((Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text() or "")[:MAX + 1])
