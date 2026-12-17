#!/bin/bash
# 바탕화면 아이콘(일반 사용자로 실행): 설정판에 있는 기기들 · 에어로 돌아오기 · 에어 키보드(설정판)
# 설치할 때와, 설정판에서 기기를 추가·삭제할 때 실행됨
SRC=$(cd "$(dirname "$0")/../src" && pwd)
D=$(xdg-user-dir DESKTOP); mkdir -p "$D" "$HOME/.local/bin"
H="$HOME/.local/bin/air-hid-cmd"
cat > "$H" <<'SH'
#!/bin/bash
# 에어 키보드 조종: air-hid-cmd use:기기이름 | local
printf '%s' "$1" > "$HOME/.air-hid-cmd.tmp" && mv "$HOME/.air-hid-cmd.tmp" "$HOME/.air-hid-cmd"
SH
chmod +x "$H"
rm -f "$D"/air-hid-*.desktop
PYTHONDONTWRITEBYTECODE=1 python3 - "$SRC" "$D" "$H" <<'PY'
import os, sys
src, desk, cmd = sys.argv[1:]
sys.path.insert(0, src)
import shortcuts as sc

def quote(arg):      # 바탕화면 파일 규칙: 큰따옴표로 감싸고 \\ " ` $ 는 이중으로 피함
    for c in '\\"`$':
        arg = arg.replace(c, '\\' + c)
    return '"' + arg.replace('\\', '\\\\').replace('%', '%%') + '"'

icons = [(d["name"], "computer", [cmd, "use:" + d["name"]]) for d in sc.load(sc.path_for(os.path.expanduser("~")))["devices"]]
icons += [(sc.LOCAL, "input-keyboard", [cmd, "local"]),
          ("에어 키보드", "preferences-desktop-keyboard", ["/usr/bin/python3", os.path.join(src, "settings_panel.py")])]
for n, (name, icon, args) in enumerate(icons, 1):
    with open(os.path.join(desk, f"air-hid-{n:02d}.desktop"), "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\nName=⌨ %s\nIcon=%s\nExec=%s\nTerminal=false\n"
                % (name.replace("\\", "\\\\"), icon, " ".join(map(quote, args))))
PY
for f in "$D"/air-hid-*.desktop; do
  chmod +x "$f"
  gio set -t string "$f" metadata::xfce-exe-checksum "$(sha256sum "$f" | cut -d' ' -f1)" 2>/dev/null
  gio set "$f" metadata::trusted true 2>/dev/null
done
ls "$D" | grep air-hid
