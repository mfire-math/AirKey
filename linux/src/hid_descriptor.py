"""HID 보고서 형식(descriptor)과 SDP 레코드.

키보드(보고서 1번)와 마우스(보고서 2번)를 처음부터 같이 넣는다.
나중에 트랙패드를 붙일 때 형식이 바뀌면 macOS에서 페어링을 지우고 다시 해야 하기 때문이다.
"""

# 키보드: 수정키 8비트 + 예약 1바이트 + 키 6개(0x00~0xFF, 한영 LANG1=0x90 포함) / LED 출력 5비트
KEYBOARD = bytes.fromhex(
    "05010906a1018501"                   # 일반 데스크톱 / 키보드 / 모음 / 보고서 1
    "050719e029e715002501750195088102"   # 수정키 8개(1비트씩)
    "950175088103"                       # 예약 1바이트
    "950575010508190129059102"           # LED 5개(출력)
    "950175039103"                       # LED 채움 3비트
    "95067508150026ff00050719002aff008100"  # 키 6개, 0~255
    "c0"
)

# 마우스: 버튼 3개 + X·Y·세로 휠(-127~127) + 가로 스크롤(AC Pan)
MOUSE = bytes.fromhex(
    "05010902a1018502"                   # 일반 데스크톱 / 마우스 / 보고서 2
    "0901a100"                           # 포인터 / 물리 모음
    "05091901290315002501950375018102"   # 버튼 3개
    "950175058103"                       # 채움 5비트
    "0501093009310938"                   # X, Y, 휠
    "1581257f750895038106"               # -127~127, 8비트 ×3, 상대값
    "050c0a3802"                         # 소비자 / AC Pan(가로 스크롤)
    "1581257f750895018106"
    "c0c0"
)

# 미디어 키(소비자 페이지): 16비트 사용 번호 1개 — 볼륨·재생·밝기
CONSUMER = bytes.fromhex(
    "050c0901a1018503"                   # 소비자 / 소비자 제어 / 모음 / 보고서 3
    "150026ff0319002aff03"               # 0~0x3FF
    "751095018100"                       # 16비트 1개, 배열
    "c0"
)

REPORT_MAP = KEYBOARD + MOUSE + CONSUMER

# 위치 직접(절대 좌표) 포인터: 버튼 3개 + X·Y 0~32767(16비트) + 휠·가로 스크롤(쓰는 동안 포인터 입력을 이 보고서로만). 윈도우판 0.4.6 에만 있음 — 리눅스판은 아직 안 씀(REPORT_MAP 에 안 넣음)
ABS_POINTER = bytes.fromhex(
    "05010902a1018504"                   # 일반 데스크톱 / 마우스 / 보고서 4
    "0901a100"                           # 포인터 / 물리 모음
    "05091901290315002501950375018102"   # 버튼 3개
    "950175058103"                       # 채움 5비트
    "0501093009311500" "26ff7f751095028102"  # X, Y: 0~32767, 16비트 ×2, 절대값
    "09381581257f750895018106"           # 휠 -127~127, 상대값
    "050c0a38021581257f750895018106"     # 가로 스크롤(AC Pan)
    "c0c0"
)
KEYBOARD_REPORT_ID = 1
MOUSE_REPORT_ID = 2
CONSUMER_REPORT_ID = 3

HID_UUID = "00001124-0000-1000-8000-00805f9b34fb"
PSM_CTRL = 0x11
PSM_INTR = 0x13


def sdp_record(name="MacBook Air Keyboard"):
    """BlueZ ProfileManager1.RegisterProfile 에 넘길 HID SDP 레코드(XML)."""
    desc = REPORT_MAP.hex()
    return f"""<?xml version="1.0" encoding="UTF-8" ?>
<record>
  <attribute id="0x0001"><sequence><uuid value="0x1124" /></sequence></attribute>
  <attribute id="0x0004"><sequence>
    <sequence><uuid value="0x0100" /><uint16 value="0x{PSM_CTRL:04x}" /></sequence>
    <sequence><uuid value="0x0011" /></sequence>
  </sequence></attribute>
  <attribute id="0x0005"><sequence><uuid value="0x1002" /></sequence></attribute>
  <attribute id="0x0006"><sequence>
    <uint16 value="0x656e" /><uint16 value="0x006a" /><uint16 value="0x0100" />
  </sequence></attribute>
  <attribute id="0x0009"><sequence><sequence><uuid value="0x1124" /><uint16 value="0x0101" /></sequence></sequence></attribute>
  <attribute id="0x000d"><sequence><sequence>
    <sequence><uuid value="0x0100" /><uint16 value="0x{PSM_INTR:04x}" /></sequence>
    <sequence><uuid value="0x0011" /></sequence>
  </sequence></sequence></attribute>
  <attribute id="0x0100"><text value="{name}" /></attribute>
  <attribute id="0x0101"><text value="Keyboard and pointer" /></attribute>
  <attribute id="0x0102"><text value="air-bt-hid" /></attribute>
  <attribute id="0x0200"><uint16 value="0x0100" /></attribute>
  <attribute id="0x0201"><uint16 value="0x0111" /></attribute>
  <attribute id="0x0202"><uint8 value="0xc0" /></attribute>
  <attribute id="0x0203"><uint8 value="0x00" /></attribute>
  <attribute id="0x0204"><boolean value="true" /></attribute>
  <attribute id="0x0205"><boolean value="true" /></attribute>
  <attribute id="0x0206"><sequence><sequence>
    <uint8 value="0x22" /><text encoding="hex" value="{desc}" />
  </sequence></sequence></attribute>
  <attribute id="0x0207"><sequence><sequence><uint16 value="0x0409" /><uint16 value="0x0100" /></sequence></sequence></attribute>
  <attribute id="0x020b"><uint16 value="0x0100" /></attribute>
  <attribute id="0x020c"><uint16 value="0x0c80" /></attribute>
  <attribute id="0x020d"><boolean value="true" /></attribute>
  <attribute id="0x020e"><boolean value="false" /></attribute>
  <attribute id="0x020f"><uint16 value="0x0640" /></attribute>
  <attribute id="0x0210"><uint16 value="0x0320" /></attribute>
</record>
"""
