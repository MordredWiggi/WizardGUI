"""
dialogs.py – Alle Dialog-Klassen des Wizard-GUI

• WarningDialog              – einfaches OK/Abbrechen
• SaveGameDialog             – Spiel benennen und speichern
• LoadGameDialog             – gespeicherte Spiele laden
• SavePlotDialog             – Plot als Bild speichern
• CelebrationOverlay         – animiertes Overlay für besondere Spielmomente
• SettingsDialog             – Einstellungen (Theme, Sprache, Regeln)
• GroupSelectDialog          – Join an existing group (searchable + code validation)
• GroupCreateDialog          – Create a new group (name + visibility)
• MigrationGroupDialog       – Assign groups to imported legacy games
"""

from __future__ import annotations

import webbrowser
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Optional

from PyQt6 import QtCore, QtWidgets, QtGui

from style import (
    BG_PANEL,
    BG_CARD,
    BG_DEEP,
    ACCENT,
    ACCENT_DIM,
    TEXT_MAIN,
    TEXT_DIM,
    TEXT_MAIN_L,
    SUCCESS,
    DANGER,
    LEADER,
    apply_titlebar_theme,
)
from app_settings import t, get_theme
from changelog import APP_VERSION

# ── Hilfsfunktion ─────────────────────────────────────────────────────────────


def _text_color() -> str:
    """Main text colour that stays readable in the active theme."""
    return TEXT_MAIN_L if get_theme() == "light" else TEXT_MAIN


def _wrapped_label(text: str, style: str, width: int) -> QtWidgets.QLabel:
    """Word-wrapped label that reserves its full height.

    Qt underestimates the height of wrapped labels in nested layouts, which cuts
    off the first line of longer messages.
    """
    label = QtWidgets.QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet(style)
    label.setFixedWidth(width)
    label.ensurePolished()
    label.setMinimumHeight(label.heightForWidth(width))
    return label


def _sep() -> QtWidgets.QFrame:
    line = QtWidgets.QFrame()
    line.setFrameShape(QtWidgets.QFrame.Shape.HLine)
    # Styling is handled by QSS (QFrame[frameShape="4"]) for theme support
    return line


# ── Basis-Klasse für alle Dialoge mit Theme-Titelleiste ───────────────────────


class ThemedDialog(QtWidgets.QDialog):
    """Base dialog that applies the current theme to the OS title bar."""

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        apply_titlebar_theme(self)


# ─────────────────────────────────────────────────────────────────────────────
# WarningDialog
# ─────────────────────────────────────────────────────────────────────────────


class WarningDialog(ThemedDialog):
    def __init__(
        self,
        parent: QtWidgets.QWidget,
        message: str,
        title: Optional[str] = None,
        ok_text: Optional[str] = None,
    ) -> None:
        """``title`` and ``ok_text`` replace the generic defaults, so a decision
        with consequences can name what will happen."""
        super().__init__(parent)
        self.setWindowTitle(title or t("warning_title"))
        self.setMinimumWidth(360)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(24, 24, 24, 20)

        icon_row = QtWidgets.QHBoxLayout()
        icon_lbl = QtWidgets.QLabel("⚠️")
        icon_lbl.setStyleSheet("font-size: 32px; background: transparent;")
        msg_lbl = _wrapped_label(
            message,
            f"color: {_text_color()}; font-size: 15px; background: transparent;",
            width=380,
        )
        icon_row.addWidget(icon_lbl, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        icon_row.addWidget(msg_lbl, 1)
        layout.addLayout(icon_row)

        layout.addWidget(_sep())

        btn_box = QtWidgets.QHBoxLayout()
        btn_box.addStretch()
        self.btn_cancel = QtWidgets.QPushButton(t("cancel"))
        self.btn_ok = QtWidgets.QPushButton(ok_text or t("proceed"))
        self.btn_ok.setObjectName("danger")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok.clicked.connect(self.accept)
        btn_box.addWidget(self.btn_cancel)
        btn_box.addWidget(self.btn_ok)
        layout.addLayout(btn_box)


# ─────────────────────────────────────────────────────────────────────────────
# RemovePlayerDialog
# ─────────────────────────────────────────────────────────────────────────────


class RemovePlayerDialog(ThemedDialog):
    """Asks who leaves the running game and how long the others play on."""

    def __init__(self, parent: QtWidgets.QWidget, game) -> None:
        super().__init__(parent)
        self._game = game
        self.setWindowTitle(t("remove_title"))

        width = 400
        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(24, 24, 24, 20)

        heading = f"font-size: 18px; font-weight: 700; color: {ACCENT}; background: transparent;"
        hint = f"font-size: 13px; color: {TEXT_DIM}; background: transparent;"
        title = QtWidgets.QLabel(t("remove_title"))
        title.setStyleSheet(heading)
        layout.addWidget(title)

        # Nobody is preselected: removing the wrong player by just confirming
        # must not be possible.
        self._player_group = QtWidgets.QButtonGroup(self)
        for seat, player in enumerate(game.players):
            radio = QtWidgets.QRadioButton(
                f"{player.avatar}  {player.name}  ({player.current_score})"
            )
            radio.setStyleSheet("QRadioButton { background: transparent; }")
            self._player_group.addButton(radio, seat)
            layout.addWidget(radio)
        self._player_group.idToggled.connect(self._update_button)
        layout.addWidget(_wrapped_label(t("remove_info"), hint, width))

        # Both lengths are the same in very large rounds; then there is no choice.
        self._length_group = QtWidgets.QButtonGroup(self)
        normal, before = game.total_rounds_after_removal, game.total_rounds
        if normal != before:
            layout.addWidget(_sep())
            question = QtWidgets.QLabel(t("remove_length_title"))
            question.setStyleSheet(
                f"font-size: 15px; font-weight: 600; color: {_text_color()}; background: transparent;"
            )
            layout.addWidget(question)
            texts = (
                t("remove_length_full", n=normal, players=game.num_players - 1),
                t("remove_length_keep", n=before),
            )
            for index, text in enumerate(texts):
                radio = QtWidgets.QRadioButton(text)
                radio.setStyleSheet("QRadioButton { background: transparent; }")
                radio.setChecked(index == 0)
                self._length_group.addButton(radio, index)
                layout.addWidget(radio)

        layout.addWidget(_sep())
        layout.addWidget(_wrapped_label(t("remove_undo_hint"), hint, width))

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        self.btn_cancel = QtWidgets.QPushButton(t("cancel"))
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok = QtWidgets.QPushButton()
        self.btn_ok.setObjectName("danger")
        self.btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_ok)
        layout.addLayout(btn_row)
        self._update_button()

    def _update_button(self, *_args) -> None:
        seat = self.seat
        self.btn_ok.setEnabled(seat is not None)
        self.btn_ok.setText(
            t("remove_player")
            if seat is None
            else t("remove_btn", name=self._game.players[seat].name)
        )

    @property
    def seat(self) -> Optional[int]:
        """Seat of the chosen player, or None while nobody is chosen."""
        checked = self._player_group.checkedId()
        return checked if checked >= 0 else None

    @property
    def keep_length(self) -> bool:
        return self._length_group.checkedId() == 1


# ─────────────────────────────────────────────────────────────────────────────
# SaveGameDialog
# ─────────────────────────────────────────────────────────────────────────────


class SaveGameDialog(ThemedDialog):
    def __init__(self, parent: QtWidgets.QWidget, default_name: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(t("save_game_title"))
        self.setMinimumWidth(380)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(24, 24, 24, 20)

        title = QtWidgets.QLabel(f"💾  {t('save_game_title')}")
        title.setStyleSheet(
            f"font-size: 18px; font-weight: 700; color: {ACCENT}; background: transparent;"
        )
        layout.addWidget(title)
        layout.addWidget(_sep())

        lbl = QtWidgets.QLabel(t("save_game_label"))
        lbl.setStyleSheet(f"font-size: 15px; background: transparent;")
        layout.addWidget(lbl)
        self.name_edit = QtWidgets.QLineEdit(default_name)
        self.name_edit.setPlaceholderText(t("save_game_placeholder"))
        layout.addWidget(self.name_edit)

        layout.addWidget(_sep())
        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QtWidgets.QPushButton(t("cancel"))
        btn_save = QtWidgets.QPushButton(t("save"))
        btn_save.setObjectName("primary")
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self.accept)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        layout.addLayout(btn_row)

    @property
    def game_name(self) -> str:
        return self.name_edit.text().strip()


