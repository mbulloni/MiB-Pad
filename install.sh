#!/usr/bin/env bash
# Installa MiB-Pad per l'utente corrente (nessun permesso di amministratore).
#
#   ./install.sh              installa o aggiorna da questa cartella
#   ./install.sh --update     come sopra, usato dall'aggiornamento integrato (non tocca le librerie di sistema)
#   ./install.sh --repair     come install: ricrea l'ambiente Python se non funziona più (dopo un upgrade di Ubuntu)
#   ./install.sh --uninstall  rimuove programma, comando, voce di menu e icona (le impostazioni restano)
#
# Dove: programma in ~/.local/share/mib-pad/app, ambiente Python in ~/.local/share/mib-pad/venv,
# comando ~/.local/bin/mib-pad. MIBPAD_PREFIX cambia ~/.local (prove).
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${MIBPAD_PREFIX:-$HOME/.local}"
BASE="$PREFIX/share/mib-pad"
APP="$BASE/app"
VENV="$BASE/venv"
VENDOR="$BASE/vendor"
BIN="$PREFIX/bin/mib-pad"
DESKTOP="$PREFIX/share/applications/mib-pad.desktop"
ICONS="$PREFIX/share/icons/hicolor"
MODE="${1:-install}"

say() { printf '%s\n' "$*"; }
warn() { printf 'Attenzione: %s\n' "$*" >&2; }

if [[ "$MODE" == "--uninstall" ]]; then
  rm -rf "$APP" "$VENV" "$VENDOR" "$BIN" "$DESKTOP"
  for s in 16 24 32 48 64 128 256 512; do rm -f "$ICONS/${s}x${s}/apps/mib-pad.png"; done
  rmdir "$BASE" 2>/dev/null || true
  command -v update-desktop-database >/dev/null && update-desktop-database "$PREFIX/share/applications" 2>/dev/null || true
  say "MiB-Pad rimosso. Le impostazioni sono rimaste in ~/.config/mib-pad."
  exit 0
fi

PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null || { warn "python3 non trovato"; exit 1; }
"$PY" - <<'PYCHECK' || { warn "serve Python 3.10 o più recente"; exit 1; }
import sys
sys.exit(0 if sys.version_info >= (3, 10) else 1)
PYCHECK
[[ -d "$SRC/mibpad" && -f "$SRC/requirements.txt" ]] || { warn "esegui lo script dalla cartella di MiB-Pad"; exit 1; }

mkdir -p "$BASE" "$(dirname "$BIN")" "$(dirname "$DESKTOP")"

# 1. ambiente Python e librerie (prima di toccare il programma: se fallisce, la versione installata resta com'è)
# Dopo un aggiornamento di Ubuntu il Python di sistema cambia versione (es. 3.12 → 3.13/3.14): l'ambiente
# creato prima punta a un interprete che non c'è più, oppure ha le librerie compilate per la versione vecchia.
# In questi casi lo ricreo da zero.
need_pip=0
sys_ver="$("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
# versione con cui è stato creato l'ambiente (bin/python può puntare a /usr/bin/python3, che ora è un'altra versione)
venv_ver="$(sed -n 's/^version[_a-z]* *= *\([0-9]*\.[0-9]*\).*/\1/p' "$VENV/pyvenv.cfg" 2>/dev/null | head -n 1 || true)"
run_ver="$("$VENV/bin/python" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true)"
if [[ -z "$run_ver" || "$run_ver" != "$sys_ver" || ( -n "$venv_ver" && "$venv_ver" != "$sys_ver" ) ]]; then
  if [[ -e "$VENV" || -L "$VENV/bin/python" ]]; then
    say "L'ambiente Python non è più valido (Python ${venv_ver:-$run_ver}, ora $sys_ver): lo ricreo…"
  else
    say "Creo l'ambiente Python…"
  fi
  rm -rf "$VENV"
  "$PY" -m venv "$VENV"
  need_pip=1
elif ! "$VENV/bin/python" -c 'import PySide6.QtWidgets' >/dev/null 2>&1; then
  need_pip=1
fi
if [[ ! -f "$APP/requirements.txt" ]] || ! cmp -s "$SRC/requirements.txt" "$APP/requirements.txt"; then
  need_pip=1
fi
if [[ "$need_pip" == 1 ]]; then
  say "Installo le librerie (la prima volta può richiedere qualche minuto)…"
  "$VENV/bin/pip" install --disable-pip-version-check --default-timeout=120 --retries 5 -q -r "$SRC/requirements.txt"
fi

