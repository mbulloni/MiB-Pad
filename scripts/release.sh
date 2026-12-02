#!/usr/bin/env bash
# Prepara l'archivio di una release in dist/ e stampa il comando per pubblicarla su GitHub.
#   scripts/release.sh
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="$(python3 -c 'import re; print(re.search(r"__version__ = \"([^\"]+)\"", open("mibpad/__init__.py").read()).group(1))')"
NAME="mib-pad-$VERSION"

if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "Ci sono modifiche non committate: fai prima il commit." >&2
  exit 1
fi
grep -q "^## $VERSION\$" CHANGELOG.md || { echo "CHANGELOG.md non ha la sezione «## $VERSION»." >&2; exit 1; }
.venv/bin/pytest -q || { echo "I test non passano." >&2; exit 1; }

mkdir -p dist
git archive --format=tar.gz --prefix="$NAME/" -o "dist/$NAME.tar.gz" HEAD
(cd dist && sha256sum "$NAME.tar.gz" > "$NAME.tar.gz.sha256")
# note della release = sezione del changelog
awk -v v="$VERSION" '$0=="## " v {on=1; next} /^## / {on=0} on' CHANGELOG.md > "dist/notes-$VERSION.md"

echo
echo "Pronto: dist/$NAME.tar.gz (+ .sha256)"
echo "Per pubblicare la release esegui:"
echo
echo "  gh release create v$VERSION dist/$NAME.tar.gz dist/$NAME.tar.gz.sha256 --title \"MiB-Pad $VERSION\" --notes-file dist/notes-$VERSION.md"