# ─────────────────────────────────────────────────────────────────────────────
# LoadGameDialog
# ─────────────────────────────────────────────────────────────────────────────


class LoadGameDialog(ThemedDialog):
    def __init__(self, parent: QtWidgets.QWidget, saved_games: List[Dict]) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("load_game_title"))
        self.setMinimumSize(480, 400)
        self._saved_games = saved_games
        self._selected: Optional[Dict] = None

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(24, 24, 24, 20)

        title = QtWidgets.QLabel(f"📂  {t('load_game_title')}")
        title.setStyleSheet(
            f"font-size: 18px; font-weight: 700; color: {ACCENT}; background: transparent;"
        )
        layout.addWidget(title)
        layout.addWidget(_sep())

        if not saved_games:
            empty = QtWidgets.QLabel(t("load_game_empty"))
            empty.setStyleSheet(
                f"color: {TEXT_DIM}; font-size: 15px; font-style: italic; padding: 20px; background: transparent;"
            )
            empty.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(empty)
        else:
            self.list_widget = QtWidgets.QListWidget()
            for game in saved_games:
                saved_at = game.get("saved_at", "")
                try:
                    dt = datetime.fromisoformat(saved_at)
                    date_str = dt.strftime("%d.%m.%Y  %H:%M")
                except Exception:
                    date_str = saved_at[:16] if saved_at else "–"

                players_str = ", ".join(game.get("players", []))
                rounds = game.get("rounds", 0)

                item = QtWidgets.QListWidgetItem()
                item.setData(QtCore.Qt.ItemDataRole.UserRole, game)
                item.setText(
                    f"{game['name']}\n"
                    f"{date_str}  ·  {players_str}  ·  {t('round')} {rounds}"
                )
                self.list_widget.addItem(item)

            self.list_widget.itemDoubleClicked.connect(self._on_double_click)
            layout.addWidget(self.list_widget)

        layout.addWidget(_sep())
        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QtWidgets.QPushButton(t("cancel"))
        self.btn_load = QtWidgets.QPushButton(t("load"))
        self.btn_load.setObjectName("primary")
        self.btn_load.setEnabled(bool(saved_games))
        btn_cancel.clicked.connect(self.reject)
        self.btn_load.clicked.connect(self._on_load)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self.btn_load)
        layout.addLayout(btn_row)

    def _on_double_click(self, _item: QtWidgets.QListWidgetItem) -> None:
        self._on_load()

    def _on_load(self) -> None:
        if hasattr(self, "list_widget"):
            current = self.list_widget.currentItem()
            if current:
                self._selected = current.data(QtCore.Qt.ItemDataRole.UserRole)
                self.accept()

    @property
    def selected_game(self) -> Optional[Dict]:
        return self._selected


# ─────────────────────────────────────────────────────────────────────────────
# SettingsDialog
# ─────────────────────────────────────────────────────────────────────────────

_RULES_URL = "https://www.brettspiele-report.de/images/wizard/Spielanleitung_Wizard.pdf"


class SettingsDialog(ThemedDialog):
    """
    Einstellungen-Popup mit:
      • Dark-/Light-Mode Umschalter
      • Sprach-Auswahl (DE/EN/FR/HI)
      • Regeln-Button (öffnet URL im Browser)
    """

    def __init__(self, parent: QtWidgets.QWidget) -> None:
        super().__init__(parent)
        import app_settings as _as

        self._as = _as
        self.tutorial_requested = False
        self.setWindowTitle(t("settings_title"))
        self.setMinimumWidth(400)
        self.setModal(True)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(28, 24, 28, 20)

        # ── Titel ──────────────────────────────────────────────────────────
        title_lbl = QtWidgets.QLabel(f"⚙  {t('settings_title')}")
        title_lbl.setStyleSheet(
            f"font-size: 20px; font-weight: 700; color: {ACCENT}; background: transparent;"
        )
        layout.addWidget(title_lbl)
        layout.addWidget(_sep())

        # ── Theme ──────────────────────────────────────────────────────────
        theme_lbl = QtWidgets.QLabel(t("settings_theme"))
        theme_lbl.setStyleSheet(
            f"font-size: 14px; font-weight: 600; color: {TEXT_DIM}; background: transparent;"
        )
        layout.addWidget(theme_lbl)

        theme_row = QtWidgets.QHBoxLayout()
        self._radio_dark = QtWidgets.QRadioButton(t("settings_theme_dark"))
        self._radio_light = QtWidgets.QRadioButton(t("settings_theme_light"))
        if _as.get_theme() == "light":
            self._radio_light.setChecked(True)
        else:
            self._radio_dark.setChecked(True)
        theme_row.addWidget(self._radio_dark)
        theme_row.addWidget(self._radio_light)
        theme_row.addStretch()
        layout.addLayout(theme_row)

        layout.addWidget(_sep())

        # ── Sprache ────────────────────────────────────────────────────────
        lang_lbl = QtWidgets.QLabel(t("settings_language"))
        lang_lbl.setStyleSheet(
            f"font-size: 14px; font-weight: 600; color: {TEXT_DIM}; background: transparent;"
        )
        layout.addWidget(lang_lbl)

        from translations import LANGUAGE_NAMES

        self._lang_combo = QtWidgets.QComboBox()
        self._lang_code_map: list[str] = []
        current_lang = _as.get_language()
        current_idx = 0
        for idx, (code, name) in enumerate(LANGUAGE_NAMES.items()):
            self._lang_combo.addItem(name)
            self._lang_code_map.append(code)
            if code == current_lang:
                current_idx = idx
        self._lang_combo.setCurrentIndex(current_idx)
        layout.addWidget(self._lang_combo)

        layout.addWidget(_sep())

        # ── Meldungen & Animationen ───────────────────────────────────────
        msg_header = QtWidgets.QLabel(t("settings_messages_header"))
        msg_header.setStyleSheet(
            f"font-size: 14px; font-weight: 600; color: {TEXT_DIM}; background: transparent;"
        )
        layout.addWidget(msg_header)

        dur_row = QtWidgets.QHBoxLayout()
        dur_lbl = QtWidgets.QLabel(t("settings_message_duration"))
        dur_lbl.setStyleSheet("font-size: 12px; background: transparent;")
        self._dur_spin = QtWidgets.QSpinBox()
        self._dur_spin.setRange(500, 10000)
        self._dur_spin.setSingleStep(100)
        self._dur_spin.setStyleSheet("font-size: 14px; min-width: 60px;")
        self._dur_spin.setValue(_as.get_message_display_duration_ms())
        dur_row.addWidget(dur_lbl)
        dur_row.addWidget(self._dur_spin)
        dur_row.addStretch()
        layout.addLayout(dur_row)

        # Custom event messages
        ce_header = QtWidgets.QLabel(t("settings_custom_messages"))
        ce_header.setStyleSheet(
            f"font-size: 13px; font-weight: 600; color: {TEXT_DIM}; background: transparent;"
        )

        ce_row = QtWidgets.QHBoxLayout()
        ce_row.addWidget(ce_header)

        btn_add_rule = QtWidgets.QPushButton(t("btn_add"))
        btn_add_rule.clicked.connect(self._add_rule_dialog)
        ce_row.addWidget(btn_add_rule, 0, QtCore.Qt.AlignmentFlag.AlignRight)
        layout.addLayout(ce_row)

        ce_hint = QtWidgets.QLabel(t("settings_custom_message_hint"))
        ce_hint.setStyleSheet(
            f"font-size: 11px; color: {TEXT_DIM}; background: transparent;"
        )
        ce_hint.setWordWrap(True)
        layout.addWidget(ce_hint)

        self._rules_layout = QtWidgets.QVBoxLayout()
        layout.addLayout(self._rules_layout)
        self._rules_widgets = []
        self._refresh_rules()

        layout.addWidget(_sep())

        # ── Regeln ─────────────────────────────────────────────────────────
        btn_rules = QtWidgets.QPushButton(t("settings_rules_btn"))
        btn_rules.setMinimumHeight(38)
        btn_rules.clicked.connect(self._open_rules)
        layout.addWidget(btn_rules)

        # ── Tutorial ───────────────────────────────────────────────────────
        help_row = QtWidgets.QHBoxLayout()
        self.btn_tutorial = QtWidgets.QPushButton(t("tour_replay"))
        self.btn_tutorial.clicked.connect(self._on_tutorial)
        self.btn_news = QtWidgets.QPushButton(t("news_open"))
        self.btn_news.clicked.connect(self._on_news)
        for button in (self.btn_tutorial, self.btn_news):
            button.setMinimumHeight(38)
            help_row.addWidget(button, 1)
        layout.addLayout(help_row)

        layout.addWidget(_sep())

        # ── Buttons ────────────────────────────────────────────────────────
        btn_row = QtWidgets.QHBoxLayout()
        version_lbl = QtWidgets.QLabel(t("news_version", v=APP_VERSION))
        version_lbl.setStyleSheet(
            f"font-size: 12px; color: {TEXT_DIM}; background: transparent;"
        )
        btn_row.addWidget(version_lbl)
        btn_row.addStretch()
        btn_apply = QtWidgets.QPushButton(t("apply"))
        btn_apply.setObjectName("primary")
        btn_apply.setMinimumHeight(38)
        btn_apply.clicked.connect(self._apply_and_close)
        btn_row.addWidget(btn_apply)
        layout.addLayout(btn_row)

    def _refresh_rules(self) -> None:
        for w in self._rules_widgets:
            self._rules_layout.removeWidget(w)
            w.deleteLater()
        self._rules_widgets.clear()

        rules = self._as.get_custom_rules()
        for idx, rule in enumerate(rules):
            row = QtWidgets.QWidget()
            row.setStyleSheet("background: transparent;")
            layout = QtWidgets.QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)

            label = QtWidgets.QLabel(
                f"• {rule.get('message')} ({rule.get('type')}: {rule.get('value')})"
            )
            label.setStyleSheet("font-size: 12px; background: transparent;")
            layout.addWidget(label)

            btn_del = QtWidgets.QPushButton("✕")
            btn_del.setFixedSize(24, 24)
            btn_del.setStyleSheet(
                "padding: 0px; background: transparent; border: none; color: #ff4444; font-weight: bold;"
            )
            # Capture idx by value
            btn_del.clicked.connect(lambda _, i=idx: self._remove_rule(i))
            layout.addWidget(btn_del)

            self._rules_layout.addWidget(row)
            self._rules_widgets.append(row)

    def _remove_rule(self, idx: int) -> None:
        self._as.remove_custom_rule(idx)
        self._refresh_rules()

    def _add_rule_dialog(self) -> None:
        dialog = _AddRuleDialog(self)
        if dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self._refresh_rules()

    # ── private ───────────────────────────────────────────────────────────────

    def _open_rules(self) -> None:
        """Öffnet die Regelseite im Standard-Browser."""
        try:
            webbrowser.open(_RULES_URL)
        except Exception:
            QtWidgets.QMessageBox.warning(
                self,
                t("warning_title"),
                "Der Browser konnte nicht geöffnet werden.\n\n" + _RULES_URL,
            )

    def _on_news(self) -> None:
        """The complete history, for looking something up later."""
        from whats_new import CHANGELOG, WhatsNewDialog

        WhatsNewDialog(self, CHANGELOG).exec()

    def _on_tutorial(self) -> None:
        """Keep the changes made here, then let the caller start the tour."""
        self.tutorial_requested = True
        self._apply_and_close()

    def _apply_and_close(self) -> None:
        """Speichert Einstellungen, wendet Theme an und schließt den Dialog."""
        from PyQt6.QtWidgets import QApplication
        from style import STYLESHEET, STYLESHEET_LIGHT

        # Sprache setzen
        lang_idx = self._lang_combo.currentIndex()
        if 0 <= lang_idx < len(self._lang_code_map):
            self._as.set_language(self._lang_code_map[lang_idx])

        # Theme setzen und sofort anwenden
        if self._radio_light.isChecked():
            self._as.set_theme("light")
            app = QApplication.instance()
            if app:
                app.setStyleSheet(STYLESHEET_LIGHT)
        else:
            self._as.set_theme("dark")
            app = QApplication.instance()
            if app:
                app.setStyleSheet(STYLESHEET)

        # Anzeigedauer
        self._as.set_message_display_duration_ms(self._dur_spin.value())

        self.accept()


