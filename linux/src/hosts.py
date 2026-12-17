"""등록된 기기(/var/lib/air-hid/hosts.json, 관리자만 씀): 이름 → 블루투스 주소. 이름·키 배치·단축키는 shortcuts.py."""
import json
import os
import re
import threading

import shortcuts as sc

ADDR = re.compile(r"([0-9A-F]{2}:){5}[0-9A-F]{2}")


def clean(data):
    """이름 → {"addr": 주소} 모양인 것만."""
    if not isinstance(data, dict):
        return {}
    return {k: {"addr": v["addr"].upper()} for k, v in data.items()
            if sc.valid_name(k) and isinstance(v, dict) and isinstance(v.get("addr"), str) and ADDR.fullmatch(v["addr"].upper())}


class Hosts:
    """접속 받는 스레드와 입력 스레드가 함께 쓰므로 잠근다."""

    def __init__(self, path, old=None, uid=None):
        """old: 12-16 이전에 쓰던 사용자 폴더의 목록 — 새 파일이 없을 때 한 번만 가져온다."""
        self.path, self.lock, self.data = path, threading.RLock(), {}
        for p, owner in ((path, None), (old, uid)):
            if p and not self.data and not (p == old and os.path.exists(path)):
                try:
                    self.data = clean(json.loads(sc.read_user_file(p, owner)))
                except (OSError, ValueError):
                    pass
        if self.data and not os.path.exists(path):
            self.save()

    def names(self):
        with self.lock:
            return list(self.data)

    def addr(self, label):
        with self.lock:
            return (self.data.get(label) or {}).get("addr")

    def label_of(self, addr):
        with self.lock:
            return next((label for label, h in self.data.items() if h["addr"] == (addr or "").upper()), None)

    def add(self, label, addr):
        with self.lock:
            # 같은 기기를 다른 이름으로 다시 등록하면 옮김
            self.data = {k: h for k, h in self.data.items() if h["addr"] != addr.upper()}
            self.data[label] = {"addr": addr.upper()}
            self.save()

    def forget(self, label):
        """목록에서 지우고 그 주소를 돌려줌(없으면 None)."""
        with self.lock:
            addr = self.addr(label)
            if self.data.pop(label, None) is not None:
                self.save()
            return addr

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)
