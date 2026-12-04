#!/usr/bin/env bash
# Uso: ./instalar.sh            instala ou atualiza
#      ./instalar.sh --remover  desinstala
set -euo pipefail

APP_ID="io.github.shovelcheco2.Mosaico"
RAW="https://raw.githubusercontent.com/shovelcheco2/mosaico/main"
FILES=(mosaico.py mosaico.sh "$APP_ID.desktop" "$APP_ID.svg")
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
BIN="$HOME/.local/bin"

if [[ "${1:-}" == "--remover" ]]; then
  rm -rf "$DATA/mosaico"
  rm -f "$BIN/mosaico" \
        "$DATA/applications/$APP_ID.desktop" \
        "$DATA/icons/hicolor/scalable/apps/$APP_ID.svg"
  update-desktop-database "$DATA/applications" 2>/dev/null || true
  echo "Mosaico removido. As preferências em ~/.config/mosaico foram mantidas."
  exit 0
fi

deps_ok() {
  /usr/bin/python3 - 2>/dev/null <<'PY'
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk
assert (Gtk.get_major_version(), Gtk.get_minor_version()) >= (4, 12)
assert (Adw.get_major_version(), Adw.get_minor_version()) >= (1, 5)
PY
}

if ! deps_ok; then
  . /etc/os-release 2>/dev/null || true
  echo "Faltam dependências: GTK 4.12+, libadwaita 1.5+ e PyGObject. Instale com:" >&2
  case " ${ID:-} ${ID_LIKE:-} " in
    *" debian "*|*" ubuntu "*)
      echo "  sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav" >&2 ;;
    *" fedora "*)
      echo "  sudo dnf install python3-gobject gtk4 libadwaita gstreamer1-plugins-good gstreamer1-plugins-bad-free gstreamer1-libav" >&2 ;;
    *" arch "*)
      echo "  sudo pacman -S python-gobject gtk4 libadwaita gst-plugins-good gst-plugins-bad gst-libav" >&2 ;;
    *)
      echo "  (veja a seção Requisitos do README)" >&2 ;;
  esac
  echo "Depois rode este instalador de novo." >&2
  exit 1
fi

SRC="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
if [[ ! -f "$SRC/mosaico.py" ]]; then
  SRC="$(mktemp -d)"
  trap 'rm -rf "$SRC"' EXIT
  for f in "${FILES[@]}"; do
    curl -fsSL -o "$SRC/$f" "$RAW/$f"
  done
fi

install -Dm644 "$SRC/mosaico.py" "$DATA/mosaico/mosaico.py"
install -Dm755 "$SRC/mosaico.sh" "$BIN/mosaico"
install -Dm644 "$SRC/$APP_ID.desktop" "$DATA/applications/$APP_ID.desktop"
install -Dm644 "$SRC/$APP_ID.svg" "$DATA/icons/hicolor/scalable/apps/$APP_ID.svg"

update-desktop-database "$DATA/applications" 2>/dev/null || true
gtk-update-icon-cache -q "$DATA/icons/hicolor" 2>/dev/null || true

echo "Mosaico instalado. Abra pelo menu de aplicativos ou rode: mosaico"
case ":$PATH:" in
  *":$BIN:"*) ;;
  *) echo "Aviso: $BIN não está no PATH, então o comando 'mosaico' não funciona no terminal." ;;
esac