# ─────────────────────────────────────────────────────────────────────────────
# Add Rule Dialog
# ─────────────────────────────────────────────────────────────────────────────


class _AddRuleDialog(ThemedDialog):
    def __init__(self, parent: QtWidgets.QWidget) -> None:
        super().__init__(parent)
        import app_settings as _as

        self._as = _as
        self.setWindowTitle(t("settings_custom_messages"))
        self.setMinimumWidth(300)

        layout = QtWidgets.QVBoxLayout(self)

        self.type_combo = QtWidgets.QComboBox()
        self.type_combo.addItems(["points", "win_streak", "loss_streak"])
        layout.addWidget(QtWidgets.QLabel("Rule Type:"))
        layout.addWidget(self.type_combo)

        self.val_spin = QtWidgets.QSpinBox()
        self.val_spin.setRange(-1000, 1000)
        layout.addWidget(QtWidgets.QLabel("Amount / Target Value:"))
        layout.addWidget(self.val_spin)

        self.msg_edit = QtWidgets.QLineEdit()
        self.msg_edit.setPlaceholderText("e.g. {name} got totally crushed")
        layout.addWidget(QtWidgets.QLabel("Message Template:"))
        layout.addWidget(self.msg_edit)

        btn_layout = QtWidgets.QHBoxLayout()
        btn_add = QtWidgets.QPushButton(t("apply"))
        btn_add.clicked.connect(self._add_rule)
        btn_layout.addStretch()
        btn_layout.addWidget(btn_add)
        layout.addLayout(btn_layout)

    def _add_rule(self):
        msg = self.msg_edit.text().strip()
        if not msg:
            return
        self._as.add_custom_rule(
            {
                "type": self.type_combo.currentText(),
                "value": self.val_spin.value(),
                "message": msg,
            }
        )
        self.accept()


# ─────────────────────────────────────────────────────────────────────────────
# PodiumDialog
# ─────────────────────────────────────────────────────────────────────────────


