#!/bin/bash
# 연결 실패 진단용 기록 모음(키 입력 내용은 담지 않음). 결과: ~/air-hid-logs/<시각>/
[ "$(id -u)" = 0 ] || { echo "sudo bash $0 로 실행"; exit 1; }
H=$( [ -n "$SUDO_USER" ] && getent passwd "$SUDO_USER" | cut -d: -f6 || echo /root )
O=$H/air-hid-logs/$(date +%m%d-%H%M); mkdir -p "$O"
journalctl -u bluetooth --since "-30min" --no-pager > "$O/bluetoothd.log" 2>&1
bluetoothctl show > "$O/show.txt" 2>&1
bluetoothctl devices Paired > "$O/paired.txt" 2>&1
btmgmt info > "$O/btmgmt_info.txt" 2>&1
ps -o args= -C bluetoothd > "$O/bluetoothd_args.txt"
ss -A bluetooth -a 2>/dev/null > "$O/sockets.txt"
dmesg | grep -i -E "bluetooth|hci|l2cap" | tail -80 > "$O/dmesg.txt"
echo "모음: $O"
echo "더 자세히: 다른 터미널에서 sudo btmon -w $O/hci.snoop 켜 두고 연결 시도 → Ctrl+C (1단계는 고정 문자열뿐이라 괜찮지만, 2단계부터는 실제 입력이 담기니 쓰지 말 것)"
