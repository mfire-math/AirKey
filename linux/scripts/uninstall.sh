#!/bin/bash
# 자동 시작 지우기 + 블루투스 설정 원래대로(페어링·기기 목록은 남김)
[ "$(id -u)" = 0 ] || { echo "sudo bash $0 로 실행"; exit 1; }
systemctl disable --now air-hid.service 2>/dev/null
rm -f /etc/systemd/system/air-hid.service
systemctl daemon-reload
rm -rf /opt/air-bt-hid /usr/local/share/fonts/air-bt-hid
bash "$(dirname "$0")/restore_bluez.sh"
D=$(runuser -u "${SUDO_USER:-root}" -- xdg-user-dir DESKTOP 2>/dev/null)
rm -f "$D"/air-hid-*.desktop
echo "지웠어요"