class PodiumDialog(ThemedDialog):
    """
    Displays the winner's podium at the end of the game.
    Shows the top players (rank ≤ 3, may include ties) with their scores
    and places, and the remaining players below.
    Emits accepted() when the user clicks 'Start New Game'.
    """

    # Emitted when the user clicks the "Save to device" button. The main
    # window listens and persists the finished game to disk.
    save_requested = QtCore.pyqtSignal()

    def __init__(
        self, parent: QtWidgets.QWidget, players_sorted: list, note: str = ""
    ) -> None:
        """
        Parameters
        ----------
        players_sorted : list of (name, score) tuples, sorted descending by score.
        note : optional extra line, e.g. that the game was ended early.
        """
        super().__init__(parent)
        self.setWindowTitle(t("podium_title"))
        self.setMinimumWidth(460)
        self.setModal(True)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(18)
        layout.setContentsMargins(32, 28, 32, 24)

        # Title
        title = QtWidgets.QLabel(t("podium_title"))
        title.setStyleSheet(
            f"font-size: 24px; font-weight: 800; color: {ACCENT}; letter-spacing: 2px; background: transparent;"
        )
        title.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        subtitle = QtWidgets.QLabel(t("game_over_title"))
        subtitle.setStyleSheet(
            f"font-size: 15px; color: {TEXT_DIM}; letter-spacing: 1px; background: transparent;"
        )
        subtitle.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(subtitle)

        if note:
            note_lbl = QtWidgets.QLabel(note)
            note_lbl.setObjectName("podium_note")
            note_lbl.setStyleSheet(
                f"font-size: 13px; color: {TEXT_DIM}; background: transparent;"
            )
            note_lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(note_lbl)

        layout.addWidget(_sep())

        # Compute competition ranks (1224) so players with identical scores
        # share the same place — and the same emoji/colour. Two co-winners
        # both get rank 1 (gold), the next player gets rank 3.
        ranks: list[int] = []
        last_score: Optional[int] = None
        current_rank = 1
        for i, (_, score) in enumerate(players_sorted):
            if last_score is None or score != last_score:
                current_rank = i + 1
                last_score = score
            ranks.append(current_rank)

        rank_to_label = {1: "podium_1st", 2: "podium_2nd", 3: "podium_3rd"}
        rank_to_color = {1: LEADER, 2: "#aaaacc", 3: "#c9a84c"}  # gold, silver, bronze
        rank_to_size = {1: "22px", 2: "19px", 3: "17px"}

        # Split into "top" (rank ≤ 3, may include ties) and "rest" so ties
        # can extend the podium beyond three rows (e.g. two co-winners both
        # appear on top with gold).
        top_indices = [i for i, r in enumerate(ranks) if r <= 3]
        rest_indices = [i for i, r in enumerate(ranks) if r > 3]

        # Map player name -> the ELO badge label. The leaderboard worker fills
        # these via ``set_elo_deltas`` once the response arrives; the dialog
        # may open before that happens, so the labels start blank/hidden.
        self._elo_labels: dict[str, QtWidgets.QLabel] = {}

        for idx_in_loop, i in enumerate(top_indices):
            name, score = players_sorted[i]
            r = ranks[i]
            color = rank_to_color.get(r, ACCENT)
            size = rank_to_size.get(r, "17px")

            row = QtWidgets.QHBoxLayout()

            place_lbl = QtWidgets.QLabel(t(rank_to_label[r]))
            place_lbl.setStyleSheet(
                f"font-size: {size}; font-weight: 700; color: {color}; min-width: 120px; background: transparent;"
            )

            name_lbl = QtWidgets.QLabel(name)
            name_lbl.setStyleSheet(
                f"font-size: {size}; font-weight: 600; color: {_text_color()}; background: transparent;"
            )

            score_lbl = QtWidgets.QLabel(t("podium_points", pts=score))
            score_lbl.setStyleSheet(
                f"font-size: {size}; font-weight: 600; color: {color}; background: transparent;"
            )
            score_lbl.setAlignment(
                QtCore.Qt.AlignmentFlag.AlignRight
                | QtCore.Qt.AlignmentFlag.AlignVCenter
            )

            elo_lbl = self._make_elo_label()
            self._elo_labels[name] = elo_lbl

            row.addWidget(place_lbl)
            row.addWidget(name_lbl, 1)
            row.addWidget(score_lbl)
            row.addWidget(elo_lbl)
            layout.addLayout(row)

            if idx_in_loop < len(top_indices) - 1:
                layout.addWidget(_sep())

        # Show remaining players (rank > 3) — one row each so the ELO badge
        # can sit next to its player.
        if rest_indices:
            layout.addWidget(_sep())
            for i in rest_indices:
                name, score = players_sorted[i]
                r = ranks[i]
                row = QtWidgets.QHBoxLayout()
                row.setContentsMargins(0, 2, 0, 2)

                place_lbl = QtWidgets.QLabel(f"{r}.")
                place_lbl.setStyleSheet(
                    f"color: {TEXT_DIM}; font-size: 14px; min-width: 24px; background: transparent;"
                )
                name_lbl = QtWidgets.QLabel(name)
                name_lbl.setStyleSheet(
                    f"color: {TEXT_DIM}; font-size: 14px; background: transparent;"
                )
                score_lbl = QtWidgets.QLabel(t("podium_points", pts=score))
                score_lbl.setStyleSheet(
                    f"color: {TEXT_DIM}; font-size: 14px; background: transparent;"
                )
                score_lbl.setAlignment(
                    QtCore.Qt.AlignmentFlag.AlignRight
                    | QtCore.Qt.AlignmentFlag.AlignVCenter
                )

                elo_lbl = self._make_elo_label()
                self._elo_labels[name] = elo_lbl

                row.addWidget(place_lbl)
                row.addWidget(name_lbl, 1)
                row.addWidget(score_lbl)
                row.addWidget(elo_lbl)
                layout.addLayout(row)

        layout.addWidget(_sep())

        # ── Save-to-device button (always shown) ─────────────────────────────
        self._btn_save = QtWidgets.QPushButton(t("offline_save_device"))
        self._btn_save.setMinimumHeight(36)
        self._btn_save.clicked.connect(self._on_save_clicked)
        layout.addWidget(self._btn_save)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_close = QtWidgets.QPushButton(t("podium_close"))
        btn_close.setObjectName("primary")
        btn_close.setMinimumHeight(40)
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

    def _on_save_clicked(self) -> None:
        """Forward the save request to the parent and update button state."""
        self.save_requested.emit()
        self._btn_save.setEnabled(False)
        self._btn_save.setText(t("offline_saved_ok"))

    # ── ELO badges ──────────────────────────────────────────────────────────

    def _make_elo_label(self) -> QtWidgets.QLabel:
        """Empty, hidden placeholder for an ELO badge."""
        lbl = QtWidgets.QLabel("")
        lbl.setVisible(False)
        lbl.setMinimumWidth(70)
        lbl.setAlignment(
            QtCore.Qt.AlignmentFlag.AlignRight
            | QtCore.Qt.AlignmentFlag.AlignVCenter
        )
        return lbl

    def set_elo_deltas(self, deltas: list) -> None:
        """Populate each player's ELO badge from the leaderboard response.

        ``deltas`` is a list of ``{"name", "delta", "rating", "rank"}`` dicts
        as returned by ``POST /api/games``. The server's ``name`` is the
        canonical row from the ``players`` table (matched COLLATE NOCASE), so
        it may differ in case from what the user typed locally — we match
        case-insensitively to avoid silently dropping the badge in that case.
        """
        # Build a case-insensitive view of the local labels once per call.
        labels_by_key = {
            name.strip().casefold(): lbl
            for name, lbl in self._elo_labels.items()
        }
        for entry in deltas or []:
            name = entry.get("name") if isinstance(entry, dict) else None
            delta = entry.get("delta") if isinstance(entry, dict) else None
            if not isinstance(name, str) or not isinstance(delta, (int, float)):
                continue
            lbl = labels_by_key.get(name.strip().casefold())
            if lbl is None:
                continue
            rounded = round(float(delta))
            up = rounded >= 0
            sign = "+" if up else "−"
            color = SUCCESS if up else DANGER
            lbl.setText(f"ELO {sign}{abs(rounded)}")
            lbl.setStyleSheet(
                f"color: {color}; font-size: 13px; font-weight: 700; "
                f"background: transparent; padding: 2px 6px;"
            )
            lbl.setVisible(True)


# ─────────────────────────────────────────────────────────────────────────────
# MigrationDialog
# ─────────────────────────────────────────────────────────────────────────────


class MigrationDialog(ThemedDialog):
    """Asks the user whether to upload old games to the leaderboard."""

    def __init__(self, parent: QtWidgets.QWidget, count: int) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("migration_title"))
        self.setMinimumWidth(420)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(28, 24, 28, 20)

        # Title
        title = QtWidgets.QLabel(f"📊  {t('migration_title')}")
        title.setStyleSheet(
            f"font-size: 18px; font-weight: 700; color: {ACCENT}; background: transparent;"
        )
        layout.addWidget(title)
        layout.addWidget(_sep())

        # Message
        msg = QtWidgets.QLabel(t("migration_message", n=count))
        msg.setWordWrap(True)
        text_color = TEXT_MAIN_L if get_theme() == "light" else TEXT_MAIN
        msg.setStyleSheet(
            f"font-size: 14px; color: {text_color}; line-height: 1.5; background: transparent;"
        )
        layout.addWidget(msg)

        layout.addWidget(_sep())

        # Buttons
        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_skip = QtWidgets.QPushButton(t("migration_no"))
        btn_upload = QtWidgets.QPushButton(t("migration_yes"))
        btn_upload.setObjectName("primary")
        btn_skip.clicked.connect(self.reject)
        btn_upload.clicked.connect(self.accept)
        btn_row.addWidget(btn_skip)
        btn_row.addWidget(btn_upload)
        layout.addLayout(btn_row)


