#!/bin/bash
# bluetoothd 의 input 플러그인만 끈다(에어가 HID 장치 역할로 PSM 17·19 를 쓰려면 필요).
# 위험: 에어 자체에 블루투스 키보드·마우스를 붙여 쓰는 기능이 꺼짐. 되돌리기: sudo bash scripts/restore_bluez.sh
set -e
[ "$(id -u)" = 0 ] || { echo "sudo bash $0 로 실행"; exit 1; }
D=/etc/systemd/system/bluetooth.service.d
F=$D/10-air-hid.conf
# 원래 명령줄 전체(인자 포함)를 살려서 -P input 만 덧붙임
ORIG=$(systemctl show -p ExecStart bluetooth | sed -n 's/.*argv\[\]=\([^;]*\);.*/\1/p' | sed 's/ *$//')
[ -x "${ORIG%% *}" ] || { echo "bluetoothd 경로를 못 찾음: '$ORIG'"; exit 1; }
case "$ORIG" in *"-P input"*|*"--noplugin=input"*) echo "이미 input 꺼짐: $ORIG"; exit 0;; esac
mkdir -p "$D"
[ -f "$F" ] && cp "$F" "$F.bak-$(date +%m%d%H%M)"
printf '[Service]\nExecStart=\nExecStart=%s -P input\n' "$ORIG" > "$F"
systemctl daemon-reload
systemctl restart bluetooth
sleep 2
echo "설정 파일: $F"; cat "$F"
ps -o args= -C bluetoothd