# 2. programma: copia in una cartella nuova e sostituzione in un colpo solo
rm -rf "$APP.new"
mkdir -p "$APP.new"
cp -a "$SRC/mibpad" "$APP.new/mibpad"
find "$APP.new" -name __pycache__ -type d -prune -exec rm -rf {} +
for f in requirements.txt install.sh LICENSE README.md; do [[ -f "$SRC/$f" ]] && cp "$SRC/$f" "$APP.new/$f"; done
mkdir -p "$APP.new/build"
[[ -d "$SRC/build/icons" ]] && cp -a "$SRC/build/icons" "$APP.new/build/icons"
echo "installato da $(basename "$SRC")" > "$APP.new/.installed"
rm -rf "$APP.old"
[[ -d "$APP" ]] && mv "$APP" "$APP.old"
mv "$APP.new" "$APP"
rm -rf "$APP.old"

# 3. libreria Qt per X11 (solo alla prima installazione): senza, la finestra non si apre
LD_EXTRA=""
if [[ "$MODE" != "--update" && -z "${MIBPAD_SKIP_SYSLIBS:-}" ]]; then
  if ! ldconfig -p 2>/dev/null | grep -q 'libxcb-cursor\.so\.0' && [[ ! -e "$VENDOR/usr/lib/x86_64-linux-gnu/libxcb-cursor.so.0" ]]; then
    say "Scarico libxcb-cursor0 (senza permessi di amministratore)…"
    tmp="$(mktemp -d)"
    if (cd "$tmp" && apt-get download libxcb-cursor0 >/dev/null 2>&1 && dpkg -x libxcb-cursor0_*.deb "$VENDOR"); then
      :
    else
      warn "non sono riuscito a scaricare libxcb-cursor0: installala con  sudo apt install libxcb-cursor0"
    fi
    rm -rf "$tmp"
  fi
fi
[[ -d "$VENDOR/usr/lib/x86_64-linux-gnu" ]] && LD_EXTRA="$VENDOR/usr/lib/x86_64-linux-gnu"

# 4. comando, voce di menu, icone
{
  echo '#!/bin/sh'
  if [[ -n "$LD_EXTRA" ]]; then
    echo "LD_LIBRARY_PATH=\"$LD_EXTRA\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}\" \\"
  fi
  echo "if ! \"$VENV/bin/python\" -c 'import PySide6' >/dev/null 2>&1; then"
  echo "  echo \"MiB-Pad: l'ambiente Python non funziona più (succede dopo un aggiornamento di Ubuntu).\" >&2"
  echo "  echo \"Per ripararlo:  bash $APP/install.sh --repair\" >&2"
  echo "  command -v notify-send >/dev/null && notify-send 'MiB-Pad non si avvia' 'Ambiente Python da ricreare: bash $APP/install.sh --repair'"
  echo "  exit 1"
  echo "fi"
  echo "PYTHONPATH=\"$APP\" exec \"$VENV/bin/python\" -m mibpad \"\$@\""
} > "$BIN"
chmod +x "$BIN"

cat > "$DESKTOP" <<DESK
[Desktop Entry]
Type=Application
Name=MiB-Pad
GenericName=Editor di testo
Comment=Editor di testo per sviluppatori
Exec=$BIN %F
Icon=mib-pad
Terminal=false
Categories=Development;TextEditor;
MimeType=text/plain;text/x-python;text/x-php;application/json;text/html;text/css;application/javascript;text/markdown;application/x-shellscript;application/sql;
StartupWMClass=MiB-Pad
DESK

if [[ -d "$APP/build/icons" ]]; then
  for s in 16 24 32 48 64 128 256 512; do
    if [[ -f "$APP/build/icons/${s}x${s}.png" ]]; then
      mkdir -p "$ICONS/${s}x${s}/apps"
      cp "$APP/build/icons/${s}x${s}.png" "$ICONS/${s}x${s}/apps/mib-pad.png"
    fi
  done
  command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -f -t "$ICONS" >/dev/null 2>&1 || true
fi
command -v update-desktop-database >/dev/null && update-desktop-database "$(dirname "$DESKTOP")" 2>/dev/null || true

VERSION="$("$VENV/bin/python" -c "import sys; sys.path.insert(0, '$APP'); import mibpad; print(mibpad.__version__)")"
say "MiB-Pad $VERSION installato: comando 'mib-pad' e voce nel menu delle applicazioni."
case ":$PATH:" in *":$(dirname "$BIN"):"*) ;; *) warn "$(dirname "$BIN") non è nel PATH: usa il menu delle applicazioni o aggiungilo." ;; esac