class MigrationProgressDialog(ThemedDialog):
    """Progress dialog for uploading old games to the leaderboard."""

    canceled = QtCore.pyqtSignal()

    def __init__(self, parent: QtWidgets.QWidget, total: int) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("migration_title"))
        self.setMinimumWidth(400)
        self.setModal(True)
        self._total = total
        self._was_canceled = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(28, 24, 28, 20)

        self._label = QtWidgets.QLabel(t("migration_progress", done=0, total=total))
        self._label.setStyleSheet(
            f"font-size: 14px; color: {_text_color()}; background: transparent;"
        )
        layout.addWidget(self._label)

        self._progress = QtWidgets.QProgressBar()
        self._progress.setRange(0, total)
        self._progress.setValue(0)
        self._progress.setMinimumHeight(22)
        layout.addWidget(self._progress)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        self._btn_cancel = QtWidgets.QPushButton(t("cancel"))
        self._btn_cancel.clicked.connect(self._on_cancel)
        btn_row.addWidget(self._btn_cancel)
        layout.addLayout(btn_row)

    def update_progress(self, done: int) -> None:
        self._label.setText(t("migration_progress", done=done, total=self._total))
        self._progress.setValue(done)

    def _on_cancel(self) -> None:
        self._was_canceled = True
        self.canceled.emit()

    def wasCanceled(self) -> bool:
        return self._was_canceled


# ─────────────────────────────────────────────────────────────────────────────
# CelebrationOverlay
# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────
# GroupSelectDialog  – join an existing group with code validation
# ─────────────────────────────────────────────────────────────────────────────


class GroupSelectDialog(ThemedDialog):
    """
    Shows a searchable list of public groups.
    The user must pick a group from the list AND enter its 4-digit code.
    The entered code must match the picked group — otherwise someone could
    brute-force codes and discover any group on the server. Emits accepted()
    with self.selected_group set to the validated group dict.
    """

    def __init__(self, parent: QtWidgets.QWidget, client) -> None:
        super().__init__(parent)
        self._client = client
        self.selected_group: Optional[Dict] = None
        # The group the user picked from the list. The entered code must
        # match this picked group, not just *some* group.
        self._picked_group: Optional[Dict] = None
        # The group the server returned for the entered code. Only counts
        # when its id matches _picked_group's; otherwise the code is invalid.
        self._validated_group: Optional[Dict] = None
        self._check_worker = None
        self._list_worker = None

        self.setWindowTitle(t("group_select_label"))
        self.setMinimumSize(500, 460)
        self.setModal(True)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(24, 20, 24, 18)

        title = QtWidgets.QLabel(f"👥  {t('group_select_label')}")
        title.setStyleSheet(
            f"font-size: 18px; font-weight: 700; color: {ACCENT}; background: transparent;"
        )
        layout.addWidget(title)
        layout.addWidget(_sep())

        # ── Search row ───────────────────────────────────────────────────────
        search_row = QtWidgets.QHBoxLayout()
        self._search_edit = QtWidgets.QLineEdit()
        self._search_edit.setPlaceholderText(t("group_search_placeholder"))
        self._search_edit.setMinimumHeight(34)
        self._search_edit.textChanged.connect(self._on_search_changed)
        search_row.addWidget(self._search_edit)
        layout.addLayout(search_row)

        # ── Group list ───────────────────────────────────────────────────────
        self._group_list = QtWidgets.QListWidget()
        self._group_list.setMinimumHeight(140)
        self._group_list.currentItemChanged.connect(self._on_group_selected)
        layout.addWidget(self._group_list)

        self._no_groups_lbl = QtWidgets.QLabel(t("no_groups"))
        self._no_groups_lbl.setStyleSheet(
            f"color: {TEXT_DIM}; font-style: italic; font-size: 13px; background: transparent;"
        )
        self._no_groups_lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._no_groups_lbl.hide()
        layout.addWidget(self._no_groups_lbl)

        layout.addWidget(_sep())

        # ── Code validation ──────────────────────────────────────────────────
        self._code_lbl = QtWidgets.QLabel(t("group_code_label"))
        self._code_lbl.setStyleSheet(
            f"font-size: 13px; font-weight: 600; color: {TEXT_DIM}; background: transparent;"
        )
        layout.addWidget(self._code_lbl)

        # Hint shown when no group has been picked yet — explains why the
        # code field is disabled.
        self._pick_first_lbl = QtWidgets.QLabel(t("group_pick_first"))
        self._pick_first_lbl.setStyleSheet(
            f"font-size: 12px; color: {TEXT_DIM}; font-style: italic; background: transparent;"
        )
        layout.addWidget(self._pick_first_lbl)

        code_row = QtWidgets.QHBoxLayout()
        self._code_edit = QtWidgets.QLineEdit()
        self._code_edit.setPlaceholderText(t("group_code_placeholder"))
        self._code_edit.setMaxLength(4)
        self._code_edit.setMinimumHeight(34)
        self._code_edit.setMaximumWidth(120)
        self._code_edit.setEnabled(False)
        self._code_edit.textChanged.connect(self._on_code_changed)
        self._btn_validate = QtWidgets.QPushButton(t("group_code_validate"))
        self._btn_validate.setMinimumHeight(34)
        self._btn_validate.setEnabled(False)
        self._btn_validate.clicked.connect(self._validate_code)
        code_row.addWidget(self._code_edit)
        code_row.addWidget(self._btn_validate)
        code_row.addStretch()
        layout.addLayout(code_row)

        self._code_status = QtWidgets.QLabel()
        self._code_status.setStyleSheet(f"font-size: 12px; background: transparent;")
        layout.addWidget(self._code_status)

        # Remember-code checkbox
        self._chk_remember = QtWidgets.QCheckBox(t("group_remember_code"))
        self._chk_remember.setStyleSheet(
            f"color: {TEXT_DIM}; font-size: 12px; background: transparent;"
        )
        self._chk_remember.setChecked(True)
        layout.addWidget(self._chk_remember)

        layout.addWidget(_sep())

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QtWidgets.QPushButton(t("cancel"))
        self._btn_join = QtWidgets.QPushButton(t("load"))
        self._btn_join.setObjectName("primary")
        self._btn_join.setEnabled(False)
        btn_cancel.clicked.connect(self.reject)
        self._btn_join.clicked.connect(self._on_join)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self._btn_join)
        layout.addLayout(btn_row)

        self._debounce = QtCore.QTimer()
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(350)
        self._debounce.timeout.connect(self._do_search)

        self._do_search()

    def _on_search_changed(self, _: str) -> None:
        self._debounce.start()

    def _do_search(self) -> None:
        if not self._client:
            return
        from leaderboard_client import GroupsListWorker

        self._list_worker = GroupsListWorker(
            self._client, self._search_edit.text().strip()
        )
        self._list_worker.result.connect(self._on_groups_received)
        self._list_worker.start()

    def _on_groups_received(self, groups: object) -> None:
        self._group_list.clear()
        if not groups:
            self._no_groups_lbl.show()
            self._group_list.hide()
            return
        self._no_groups_lbl.hide()
        self._group_list.show()
        for g in groups:
            n = g.get("player_count", 0)
            item = QtWidgets.QListWidgetItem(
                f"👥  {g['name']}  ({t('group_players_count', n=n)})"
            )
            item.setData(QtCore.Qt.ItemDataRole.UserRole, g)
            self._group_list.addItem(item)

    def _same_group(self, a: Optional[Dict], b: Optional[Dict]) -> bool:
        if not a or not b:
            return False
        ai = a.get("id")
        bi = b.get("id")
        if ai is not None and bi is not None:
            return ai == bi
        return a.get("name") == b.get("name")

    def _on_group_selected(self, current, _) -> None:
        # Picking a (different) group invalidates any previous code state.
        if current is None:
            self._picked_group = None
            self._validated_group = None
            self._code_edit.setEnabled(False)
            self._btn_validate.setEnabled(False)
            self._pick_first_lbl.setVisible(True)
            self._btn_join.setEnabled(False)
            self._code_status.clear()
            return
        group = current.data(QtCore.Qt.ItemDataRole.UserRole)
        if not group:
            return
        self._picked_group = group
        self._validated_group = None
        self._btn_join.setEnabled(False)
        self._code_status.clear()
        # Now that a group is picked, unlock the code field.
        self._code_edit.setEnabled(True)
        self._btn_validate.setEnabled(True)
        self._pick_first_lbl.setVisible(False)

        # Auto-fill the code from the local cache if the user previously
        # opted in to remembering this group. Otherwise the user must type
        # it, since the code gates access.
        from group_cache import lookup_code_by_name

        cached = lookup_code_by_name(group.get("name", ""))
        if cached:
            self._code_edit.setText(cached)
            self._validate_code()
        else:
            self._code_edit.clear()

    def _on_code_changed(self, text: str) -> None:
        # Reset validation if user edits code
        self._validated_group = None
        self._btn_join.setEnabled(False)
        self._code_status.clear()

    def _validate_code(self) -> None:
        if self._picked_group is None:
            # Should never happen — the field is disabled, but be defensive.
            return
        code = self._code_edit.text().strip()
        if len(code) != 4 or not code.isdigit():
            self._code_status.setText(t("group_code_invalid"))
            self._code_status.setStyleSheet(
                f"font-size: 12px; color: {DANGER}; background: transparent;"
            )
            return
        if not self._client:
            return
        from leaderboard_client import GroupCodeCheckWorker

        self._check_worker = GroupCodeCheckWorker(self._client, code)
        self._check_worker.result.connect(self._on_code_checked)
        self._check_worker.start()

    def _on_code_checked(self, group: object) -> None:
        # Only accept the code when it actually unlocks the picked group —
        # otherwise it's the same brute-force leak we're trying to close.
        if group is None or not self._same_group(group, self._picked_group):
            # If a code unlocked *some* group, but not the one the user
            # selected, surface that more specifically so they realise it's
            # a mismatch — not a server-side "unknown code".
            if group is not None and not self._same_group(
                group, self._picked_group
            ):
                self._code_status.setText(t("group_code_mismatch"))
            else:
                self._code_status.setText(t("group_code_invalid"))
            self._code_status.setStyleSheet(
                f"font-size: 12px; color: {DANGER}; background: transparent;"
            )
            self._validated_group = None
            self._btn_join.setEnabled(False)
        else:
            self._validated_group = group
            self._code_status.setText(t("group_code_correct", name=group["name"]))
            self._code_status.setStyleSheet(
                f"font-size: 12px; color: {SUCCESS}; background: transparent;"
            )
            self._btn_join.setEnabled(True)

    def _on_join(self) -> None:
        if self._validated_group:
            self.selected_group = self._validated_group
            if self._chk_remember.isChecked():
                from group_cache import remember_group

                remember_group(self._validated_group)
            self.accept()


