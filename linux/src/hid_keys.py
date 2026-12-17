"""USB HID 키 번호(Usage Page 0x07)와 보고서 만들기. 1단계는 고정 시험 문자열만 쓴다."""

MOD_LCTRL, MOD_LSHIFT, MOD_LALT, MOD_LGUI = 0x01, 0x02, 0x04, 0x08
MOD_RCTRL, MOD_RSHIFT, MOD_RALT, MOD_RGUI = 0x10, 0x20, 0x40, 0x80

_ASCII = {}
for i, c in enumerate("abcdefghijklmnopqrstuvwxyz"):
    _ASCII[c] = (0x04 + i, 0)
    _ASCII[c.upper()] = (0x04 + i, MOD_LSHIFT)
for i, c in enumerate("1234567890"):
    _ASCII[c] = (0x1E + i, 0)
for c, code in {" ": 0x2C, "\n": 0x28, "-": 0x2D, "=": 0x2E, ".": 0x37, ",": 0x36, "/": 0x38}.items():
    _ASCII[c] = (code, 0)
for c, code in {"!": 0x1E, "_": 0x2D, "?": 0x38}.items():
    _ASCII[c] = (code, MOD_LSHIFT)


def keyboard_report(modifiers=0, keys=()):
    """인터럽트 채널로 보낼 키보드 보고서: A1 01 수정키 00 키×6."""
    k = list(keys)[:6]
    k += [0] * (6 - len(k))
    return bytes([0xA1, 0x01, modifiers & 0xFF, 0x00] + k)


def text_reports(text):
    """문자열 → (누름, 뗌) 보고서 목록. 모르는 글자는 건너뜀."""
    out = []
    for ch in text:
        if ch not in _ASCII:
            continue
        code, mod = _ASCII[ch]
        out.append(keyboard_report(mod, [code]))
        out.append(keyboard_report())
    return out
