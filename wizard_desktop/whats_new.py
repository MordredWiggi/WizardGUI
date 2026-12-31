"""
whats_new.py – Shows once after an update what has changed.

The texts come from changelog.py, which is generated from changelog.json.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from PyQt6 import QtCore, QtWidgets

import app_settings
from app_settings import t
from changelog import APP_VERSION, CHANGELOG
from dialogs import ThemedDialog, _text_color, _wrapped_label
from style import ACCENT


def parse_version(version: object) -> Tuple[int, ...]:
    """'1.10.0' -> (1, 10, 0). Anything unreadable counts as older than all."""
    try:
        return tuple(int(part) for part in str(version).split("."))
    except ValueError:
        return ()


def releases_since(last_seen: Optional[str], releases: List[dict] = CHANGELOG) -> List[dict]:
    """Every release newer than ``last_seen``, newest first.

    ``None`` stands for versions from before this window existed.
    """
    return [r for r in releases if parse_version(r["version"]) > parse_version(last_seen)]


def mark_as_seen() -> None:
    """Remember the running version; never go back after a downgrade."""
    if parse_version(app_settings.get_last_seen_version()) < parse_version(APP_VERSION):
        app_settings.set_last_seen_version(APP_VERSION)


class WhatsNewDialog(ThemedDialog):
    _WIDTH = 400

    def __init__(self, parent: Optional[QtWidgets.QWidget], releases: List[dict]) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("news_title"))

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(24, 20, 24, 18)

        title = QtWidgets.QLabel(t("news_title"))
        title.setStyleSheet(
            f"font-size: 20px; font-weight: 700; color: {ACCENT}; background: transparent;"
        )
        layout.addWidget(title)

        content = QtWidgets.QWidget()
        content.setStyleSheet("background: transparent;")
        rows = QtWidgets.QVBoxLayout(content)
        rows.setContentsMargins(0, 0, 8, 0)
        rows.setSpacing(6)
        text_style = f"font-size: 14px; color: {_text_color()}; background: transparent;"
        for index, release in enumerate(releases):
            if index:
                rows.addSpacing(10)
            version = QtWidgets.QLabel(t("news_version", v=release["version"]))
            version.setStyleSheet(
                f"font-size: 14px; font-weight: 700; color: {ACCENT}; background: transparent;"
            )
            rows.addWidget(version)
            for change in release["changes"]:
                text = change.get(app_settings.get_language()) or change["en"]
                row = QtWidgets.QHBoxLayout()
                bullet = QtWidgets.QLabel("•")
                bullet.setStyleSheet(text_style)
                row.addWidget(bullet, 0, QtCore.Qt.AlignmentFlag.AlignTop)
                row.addWidget(_wrapped_label(text, text_style, self._WIDTH - 40), 1)
                rows.addLayout(row)
        rows.addStretch()

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: transparent; border: none;")
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        scroll.setFixedWidth(self._WIDTH)
        # As tall as needed; scrolls after skipping many versions.
        scroll.setFixedHeight(min(content.sizeHint().height() + 4, 420))
        layout.addWidget(scroll)

        self.btn_close = QtWidgets.QPushButton(t("news_close"))
        self.btn_close.setObjectName("primary")
        self.btn_close.setDefault(True)
        self.btn_close.clicked.connect(self.accept)
        layout.addWidget(self.btn_close, 0, QtCore.Qt.AlignmentFlag.AlignRight)
