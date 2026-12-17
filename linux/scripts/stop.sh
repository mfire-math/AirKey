#!/bin/bash
# 백그라운드로 켠 에어 키보드 끄기(입력 독점은 꺼지면서 저절로 풀림)
[ "$(id -u)" = 0 ] || { echo "sudo bash $0 로 실행"; exit 1; }
pkill -f "src/bt_hid_server.py" && echo "껐어요" || echo "켜져 있지 않음"