# ─────────────────────────────────────────────────────────────────────────────
# GroupCreateDialog  – create a new group
# ─────────────────────────────────────────────────────────────────────────────


class GroupCreateDialog(ThemedDialog):
    """
    Dialog to create a new group with a name, a 4-digit code, and visibility.
    Emits accepted() with self.created_group set to the new group dict.
    """

    def __init__(self, parent: QtWidgets.QWidget, client) -> None:
        super().__init__(parent)
        self._client = client
        self.created_group: Optional[Dict] = None
        self._create_worker = None

        self.setWindowTitle(t("group_create_label"))
        self.setMinimumWidth(420)
        self.setModal(True)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(24, 20, 24, 18)

        title = QtWidgets.QLabel(f"✚  {t('group_create_label')}")
        title.setStyleSheet(
            f"font-size: 18px; font-weight: 700; color: {ACCENT}; background: transparent;"
        )
        layout.addWidget(title)
        layout.addWidget(_sep())

        # Name
        name_lbl = QtWidgets.QLabel(t("group_name_placeholder"))
        name_lbl.setStyleSheet(
            f"font-size: 13px; color: {TEXT_DIM}; background: transparent;"
        )
        layout.addWidget(name_lbl)
        self._name_edit = QtWidgets.QLineEdit()
        self._name_edit.setPlaceholderText(t("group_name_placeholder"))
        self._name_edit.setMinimumHeight(34)
        layout.addWidget(self._name_edit)

        # Code
        code_lbl = QtWidgets.QLabel(t("group_code_label"))
        code_lbl.setStyleSheet(
            f"font-size: 13px; color: {TEXT_DIM}; background: transparent;"
        )
        layout.addWidget(code_lbl)
        self._code_edit = QtWidgets.QLineEdit()
        self._code_edit.setPlaceholderText(t("group_code_placeholder"))
        self._code_edit.setMaxLength(4)
        self._code_edit.setMinimumHeight(34)
        self._code_edit.setMaximumWidth(120)
        layout.addWidget(self._code_edit)

        # Visibility
        vis_lbl = QtWidgets.QLabel()
        vis_lbl.setStyleSheet(
            f"font-size: 13px; color: {TEXT_DIM}; background: transparent;"
        )
        layout.addWidget(vis_lbl)

        self._radio_public = QtWidgets.QRadioButton(t("group_visibility_public"))
        self._radio_hidden = QtWidgets.QRadioButton(t("group_visibility_hidden"))
        self._radio_public.setChecked(True)
        layout.addWidget(self._radio_public)
        layout.addWidget(self._radio_hidden)

        self._status_lbl = QtWidgets.QLabel()
        self._status_lbl.setStyleSheet(f"font-size: 12px; background: transparent;")
        self._status_lbl.setWordWrap(True)
        layout.addWidget(self._status_lbl)

        # Remember-code checkbox
        self._chk_remember = QtWidgets.QCheckBox(t("group_remember_code"))
        self._chk_remember.setStyleSheet(
            f"color: {TEXT_DIM}; font-size: 12px; background: transparent;"
        )
        self._chk_remember.setChecked(True)
        layout.addWidget(self._chk_remember)

        layout.addWidget(_sep())

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QtWidgets.QPushButton(t("cancel"))
        self._btn_create = QtWidgets.QPushButton(t("group_create_btn"))
        self._btn_create.setObjectName("primary")
        self._btn_create.setMinimumHeight(36)
        btn_cancel.clicked.connect(self.reject)
        self._btn_create.clicked.connect(self._on_create)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self._btn_create)
        layout.addLayout(btn_row)

    def _on_create(self) -> None:
        name = self._name_edit.text().strip()
        code = self._code_edit.text().strip()
        if not name:
            self._status_lbl.setText(t("group_name_placeholder") + " – required")
            self._status_lbl.setStyleSheet(
                f"font-size: 12px; color: {DANGER}; background: transparent;"
            )
            return
        if len(code) != 4 or not code.isdigit():
            self._status_lbl.setText(t("group_code_invalid"))
            self._status_lbl.setStyleSheet(
                f"font-size: 12px; color: {DANGER}; background: transparent;"
            )
            return
        visibility = "hidden" if self._radio_hidden.isChecked() else "public"
        if not self._client:
            return
        from leaderboard_client import GroupCreateWorker

        self._btn_create.setEnabled(False)
        self._create_worker = GroupCreateWorker(self._client, name, code, visibility)
        self._create_worker.result.connect(self._on_created)
        self._create_worker.start()

    def _on_created(self, group: object) -> None:
        self._btn_create.setEnabled(True)
        if group is None:
            code = self._code_edit.text().strip()
            self._status_lbl.setText(t("group_code_taken", code=code))
            self._status_lbl.setStyleSheet(
                f"font-size: 12px; color: {DANGER}; background: transparent;"
            )
        else:
            self.created_group = group
            if self._chk_remember.isChecked():
                from group_cache import remember_group

                remember_group(group)
            self._status_lbl.setText(
                t("group_created_ok", name=group["name"], code=group["code"])
            )
            self._status_lbl.setStyleSheet(
                f"font-size: 12px; color: {SUCCESS}; background: transparent;"
            )
            QtCore.QTimer.singleShot(800, self.accept)


# ─────────────────────────────────────────────────────────────────────────────
# MigrationGroupDialog  – assign groups to imported legacy games
# ─────────────────────────────────────────────────────────────────────────────


