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
*                           PyReddit Header Widget Source Code                          *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""

from typing import Self

from textual.app import ComposeResult
from textual.widgets import Header
from textual.widgets._header import HeaderClock, HeaderClockSpace, HeaderTitle

class Header(Header):
    """
        An Header replacement of the textual.widgets.Header implementation of an Header: without Textual's icon,
        and a click doesn't make it taller.
    """

    def compose(self: Self) -> ComposeResult:
        """
            The title in the middle and, on the right, the clock (or its empty space).

            Return:
                ComposeResult -> The widgets
        """
        yield HeaderTitle()
        yield HeaderClock() if self._show_clock else HeaderClockSpace()

    def _on_click(self: Self) -> None:
        """
            A click does nothing (Textual's Header becomes taller).
        """
