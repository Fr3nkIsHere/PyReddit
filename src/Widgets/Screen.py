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
*                           PyReddit Base Screen Source Code                            *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""

from typing import Final, Self

from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen, Screen
from textual.widgets import Footer

from Widgets.Header import Header


class PyRedditScreen(Screen):
    """
        The base of every PyReddit screen: the Header on top and, at the bottom, the Footer
        with the keys of the section that has the focus (it changes by itself while you move with Tab).

        Subclasses do `yield from super().compose()` and then yield their widgets:
        Header and Footer are docked (top / bottom), so the order doesn't matter.
    """

    ALLOW_IN_MAXIMIZED_VIEW = "Header, Footer"  # still visible when a widget is full screen (Textual keeps only the Footer)

    def compose(self: Self) -> ComposeResult:
        """
            The Header and the Footer: subclasses add their widgets after them.

            Return:
                ComposeResult -> Header and Footer
        """
        yield Header(show_clock=True, id="Header")
        yield Footer()


class Popup[ResultType](ModalScreen[ResultType]):
    """
        The base of the small windows over a screen (Clear cache, Open a subreddit, Sort, Search, Create post): in the
        middle, with the screen behind still visible, darkened less than Textual does. The box is the widget with the
        class "box" (each window gives it its size): round border with the title in the middle. Esc closes.
    """

    DEFAULT_CSS: Final[str] = """
    Popup {
        align: center middle;
        background: $background 30%;  /* the screen behind: less dark than Textual's 60% */
        .box {
            height: auto;
            padding: 0 1;
            border: round $accent;
            border-title-align: center;
            background: $surface;
        }
    }
    """

    BINDINGS = [Binding("escape", "app.pop_screen", "Close")]
