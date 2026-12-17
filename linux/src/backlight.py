"""다른 기기를 조작하는 동안 에어 화면을 절반 밝기로, 돌아오면 원래대로."""
import os
import threading

BASE = "/sys/class/backlight"
DIM = 0.5
ORDER = {"firmware": 0, "platform": 1, "raw": 2}     # 커널 문서가 권하는 순서


def _read(path):
    with open(path, encoding="ascii") as f:
        return f.read().strip()


def find(base=BASE):
    """밝기 장치 폴더 하나(없으면 None)."""
    found = []
    try:
        for name in sorted(os.listdir(base)):
            d = os.path.join(base, name)
            try:
                found.append((ORDER.get(_read(os.path.join(d, "type")), 9), d))
            except OSError:
                continue
    except OSError:
        pass
    return min(found)[1] if found else None


class Backlight:
    def __init__(self, path=None):
        self.path = path or find()
        self.saved = None        # (원래 밝기, 낮춘 밝기)
        self.lock = threading.RLock()     # 꺼질 때는 다른 스레드가 되돌림

    def _get(self, name="brightness"):
        return int(_read(os.path.join(self.path, name)))

    def _set(self, value):
        with open(os.path.join(self.path, "brightness"), "w", encoding="ascii") as f:
            f.write(str(value))

    def dim(self):
        with self.lock:
            self._dim()

    def restore(self):
        with self.lock:
            self._restore()

    def _dim(self):
        """이미 절반보다 어두우면 그대로 둔다."""
        if not self.path or self.saved:
            return
        try:
            now, low = self._get(), int(self._get("max_brightness") * DIM)
            if now > low:
                self.saved = (now, low)          # 먼저 적어 둬야 낮추는 순간 꺼져도 되돌림
                self._set(low)
                self.saved = (now, self._get())
        except (OSError, ValueError) as e:
            print(f"화면 밝기를 못 낮춤: {e}", flush=True)

    def _restore(self):
        """그사이 사용자가 밝기를 직접 바꿨으면 건드리지 않는다."""
        if not self.saved:
            return
        (old, low), self.saved = self.saved, None
        try:
            if self._get() == low:
                self._set(old)
        except (OSError, ValueError) as e:
            print(f"화면 밝기를 못 되돌림: {e}", flush=True)
