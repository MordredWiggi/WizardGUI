"""
tutorial.py – First-run tour that explains the app step by step.

The tour highlights the real screens, but on demo copies with sample players:
nothing the user has set up, paused or saved is touched, and nothing is saved
or uploaded. While it runs, only the tour itself reacts to clicks and keys.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional

from PyQt6 import QtCore, QtGui, QtWidgets

import app_settings
from app_settings import t, get_theme
from game_control import GameControl, RoundResult
from game_view import GameView
from save_manager import SaveManager
from setup_view import AVATARS, SetupView
from style import ACCENT, BG_PANEL, TEXT_DIM, TEXT_MAIN, TEXT_MAIN_L
from translations import LANGUAGE_NAMES

DEMO_NAMES = ("Anna", "Ben", "Cleo")
# (bid, made) per player and round, so the demo chart has something to show.
DEMO_ROUNDS = (((1, 1), (0, 0), (1, 0)), ((0, 1), (1, 1), (0, 0)), ((2, 2), (0, 0), (0, 1)))


def _demo_players() -> List[dict]:
    return [{"name": n, "avatar": AVATARS[i]} for i, n in enumerate(DEMO_NAMES)]


def _demo_game() -> GameControl:
    game = GameControl(_demo_players(), initial_dealer_index=0)
    for results in DEMO_ROUNDS:
        game.submit_round([RoundResult(said, made) for said, made in results])
    return game


@dataclass
class TourStep:
    key: str  # texts are tour_<key>_title and tour_<key>_text
    screen: Optional[QtWidgets.QWidget] = None
    # Widgets to highlight together; empty for a step without a highlight.
    targets: Callable[[], List[QtWidgets.QWidget]] = lambda: []


class TourOverlay(QtWidgets.QWidget):
    """Dims the window, leaves the current target visible and explains it."""

    finished = QtCore.pyqtSignal()
    step_changed = QtCore.pyqtSignal(object)  # TourStep
    language_chosen = QtCore.pyqtSignal(str)

    _PADDING = 8
    _GAP = 16
    _BUBBLE_WIDTH = 400

    def __init__(self, parent: QtWidgets.QWidget, steps: List[TourStep]) -> None:
        super().__init__(parent)
        self._steps = steps
        self._index = 0
        self._hole = QtCore.QRect()
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self._build_bubble()
        parent.installEventFilter(self)

    # ── Construction ────────────────────────────────────────────────────────

    def _build_bubble(self) -> None:
        self._bubble = QtWidgets.QFrame(self)
        self._bubble.setObjectName("tour_bubble")
        layout = QtWidgets.QVBoxLayout(self._bubble)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(10)

        self._title = QtWidgets.QLabel()
        self._text = QtWidgets.QLabel()
        self._text.setWordWrap(True)
        self._text.setFixedWidth(self._BUBBLE_WIDTH - 44)
        layout.addWidget(self._title)
        layout.addWidget(self._text)

        # Language choice on the first step: the app starts in German, and a
        # tour is useless in a language the user can't read.
        self._languages = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self._languages)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(6)
        self._language_buttons: dict[str, QtWidgets.QPushButton] = {}
        for code, name in LANGUAGE_NAMES.items():
            button = QtWidgets.QPushButton(name)
            button.setCheckable(True)
            button.setStyleSheet(
                "QPushButton { padding: 5px 8px; font-size: 13px; }"
                f"QPushButton:checked {{ border: 2px solid {ACCENT}; color: {ACCENT}; }}"
            )
            button.clicked.connect(lambda _=False, c=code: self.language_chosen.emit(c))
            self._language_buttons[code] = button
            row.addWidget(button)
        layout.addWidget(self._languages)

        self._progress = QtWidgets.QLabel()
        self._btn_skip = QtWidgets.QPushButton()
        self._btn_skip.setObjectName("toolbar_btn")
        self._btn_back = QtWidgets.QPushButton()
        self._btn_next = QtWidgets.QPushButton()
        self._btn_next.setObjectName("primary")
        self._btn_next.setStyleSheet("font-size: 14px; padding: 7px 18px;")
        self._btn_skip.clicked.connect(self.finish)
        self._btn_back.clicked.connect(self.back)
        self._btn_next.clicked.connect(self.next)

        buttons = QtWidgets.QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self._btn_skip)
        buttons.addStretch()
        buttons.addWidget(self._progress)
        buttons.addWidget(self._btn_back)
        buttons.addWidget(self._btn_next)
        layout.addLayout(buttons)

    # ── Navigation ──────────────────────────────────────────────────────────

    @property
    def step(self) -> TourStep:
        return self._steps[self._index]

    def start(self) -> None:
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.show_step(0)

    def next(self) -> None:
        if self._index + 1 >= len(self._steps):
            self.finish()
        else:
            self.show_step(self._index + 1)

    def back(self) -> None:
        if self._index > 0:
            self.show_step(self._index - 1)

    def finish(self) -> None:
        self.parentWidget().removeEventFilter(self)
        self.hide()
        self.finished.emit()

    def show_step(self, index: int) -> None:
        self._index = index
        self.step_changed.emit(self.step)
        self.refresh()
        self._btn_next.setFocus()
        # A screen that was just swapped in gets its final layout only after
        # this event; measure again then.
        QtCore.QTimer.singleShot(0, self._place)

    def refresh(self) -> None:
        """(Re)write all texts, e.g. after the language was changed."""
        main = TEXT_MAIN_L if get_theme() == "light" else TEXT_MAIN
        panel = "#ffffff" if get_theme() == "light" else BG_PANEL
        self._bubble.setStyleSheet(
            f"QFrame#tour_bubble {{ background: {panel}; border: 2px solid {ACCENT}; "
            f"border-radius: 12px; }}"
        )
        self._title.setStyleSheet(
            f"font-size: 18px; font-weight: 700; color: {ACCENT}; background: transparent;"
        )
        self._text.setStyleSheet(
            f"font-size: 15px; color: {main}; background: transparent;"
        )
        self._progress.setStyleSheet(
            f"font-size: 13px; color: {TEXT_DIM}; background: transparent;"
        )

        first, last = self._index == 0, self._index == len(self._steps) - 1
        self._title.setText(t(f"tour_{self.step.key}_title"))
        self._text.setText(t(f"tour_{self.step.key}_text"))
        self._text.ensurePolished()
        self._text.setFixedHeight(self._text.heightForWidth(self._text.width()))
        self._progress.setText(f"{self._index + 1}/{len(self._steps)}")
        self._btn_skip.setText(t("tour_skip"))
        self._btn_skip.setVisible(not last)
        self._btn_back.setText(t("tour_back"))
        self._btn_back.setVisible(not first)
        self._btn_next.setText(t("tour_finish" if last else "tour_next"))
        self._languages.setVisible(first)
        for code, button in self._language_buttons.items():
            button.setChecked(code == app_settings.get_language())
        self._place()

    # ── Geometry ────────────────────────────────────────────────────────────

    def _target_rect(self) -> QtCore.QRect:
        rect = QtCore.QRect()
        for widget in self.step.targets():
            top_left = widget.mapTo(self.parentWidget(), QtCore.QPoint(0, 0))
            rect = rect.united(QtCore.QRect(top_left, widget.size()))
        if rect.isNull():
            return rect
        p = self._PADDING
        return rect.adjusted(-p, -p, p, p).intersected(self.rect())

    def _place(self) -> None:
        """Put the bubble next to the target, wherever there is room for it."""
        self._hole = self._target_rect()
        self._bubble.layout().activate()
        self._bubble.adjustSize()
        size = self._bubble.size()
        hole, area, gap = self._hole, self.rect(), self._GAP
        if hole.isEmpty():
            x = (area.width() - size.width()) // 2
            y = (area.height() - size.height()) // 2
        else:
            x = hole.center().x() - size.width() // 2
            y = hole.top()
            if hole.bottom() + gap + size.height() <= area.height():
                y = hole.bottom() + gap
            elif hole.top() - gap - size.height() >= 0:
                y = hole.top() - gap - size.height()
            elif hole.right() + gap + size.width() <= area.width():
                x = hole.right() + gap
            else:
                x = hole.left() - gap - size.width()
        x = max(gap, min(x, area.width() - size.width() - gap))
        y = max(gap, min(y, area.height() - size.height() - gap))
        self._bubble.move(x, y)
        self.update()

    def eventFilter(self, obj: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if obj is self.parentWidget() and event.type() == QtCore.QEvent.Type.Resize:
            self.setGeometry(self.parentWidget().rect())
            # The screens below are laid out after the window itself.
            QtCore.QTimer.singleShot(0, self._place)
        return super().eventFilter(obj, event)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        dim = QtGui.QPainterPath()
        dim.addRect(QtCore.QRectF(self.rect()))
        if not self._hole.isEmpty():
            hole = QtGui.QPainterPath()
            hole.addRoundedRect(QtCore.QRectF(self._hole), 10, 10)
            dim = dim.subtracted(hole)
        painter.fillPath(dim, QtGui.QColor(6, 6, 18, 190))
        if not self._hole.isEmpty():
            painter.setPen(QtGui.QPen(QtGui.QColor(ACCENT), 2))
            painter.drawRoundedRect(QtCore.QRectF(self._hole), 10, 10)

    # ── Input: nothing gets through to the screens below ────────────────────

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        event.accept()

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        event.accept()

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        key = QtCore.Qt.Key
        if event.key() == key.Key_Escape:
            self.finish()
        elif event.key() in (key.Key_Right, key.Key_Return, key.Key_Enter):
            self.next()
        elif event.key() == key.Key_Left:
            self.back()
        event.accept()

    def focusNextPrevChild(self, forward: bool) -> bool:
        """Tab stays inside the bubble."""
        order = [
            w
            for w in (*self._language_buttons.values(), self._btn_skip, self._btn_back, self._btn_next)
            if w.isVisible()
        ]
        if not order:  # focus moves on while the overlay is being hidden
            return False
        current = self.focusWidget()
        index = order.index(current) if current in order else -1
        order[(index + (1 if forward else -1)) % len(order)].setFocus()
        return True


class Tutorial(QtCore.QObject):
    """Runs the tour inside the main window and cleans up after it."""

    finished = QtCore.pyqtSignal()

    def __init__(
        self,
        window: QtWidgets.QMainWindow,
        stack: QtWidgets.QStackedWidget,
        save_manager: SaveManager,
        on_language: Callable[[], None],
    ) -> None:
        super().__init__(window)
        self._stack = stack
        self._previous = stack.currentWidget()
        self._on_language = on_language

        self._setup = SetupView(save_manager)
        self._setup.show_demo_players(_demo_players())
        self._game = GameView(_demo_game())
        self._screens = (self._setup, self._game)
        for screen in self._screens:
            stack.addWidget(screen)

        setup, game = self._setup, self._game
        self.overlay = TourOverlay(
            window,
            [
                TourStep("welcome", setup),
                TourStep("group", setup, lambda: [setup.tour_group]),
                TourStep("players", setup, lambda: [setup.tour_players]),
                TourStep("mode", setup, lambda: [setup.tour_mode]),
                TourStep("start", setup, lambda: [setup.tour_start]),
                TourStep("entry", game, lambda: [game.tour_entry]),
                TourStep("complete", game, lambda: [game.btn_round_done]),
                TourStep("actions", game, lambda: game.tour_actions),
                TourStep("done", setup),
            ],
        )
        self.overlay.step_changed.connect(self._on_step)
        self.overlay.language_chosen.connect(self._on_language_chosen)
        self.overlay.finished.connect(self._on_finished)

    def start(self) -> None:
        self.overlay.start()

    def _on_step(self, step: TourStep) -> None:
        self._stack.setCurrentWidget(step.screen)
        # Scroll the target into view; the layout must be up to date for that.
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.LayoutRequest)
        if step.screen is self._setup:
            for widget in step.targets():
                self._setup.scroll_to(widget)

    def _on_language_chosen(self, code: str) -> None:
        app_settings.set_language(code)
        for screen in self._screens:
            screen.retranslate_ui()
        self._on_language()
        self.overlay.refresh()

    def _on_finished(self) -> None:
        app_settings.set_tutorial_done()
        self._stack.setCurrentWidget(self._previous)
        for screen in self._screens:
            self._stack.removeWidget(screen)
            screen.deleteLater()
        self.overlay.deleteLater()
        self.finished.emit()
        self.deleteLater()