class MigrationGroupDialog(ThemedDialog):
    """
    Shown before legacy migration: lets the user select/create a group and
    then assign each imported game to a group (can all go to the same group).

    self.group_assignments: dict[filepath_str, dict] = { fp: group_dict, ... }
    """

    def __init__(
        self,
        parent: QtWidgets.QWidget,
        saved_games: List[Dict],
        client,
    ) -> None:
        super().__init__(parent)
        self._client = client
        self._saved_games = saved_games
        self.group_assignments: Dict[str, Dict] = {}

        self.setWindowTitle(t("migration_group_header"))
        self.setMinimumSize(1000, 520)
        self.setModal(True)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(22, 18, 22, 16)

        title = QtWidgets.QLabel(f"📊  {t('migration_group_header')}")
        title.setStyleSheet(
            f"font-size: 17px; font-weight: 700; color: {ACCENT}; background: transparent;"
        )
        layout.addWidget(title)

        info = QtWidgets.QLabel(t("migration_assign_group"))
        info.setStyleSheet(
            f"font-size: 13px; color: {TEXT_DIM}; background: transparent;"
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        layout.addWidget(_sep())

        # ── Quick-assign section ─────────────────────────────────────────────
        quick_row = QtWidgets.QHBoxLayout()
        quick_lbl = QtWidgets.QLabel(t("migration_assign_group") + " (all):")
        quick_lbl.setStyleSheet(
            f"font-size: 12px; color: {TEXT_DIM}; background: transparent;"
        )
        quick_row.addWidget(quick_lbl)
        quick_row.addStretch()
        btn_join_all = QtWidgets.QPushButton(t("group_select_label"))
        btn_join_all.setMinimumHeight(30)
        btn_join_all.clicked.connect(lambda: self._pick_group_for_all(create=False))
        btn_create_all = QtWidgets.QPushButton(t("group_create_btn"))
        btn_create_all.setMinimumHeight(30)
        btn_create_all.clicked.connect(lambda: self._pick_group_for_all(create=True))
        quick_row.addWidget(btn_join_all)
        quick_row.addWidget(btn_create_all)
        layout.addLayout(quick_row)

        layout.addWidget(_sep())

        # ── Per-game list ────────────────────────────────────────────────────
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        container = QtWidgets.QWidget()
        self._games_layout = QtWidgets.QVBoxLayout(container)
        self._games_layout.setSpacing(8)
        self._games_layout.setContentsMargins(4, 4, 4, 4)
        scroll.setWidget(container)
        layout.addWidget(scroll, 1)

        self._game_rows: List[Dict] = []  # {game, label_widget, group_dict}
        for game in saved_games:
            row_frame = QtWidgets.QFrame()
            row_frame.setObjectName("panel")
            row_layout = QtWidgets.QHBoxLayout(row_frame)
            row_layout.setContentsMargins(10, 6, 10, 6)

            name_lbl = QtWidgets.QLabel(game.get("name", "?"))
            name_lbl.setStyleSheet(
                f"font-size: 13px; font-weight: 600; background: transparent;"
            )
            group_lbl = QtWidgets.QLabel(t("migration_no_group"))
            group_lbl.setStyleSheet(
                f"font-size: 12px; color: {TEXT_DIM}; background: transparent;"
            )

            btn_pick = QtWidgets.QPushButton(t("group_select_label"))
            btn_pick.setMinimumHeight(35)
            btn_create = QtWidgets.QPushButton(t("group_create_btn"))
            btn_create.setMinimumHeight(35)

            row_layout.addWidget(name_lbl, 1)
            row_layout.addWidget(group_lbl)
            row_layout.addWidget(btn_pick)
            row_layout.addWidget(btn_create)

            self._games_layout.addWidget(row_frame)

            entry = {"game": game, "label": group_lbl, "group": None}
            self._game_rows.append(entry)

            btn_pick.clicked.connect(
                lambda _, e=entry: self._pick_group_for_game(e, create=False)
            )
            btn_create.clicked.connect(
                lambda _, e=entry: self._pick_group_for_game(e, create=True)
            )

        self._games_layout.addStretch()

        layout.addWidget(_sep())

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QtWidgets.QPushButton(t("cancel"))
        self._btn_ok = QtWidgets.QPushButton(t("migration_yes"))
        self._btn_ok.setObjectName("primary")
        btn_cancel.clicked.connect(self.reject)
        self._btn_ok.clicked.connect(self._on_ok)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self._btn_ok)
        layout.addLayout(btn_row)

    def _pick_group_for_all(self, create: bool) -> None:
        if create:
            dlg = GroupCreateDialog(self, self._client)
            if dlg.exec() and dlg.created_group:
                g = dlg.created_group
                for entry in self._game_rows:
                    self._assign_group(entry, g)
        else:
            dlg = GroupSelectDialog(self, self._client)
            if dlg.exec() and dlg.selected_group:
                g = dlg.selected_group
                for entry in self._game_rows:
                    self._assign_group(entry, g)

    def _pick_group_for_game(self, entry: Dict, create: bool) -> None:
        if create:
            dlg = GroupCreateDialog(self, self._client)
            if dlg.exec() and dlg.created_group:
                self._assign_group(entry, dlg.created_group)
        else:
            dlg = GroupSelectDialog(self, self._client)
            if dlg.exec() and dlg.selected_group:
                self._assign_group(entry, dlg.selected_group)

    def _assign_group(self, entry: Dict, group: Dict) -> None:
        entry["group"] = group
        entry["label"].setText(
            t("group_selected", name=group["name"], code=group["code"])
        )
        entry["label"].setStyleSheet(
            f"font-size: 12px; color: {SUCCESS}; background: transparent;"
        )

    def _on_ok(self) -> None:
        # Require all games to have a group assignment
        unassigned = [e for e in self._game_rows if e["group"] is None]
        if unassigned:
            QtWidgets.QMessageBox.warning(
                self,
                t("warning_title"),
                t("migration_no_group") + f" ({len(unassigned)} games)",
            )
            return
        for entry in self._game_rows:
            fp = str(entry["game"].get("filepath", ""))
            self.group_assignments[fp] = entry["group"]
        self.accept()


# ─────────────────────────────────────────────────────────────────────────────
# PendingSyncAssignDialog  – assign groups to offline-queued games on launch
# ─────────────────────────────────────────────────────────────────────────────


