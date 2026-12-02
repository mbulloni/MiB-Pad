"""Genera gli screenshot del README (docs/img) in modo riproducibile, senza aprire finestre vere.

    QT_QPA_PLATFORM=offscreen .venv/bin/python scripts/screenshots.py
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

tmp = Path(tempfile.mkdtemp())
os.environ["MIBPAD_CONFIG"] = str(tmp / "cfg")
os.environ["MIBPAD_NO_UPDATE_CHECK"] = "1"
QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, str(tmp / "qs"))
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp / "qs"))

from mibpad import session  # noqa: E402

session.CONFIG, session.SESSION_FILE, session.BUFFERS = tmp / "cfg", tmp / "cfg" / "session.json", tmp / "cfg" / "b"
from mibpad.main_window import MainWindow  # noqa: E402
from mibpad.sqldialog import SqlSettingsDialog  # noqa: E402

CODE = '''class Cart {
    constructor(items) {
        this.items = items;
    }

    total(discounts = {}) {
        return this.items
            .filter(item => item.qty > 0)
            .map(item => {
                const rate = discounts[item.sku] ?? 0;
                if (rate > 0 && (item.qty >= 10 ||
                                 item.vip)) {
                    return item.price * item.qty * (1 - rate);
                }
                switch (item.kind) {
                    case "gift":
                        return 0;
                    default:
                        return item.price * item.qty;
                }
            })
            .reduce((a, b) => a + b, 0);
    }
}

function render(list) {
    for (const entry of list) {
        if (entry.visible) {
            console.log(entry.name);
        }
    }
}
'''
(tmp / "cart.js").write_text(CODE)
(tmp / "report.sql").write_text(
    "select c.id, c.name, count(o.id) as orders from customers c left join orders o on o.customer_id=c.id "
    "where c.active=1 and (c.country='IT' or c.vip=1) group by c.id, c.name order by orders desc;\n")

app = QApplication([])
out = ROOT / "docs" / "img"

w = MainWindow([str(tmp / "cart.js")], restore=False)
w.resize(1100, 640)
w.show()
ed = w.editor()
ed.go_to_line(13)
cur = ed.textCursor()
cur.setPosition(cur.position() + 40)
ed.setTextCursor(cur)
app.processEvents()
w.grab().save(str(out / "editor.png"))

w.open_palette(">format")
app.processEvents()
w._palette.grab().save(str(out / "palette.png"))
w._palette.close()

w.open_path(str(tmp / "report.sql"))
w.sql_run("format")
app.processEvents()
w.grab().save(str(out / "sql.png"))
d = SqlSettingsDialog(w, {"style": "aligned"})
d.show()
app.processEvents()
d.grab().save(str(out / "sql-settings.png"))
print("ok")
