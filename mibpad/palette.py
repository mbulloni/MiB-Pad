"""Palette di ricerca rapida: comandi (>), vai a file, riga (:), simboli (@)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from .themes import THEMES


@dataclass
class Item:
    label: str
    detail: str = ""
    run: Callable[[], None] | None = None


class Palette(QDialog):
    def __init__(self, parent, provider: Callable[[str], tuple[list[Item], str]], theme: str = "dark"):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.provider = provider
        self.items: list[Item] = []
        t = THEMES.get(theme, THEMES["dark"])
        self.setStyleSheet(
            f"QDialog{{background:{t['gutter']};border:1px solid {t['accent']};}}"
            f"QLineEdit{{background:{t['bg']};color:{t['fg']};border:1px solid {t['gutter_fg']};"
            f"padding:6px;font-size:14px;}}"
            f"QListWidget{{background:{t['gutter']};color:{t['fg']};border:none;font-size:13px;}}"
            f"QListWidget::item{{padding:4px 8px;}}"
            f"QListWidget::item:selected{{background:{t['accent']};color:#ffffff;}}"
            f"QLabel{{color:{t['gutter_fg']};padding:2px 8px;}}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.edit = QLineEdit()
        self.hint = QLabel()
        self.list = QListWidget()
        lay.addWidget(self.edit)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.hint)
        self.edit.textChanged.connect(self.refresh)
        self.edit.installEventFilter(self)
        self.list.itemActivated.connect(lambda _: self.accept_current())
        self.list.itemClicked.connect(lambda _: self.accept_current())
        w = min(720, max(480, parent.width() // 2))
        self.resize(w, 380)

    def open(self, prefix: str = "") -> None:
        p = self.parentWidget()
        g = p.geometry()
        origin = p.mapToGlobal(p.rect().topLeft())
        self.move(origin.x() + (g.width() - self.width()) // 2, origin.y() + 60)
        self.edit.setText(prefix)
        self.refresh()
        self.show()
        self.edit.setFocus()

    def refresh(self) -> None:
        self.items, hint = self.provider(self.edit.text())
        self.list.clear()
        for it in self.items[:200]:
            lw = QListWidgetItem(it.label + (f"    {it.detail}" if it.detail else ""))
            self.list.addItem(lw)
        if self.list.count():
            self.list.setCurrentRow(0)
        self.hint.setText(hint)

    def accept_current(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self.items):
            run = self.items[row].run
            self.close()
            if run:
                run()

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.edit and ev.type() == QEvent.Type.KeyPress:
            k = ev.key()
            if k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                row = self.list.currentRow() + (1 if k == Qt.Key.Key_Down else -1)
                self.list.setCurrentRow(max(0, min(self.list.count() - 1, row)))
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.accept_current()
                return True
            if k == Qt.Key.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, ev)