class PendingSyncAssignDialog(ThemedDialog):
    """
    Shown at launch if there are offline-queued games with no group attached.
    Unlike MigrationGroupDialog this permits "skip" – games left unassigned are
    uploaded to the global leaderboard only.

    self.group_assignments: dict[filepath_str, dict|None]
    """

    def __init__(
        self,
        parent: QtWidgets.QWidget,
        saved_games: List[Dict],
        client,
    ) -> None:
        super().__init__(parent)
        self._client = client
        self._saved_games = saved_games
        self.group_assignments: Dict[str, Optional[Dict]] = {}

        self.setWindowTitle(t("pending_sync_assign_title"))
        self.setMinimumSize(720, 480)
        self.setModal(True)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(22, 18, 22, 16)

        title = QtWidgets.QLabel(f"📡  {t('pending_sync_assign_title')}")
        title.setStyleSheet(
            f"font-size: 17px; font-weight: 700; color: {ACCENT}; background: transparent;"
        )
        layout.addWidget(title)

        info = QtWidgets.QLabel(t("pending_sync_assign_hint"))
        info.setStyleSheet(
            f"font-size: 13px; color: {TEXT_DIM}; background: transparent;"
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        layout.addWidget(_sep())

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        container = QtWidgets.QWidget()
        rows = QtWidgets.QVBoxLayout(container)
        rows.setSpacing(8)
        rows.setContentsMargins(4, 4, 4, 4)
        scroll.setWidget(container)
        layout.addWidget(scroll, 1)

        self._game_rows: List[Dict] = []
        for game in saved_games:
            row_frame = QtWidgets.QFrame()
            row_frame.setObjectName("panel")
            row_layout = QtWidgets.QHBoxLayout(row_frame)
            row_layout.setContentsMargins(10, 6, 10, 6)

            name_lbl = QtWidgets.QLabel(game.get("name", "?"))
            name_lbl.setStyleSheet(
                "font-size: 13px; font-weight: 600; background: transparent;"
            )
            group_lbl = QtWidgets.QLabel(t("migration_no_group"))
            group_lbl.setStyleSheet(
                f"font-size: 12px; color: {TEXT_DIM}; background: transparent;"
            )

            btn_pick = QtWidgets.QPushButton(t("group_select_label"))
            btn_pick.setMinimumHeight(35)
            btn_create = QtWidgets.QPushButton(t("group_create_btn"))
            btn_create.setMinimumHeight(35)

            row_layout.addWidget(name_lbl, 1)
            row_layout.addWidget(group_lbl)
            row_layout.addWidget(btn_pick)
            row_layout.addWidget(btn_create)

            rows.addWidget(row_frame)

            entry = {"game": game, "label": group_lbl, "group": None}
            self._game_rows.append(entry)
            btn_pick.clicked.connect(
                lambda _, e=entry: self._pick_group(e, create=False)
            )
            btn_create.clicked.connect(
                lambda _, e=entry: self._pick_group(e, create=True)
            )

        rows.addStretch()
        layout.addWidget(_sep())

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_skip = QtWidgets.QPushButton(t("pending_sync_skip"))
        btn_ok = QtWidgets.QPushButton(t("ok"))
        btn_ok.setObjectName("primary")
        btn_skip.clicked.connect(self.reject)
        btn_ok.clicked.connect(self._on_ok)
        btn_row.addWidget(btn_skip)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

    def _pick_group(self, entry: Dict, create: bool) -> None:
        if create:
            dlg = GroupCreateDialog(self, self._client)
            if dlg.exec() and dlg.created_group:
                self._assign(entry, dlg.created_group)
        else:
            dlg = GroupSelectDialog(self, self._client)
            if dlg.exec() and dlg.selected_group:
                self._assign(entry, dlg.selected_group)

    def _assign(self, entry: Dict, group: Dict) -> None:
        entry["group"] = group
        entry["label"].setText(
            t("group_selected", name=group["name"], code=group["code"])
        )
        entry["label"].setStyleSheet(
            f"font-size: 12px; color: {SUCCESS}; background: transparent;"
        )

    def _on_ok(self) -> None:
        for entry in self._game_rows:
            fp = str(entry["game"].get("filepath", ""))
            self.group_assignments[fp] = entry.get("group")
        self.accept()


class CelebrationOverlay(QtWidgets.QWidget):
    """
    Overlay-Widget das über dem übergeordneten Fenster erscheint und nach
    einigen Sekunden wieder ausblendet. Hintergrund ist opak (kein
    Transparent-Durchschimmern der Spielansicht), das Fade geschieht über
    QGraphicsOpacityEffect damit die Textfarbe nicht verwaschen wirkt.
    """

    def __init__(self, parent: QtWidgets.QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NoSystemBackground)

        self._timer_hold: Optional[QtCore.QTimer] = None

        # Kombinierter Container für Hintergrund + Label mit geteiltem
        # Opacity-Effekt – so bleibt der Text immer fully contrasted.
        self._panel = QtWidgets.QFrame(self)
        self._panel.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._panel.setStyleSheet(f"""
            QFrame {{
                background-color: #141232;
                border: 2px solid {ACCENT};
                border-radius: 18px;
            }}
            """)
        panel_layout = QtWidgets.QVBoxLayout(self._panel)
        panel_layout.setContentsMargins(18, 18, 18, 18)

        self._label = QtWidgets.QLabel(self._panel)
        self._label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._label.setWordWrap(True)
        self._label.setStyleSheet("""
            QLabel {
                color: white;
                font-size: 32px;
                font-weight: 800;
                letter-spacing: 1px;
                background: transparent;
            }
            """)
        panel_layout.addWidget(self._label)

        self._opacity_effect = QtWidgets.QGraphicsOpacityEffect(self._panel)
        self._opacity_effect.setOpacity(0.0)
        self._panel.setGraphicsEffect(self._opacity_effect)

        # Kept for backwards compatibility with external code that reached
        # for ``.setStyleSheet`` directly on the frame.
        self._bg = self._panel

        self.hide()

    # ── public API ────────────────────────────────────────────────────────────

    def show_event(
        self,
        emoji: str,
        headline: str,
        subline: str = "",
        color: str = ACCENT,
        hold_ms: Optional[int] = None,
    ) -> None:
        """Einblenden mit Text, dann nach hold_ms ms ausblenden.

        Wird ``hold_ms`` weggelassen, greift der konfigurierte Wert aus den
        App-Einstellungen (``message_display_duration_ms``).
        """
        if hold_ms is None:
            try:
                from app_settings import get_message_display_duration_ms

                hold_ms = get_message_display_duration_ms()
            except Exception:
                hold_ms = 2200

        text = f"{emoji}\n{headline}"
        if subline:
            text += f"\n{subline}"
        self._label.setText(text)
        self._label.setStyleSheet(f"""
            QLabel {{
                color: {color};
                font-size: 30px;
                font-weight: 800;
                letter-spacing: 1px;
                background: transparent;
            }}
            """)

        self._resize_to_parent()
        self._opacity_effect.setOpacity(0.0)
        self.show()
        self.raise_()

        self._fade(
            target=1.0,
            step=0.08,
            interval=20,
            callback=lambda: self._start_hold(hold_ms),
        )

    # ── private helpers ───────────────────────────────────────────────────────

    def _resize_to_parent(self) -> None:
        if self.parent():
            self.setGeometry(self.parent().rect())
            # centre the background panel
            w, h = 520, 220
            x = (self.width() - w) // 2
            y = (self.height() - h) // 2
            self._panel.setGeometry(x, y, w, h)

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        self._resize_to_parent()
        super().resizeEvent(event)

    def _start_hold(self, hold_ms: int) -> None:
        self._timer_hold = QtCore.QTimer(self)
        self._timer_hold.setSingleShot(True)
        self._timer_hold.timeout.connect(self._start_fade_out)
        self._timer_hold.start(hold_ms)

    def _start_fade_out(self) -> None:
        self._fade(target=0.0, step=-0.06, interval=25, callback=self.hide)

    def _fade(self, target: float, step: float, interval: int, callback) -> None:
        """Animate panel opacity from current value towards target."""
        tmr = QtCore.QTimer(self)
        tmr.setInterval(interval)

        def _tick() -> None:
            cur = self._opacity_effect.opacity()
            nxt = max(0.0, min(1.0, cur + step))
            self._opacity_effect.setOpacity(nxt)
            if (step > 0 and nxt >= target) or (step < 0 and nxt <= target):
                tmr.stop()
                callback()

        tmr.timeout.connect(_tick)
        tmr.start()


# ─────────────────────────────────────────────────────────────────────────────
# OfflineGameReminderDialog – end-of-game reminder when no group is bound
# ─────────────────────────────────────────────────────────────────────────────


class OfflineGameReminderDialog(ThemedDialog):
    """Shown after a game ends without a group. Offers to save locally.

    Returns ``QDialog.Accepted`` when the user clicks "Save to device";
    ``QDialog.Rejected`` when they click "Discard".
    """

    def __init__(self, parent: QtWidgets.QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("offline_reminder_title"))
        self.setMinimumWidth(440)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(28, 24, 28, 20)

        title = QtWidgets.QLabel(f"🔌  {t('offline_reminder_title')}")
        title.setStyleSheet(
            f"font-size: 18px; font-weight: 700; color: {ACCENT}; background: transparent;"
        )
        layout.addWidget(title)
        layout.addWidget(_sep())

        msg = QtWidgets.QLabel(t("offline_reminder_message"))
        msg.setWordWrap(True)
        msg.setStyleSheet(
            f"font-size: 14px; color: {_text_color()}; line-height: 1.5; background: transparent;"
        )
        layout.addWidget(msg)

        layout.addWidget(_sep())

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_discard = QtWidgets.QPushButton(t("offline_discard"))
        btn_save = QtWidgets.QPushButton(f"💾  {t('offline_save_device')}")
        btn_save.setObjectName("primary")
        btn_discard.clicked.connect(self.reject)
        btn_save.clicked.connect(self.accept)
        btn_row.addWidget(btn_discard)
        btn_row.addWidget(btn_save)
        layout.addLayout(btn_row)
