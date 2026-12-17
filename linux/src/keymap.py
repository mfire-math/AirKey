"""리눅스 evdev 키 이름 → USB HID 번호. 리눅스 키 번호를 그대로 보내지 않는다."""

MODIFIERS = {
    "KEY_LEFTCTRL": 0x01, "KEY_LEFTSHIFT": 0x02, "KEY_LEFTALT": 0x04, "KEY_LEFTMETA": 0x08,
    "KEY_RIGHTCTRL": 0x10, "KEY_RIGHTSHIFT": 0x20, "KEY_RIGHTALT": 0x40, "KEY_RIGHTMETA": 0x80,
}

KEYS = {}
for _i, _c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    KEYS[f"KEY_{_c}"] = 0x04 + _i
for _i, _c in enumerate("1234567890"):
    KEYS[f"KEY_{_c}"] = 0x1E + _i
for _i in range(12):
    KEYS[f"KEY_F{_i + 1}"] = 0x3A + _i
KEYS.update({
    "KEY_ENTER": 0x28, "KEY_ESC": 0x29, "KEY_BACKSPACE": 0x2A, "KEY_TAB": 0x2B, "KEY_SPACE": 0x2C,
    "KEY_MINUS": 0x2D, "KEY_EQUAL": 0x2E, "KEY_LEFTBRACE": 0x2F, "KEY_RIGHTBRACE": 0x30,
    "KEY_BACKSLASH": 0x31, "KEY_SEMICOLON": 0x33, "KEY_APOSTROPHE": 0x34, "KEY_GRAVE": 0x35,
    "KEY_COMMA": 0x36, "KEY_DOT": 0x37, "KEY_SLASH": 0x38, "KEY_CAPSLOCK": 0x39,
    "KEY_INSERT": 0x49, "KEY_HOME": 0x4A, "KEY_PAGEUP": 0x4B, "KEY_DELETE": 0x4C, "KEY_END": 0x4D,
    "KEY_PAGEDOWN": 0x4E, "KEY_RIGHT": 0x4F, "KEY_LEFT": 0x50, "KEY_DOWN": 0x51, "KEY_UP": 0x52,
    # 외장 키보드: 숫자판·그 밖의 키
    "KEY_SYSRQ": 0x46, "KEY_SCROLLLOCK": 0x47, "KEY_PAUSE": 0x48, "KEY_COMPOSE": 0x65,
    "KEY_NUMLOCK": 0x53, "KEY_KPSLASH": 0x54, "KEY_KPASTERISK": 0x55, "KEY_KPMINUS": 0x56, "KEY_KPPLUS": 0x57,
    "KEY_KPENTER": 0x58, "KEY_KP0": 0x62, "KEY_KPDOT": 0x63, **{f"KEY_KP{_i}": 0x58 + _i for _i in range(1, 10)},
    "KEY_102ND": 0x64, "KEY_HANJA": 0x91,
})

# 맨 윗줄(fn 없이) 미디어 키 → 소비자 페이지 번호
CONSUMER = {
    "KEY_BRIGHTNESSDOWN": 0x70, "KEY_BRIGHTNESSUP": 0x6F,
    "KEY_PREVIOUSSONG": 0xB6, "KEY_PLAYPAUSE": 0xCD, "KEY_NEXTSONG": 0xB5,
    "KEY_MUTE": 0xE2, "KEY_VOLUMEDOWN": 0xEA, "KEY_VOLUMEUP": 0xE9, "KEY_EJECTCD": 0xB8,
}
