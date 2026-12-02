"""Finestra di impostazioni del formattatore SQL, con anteprima dal vivo."""
from __future__ import annotations

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QPlainTextEdit, QSpinBox, QVBoxLayout, QWidget)

from .sqlformat import SqlOptions, format_sql

SAMPLE = ("select c.id, c.name, count(o.id) as orders, case when sum(o.total)>1000 then 'gold' else 'base' end "
          "as tier from customers c left join orders o on o.customer_id=c.id and o.status='paid' "
          "where c.active=1 and (c.country='IT' or c.vip=1) and c.id in (select customer_id from newsletter "
          "where lang='it') group by c.id, c.name having count(o.id)>0 order by orders desc limit 20;")

STYLES = [("A blocchi (elenco rientrato sotto la parola chiave)", "block"),
          ("Allineato (elementi sotto il primo)", "aligned"),
          ("River (parole chiave allineate a destra)", "river")]
CASES = [("MAIUSCOLO", "upper"), ("minuscolo", "lower"), ("Iniziale maiuscola", "capitalize"), ("Invariato", "keep")]
COMMAS = [("Alla fine della riga", "after"), ("All'inizio della riga", "before")]

DEFAULTS = {"style": "block", "keyword_case": "upper", "function_case": "upper", "comma": "after",
            "max_width": 100, "align_columns": True, "blank_lines": 1}


def _combo(items: list[tuple[str, str]], current: str) -> QComboBox:
    c = QComboBox()
    for label, value in items:
        c.addItem(label, value)
    i = c.findData(current)
    c.setCurrentIndex(max(0, i))
    return c


class SqlSettingsDialog(QDialog):
    def __init__(self, parent: QWidget, values: dict, unit: str = "    "):
        super().__init__(parent)
        self.setWindowTitle("Formattazione SQL")
        self.resize(820, 560)
        self.unit = unit
        v = {**DEFAULTS, **values}
        self.style = _combo(STYLES, v["style"])
        self.kw = _combo(CASES, v["keyword_case"])
        self.fn = _combo(CASES, v["function_case"])
        self.comma = _combo(COMMAS, v["comma"])
        self.width = QSpinBox()
        self.width.setRange(40, 240)
        self.width.setValue(int(v["max_width"]))
        self.blank = QSpinBox()
        self.blank.setRange(0, 3)
        self.blank.setValue(int(v["blank_lines"]))
        self.align = QCheckBox("Allinea i tipi nelle colonne di CREATE TABLE")
        self.align.setChecked(bool(v["align_columns"]))

        form = QFormLayout()
        form.addRow("Impaginazione", self.style)
        form.addRow("Parole chiave", self.kw)
        form.addRow("Funzioni", self.fn)
        form.addRow("Virgola", self.comma)
        form.addRow("Larghezza massima riga", self.width)
        form.addRow("Righe vuote tra le istruzioni", self.blank)
        form.addRow("", self.align)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        f = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        f.setStyleHint(QFont.StyleHint.Monospace)
        self.preview.setFont(f)
        self.preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
                                   | QDialogButtonBox.StandardButton.RestoreDefaults)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(self._reset)

        top = QHBoxLayout()
        left = QWidget()
        left.setLayout(form)
        top.addWidget(left, 0)
        top.addWidget(self.preview, 1)
        lay = QVBoxLayout(self)
        lay.addLayout(top, 1)
        lay.addWidget(buttons)

        for w in (self.style, self.kw, self.fn, self.comma):
            w.currentIndexChanged.connect(self._refresh)
        for w in (self.width, self.blank):
            w.valueChanged.connect(self._refresh)
        self.align.toggled.connect(self._refresh)
        self._refresh()

    def _reset(self) -> None:
        for combo, key in ((self.style, "style"), (self.kw, "keyword_case"), (self.fn, "function_case"),
                           (self.comma, "comma")):
            combo.setCurrentIndex(max(0, combo.findData(DEFAULTS[key])))
        self.width.setValue(DEFAULTS["max_width"])
        self.blank.setValue(DEFAULTS["blank_lines"])
        self.align.setChecked(DEFAULTS["align_columns"])

    def values(self) -> dict:
        return {"style": self.style.currentData(), "keyword_case": self.kw.currentData(),
                "function_case": self.fn.currentData(), "comma": self.comma.currentData(),
                "max_width": self.width.value(), "align_columns": self.align.isChecked(),
                "blank_lines": self.blank.value()}

    def _refresh(self) -> None:
        self.preview.setPlainText(format_sql(SAMPLE, SqlOptions(unit=self.unit, **self.values())))
