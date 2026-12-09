"""
*****************************************************************************************
*                                                                                       *
*    '########::'##:::'##:'########::'########:'########::'########::'####:'########:   *
*     ##.... ##:. ##:'##:: ##.... ##: ##.....:: ##.... ##: ##.... ##:. ##::... ##..::   *
*     ##:::: ##::. ####::: ##:::: ##: ##::::::: ##:::: ##: ##:::: ##:: ##::::: ##::::   *
*     ########::::. ##:::: ########:: ######::: ##:::: ##: ##:::: ##:: ##::::: ##::::   *
*     ##.....:::::: ##:::: ##.. ##::: ##...:::: ##:::: ##: ##:::: ##:: ##::::: ##::::   *
*     ##::::::::::: ##:::: ##::. ##:: ##::::::: ##:::: ##: ##:::: ##:: ##::::: ##::::   *
*     ##::::::::::: ##:::: ##:::. ##: ########: ########:: ########::'####:::: ##::::   *
*    ..::::::::::::..:::::..:::::..::........::........:::........:::....:::::..:::::   *
*                                                                                       *
*                                                                                       *
*                             Use Reddit in your Terminal!                              *
*                                          by                                           *
*                                     Fr3nkIsHere                                       *
*                                                                                       *
*                Software Usable under MIT License (read the file LICENSE)              *
*                                                                                       *
*                                                                                       *
*                           PyReddit Loading Bar Source Code                            *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""

from collections import Counter
from typing import Self, Final

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Label, ProgressBar


class LoadingBar(Horizontal):
    """
        One line while something downloads: what it is (posts, rules, images 3/25...) and, in the bar, how much of
        everything is done. It disappears by itself when all is done.
        Yield it as the last widget of the screen: it goes at the bottom, above the Footer (not docked: two widgets
        docked at the bottom are drawn on the same line, it would cover the Footer).
    """

    DEFAULT_CSS: Final[str] = """
    LoadingBar {
        height: 1;
        display: none;
        padding: 0 1;
        &.-loading {
            display: block;
        }
        Label {
            width: 1fr;
            padding-left: 1;
            color: $text-muted;
        }
    }
    """

    def __init__(self: Self, id: str | None = None) -> None:
        """
            Initialise the bar, hidden.

            Args:
                @id: str | None -> The ID of the widget in the DOM
        """
        super().__init__(id=id)
        self.started: Counter[str] = Counter()   # downloads started, by kind ("posts", "images"...)
        self.finished: Counter[str] = Counter()  # downloads done (or failed), by kind
        self.bar: ProgressBar = ProgressBar(show_percentage=False, show_eta=False)
        self.label: Label = Label()

    def compose(self: Self) -> ComposeResult:
        """
            The bar and, on its right, what is downloading.

            Return:
                ComposeResult -> The widgets
        """
        yield self.bar
        yield self.label

    def start(self: Self, what: str, count: int = 1) -> None:
        """
            Some downloads start.

            Args:
                @what: str -> What they are, as the label says it ("posts", "images"...)
                @count: int -> How many
        """
        self.started[what] += count
        self._update()

    def done(self: Self, what: str) -> None:
        """
            A download ended (well or not).

            Args:
                @what: str -> What it was, the same word given to start()
        """
        self.finished[what] += 1
        self._update()

    def _update(self: Self) -> None:
        """
            Updates bar and label; when everything is done it hides and starts again from zero.
        """
        total, finished = self.started.total(), self.finished.total()
        if finished >= total:
            self.started.clear()
            self.finished.clear()
            self.remove_class("-loading")
            return
        self.add_class("-loading")
        self.bar.update(total=total, progress=finished)
        pending: list[str] = [f"{what} {self.finished[what]}/{count}" if count > 1 else what
                              for what, count in self.started.items() if self.finished[what] < count]
        self.label.update(f"Loading {', '.join(pending)}…")
