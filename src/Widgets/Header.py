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

from textual.app import App, ComposeResult
from textual.widgets import Header
from textual.widgets._header import HeaderClock, HeaderTitle
from textual.widget import Reactive
from textual import log
from typing import Self, Final

class Header(Header):
    """
        An Header replacement of the textual.widgets.Header implementation of an Header
    """

    def __init__(self: Self, 
                show_clock: bool = False,
                name: str | None = None,
                id: str | None = None,
                classes: str | None = None) -> None:
        """Initialise the header widget.

        Args:
            @show_clock: ``True`` if the clock should be shown on the right of the header.
            @name: The name of the header widget.
            @id: The ID of the header widget in the DOM.
            @classes: The CSS classes of the header widget.
        """
        super().__init__(show_clock=show_clock, name=name, id=id, classes=classes)

    def compose(self: Self) -> ComposeResult:
        yield HeaderTitle()
        yield HeaderClock() if self._show_clock else HeaderClockSpace()
        
    
    def _on_click(self: Self) -> None:
        return