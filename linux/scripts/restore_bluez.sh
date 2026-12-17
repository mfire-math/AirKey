#!/bin/bash
# setup_bluez.sh 로 바꾼 것을 원래대로(input 플러그인 다시 켬). 페어링 정보는 그대로 둠.
set -e
[ "$(id -u)" = 0 ] || { echo "sudo bash $0 로 실행"; exit 1; }
rm -f /etc/systemd/system/bluetooth.service.d/10-air-hid.conf
rmdir /etc/systemd/system/bluetooth.service.d 2>/dev/null || true
systemctl daemon-reload
systemctl restart bluetooth
sleep 2
ps -o args= -C bluetoothd
echo "원래대로 됨. 맥 쪽 'MacBook Air Keyboard' 는 맥 블루투스 설정에서 '이 기기 지우기'."
