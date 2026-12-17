#!/bin/bash
# 자동 시작 설치: sudo bash ~/air-bt-hid/scripts/install.sh
# - 프로그램을 /opt/air-bt-hid 로 복사(관리자만 고칠 수 있게) → systemd 서비스 air-hid 로 부팅 때 켬
# - 켜져도 아이콘·단축키로 고르기 전엔 입력을 보내지 않음(로컬로 시작)
# - 되돌리기: sudo bash ~/air-bt-hid/scripts/uninstall.sh
set -e
[ "$(id -u)" = 0 ] || { echo "sudo bash $0 로 실행"; exit 1; }
U=${SUDO_USER:?sudo 로 실행하세요}
SRC=$(cd "$(dirname "$0")/.." && pwd)
[ "$SRC" != /opt/air-bt-hid ] || { echo "받은 폴더(~/air-bt-hid)의 install.sh 로 실행하세요"; exit 1; }
# 필요한 꾸러미가 없을 때만 설치(민트·우분투·데비안)
if ! /usr/bin/python3 -c 'import dbus, evdev, gi; gi.require_version("Gtk", "3.0")' 2>/dev/null || ! command -v notify-send >/dev/null; then
  command -v apt-get >/dev/null || { echo "python3-dbus python3-evdev python3-gi GTK3 notify-send 를 먼저 설치하세요"; exit 1; }
  apt-get update && apt-get install -y python3-dbus python3-evdev python3-gi gir1.2-gtk-3.0 libnotify-bin
fi
bash "$SRC/scripts/setup_bluez.sh"
systemctl stop air-hid.service 2>/dev/null || true      # 다 꺼진 뒤 새로 켜야 함
pkill -f "src/bt_hid_server.py" 2>/dev/null || true
rm -rf /opt/air-bt-hid && mkdir -p /opt/air-bt-hid
cp -R "$SRC/src" "$SRC/scripts" /opt/air-bt-hid/
if ls "$SRC"/assets/fonts/*.ttf >/dev/null 2>&1; then      # 설정판 글꼴(공개판에는 없음 → 기본 글꼴로 나옴)
  F=/usr/local/share/fonts/air-bt-hid; mkdir -p $F && cp "$SRC"/assets/fonts/*.ttf $F/ && chmod 644 $F/*.ttf && fc-cache -f $F
fi
chown -R root:root /opt/air-bt-hid && chmod -R go-w /opt/air-bt-hid
cat > /etc/systemd/system/air-hid.service <<UNIT
[Unit]
Description=Air Bluetooth keyboard/trackpad (air-bt-hid)
After=bluetooth.service
Requires=bluetooth.service

[Service]
Environment=SUDO_USER=$U
ExecStartPre=/bin/sh -c 'for r in /sys/class/rfkill/rfkill*; do [ "\$(cat \$r/type)" = bluetooth ] && echo 0 > \$r/soft; done; sleep 1; true'
ExecStartPre=-/usr/bin/bluetoothctl power on
ExecStart=/usr/bin/python3 -u /opt/air-bt-hid/src/bt_hid_server.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable air-hid.service
systemctl restart air-hid.service
I=$(id -u "$U")       # 바탕화면 아이콘을 믿는 것으로 표시하려면 로그인한 화면의 주소가 필요함
runuser -u "$U" -- env XDG_RUNTIME_DIR=/run/user/$I DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$I/bus bash /opt/air-bt-hid/scripts/make_icons.sh
sleep 3
systemctl --no-pager --lines=8 status air-hid.service | sed -n '1,4p;/air-hid\|python3/p' | tail -12
echo "설치 끝 — 바탕화면 아이콘으로 기기를 고르세요. 기록: journalctl -u air-hid -f"
