#!/bin/bash
# 에어 터미널에서: sudo bash ~/air-bt-hid/scripts/run.sh  (화면 출력을 ~/air-hid-run.log 에도 남김 — 1단계는 고정 문자열뿐)
cd "$(dirname "$0")/.." || exit 1
H=$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)
bash scripts/setup_bluez.sh || exit 1
# 블루투스 소프트 차단(rfkill) 풀기 — 서비스 재시작 뒤 민트가 꺼 두는 경우가 있음(12-15 실기)
for r in /sys/class/rfkill/rfkill*; do [ "$(cat "$r/type")" = bluetooth ] && echo 0 > "$r/soft"; done
sleep 1
bluetoothctl power on
if [ "$1" = "--bg" ]; then
  # 터미널을 닫아도 계속(숫자 없는 페어링). 끄기: sudo bash ~/air-bt-hid/scripts/stop.sh
  shift
  setsid python3 -u src/bt_hid_server.py --agent noio "$@" > "$H/air-hid-run.log" 2>&1 < /dev/null &
  sleep 3; tail -5 "$H/air-hid-run.log"
  echo "백그라운드로 켬 — 이 터미널은 닫아도 됨. 상태는 화면 알림, 기록은 $H/air-hid-run.log"
else
  python3 -u src/bt_hid_server.py "$@" 2>&1 | tee "$H/air-hid-run.log"
fi
