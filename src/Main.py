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
*                            PyReddit Main Source Code                                  *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""

import shutil
from contextlib import suppress
from pathlib import Path
from sys import stdout
from typing import Self, Final, Iterable
from os import getenv
from dotenv import load_dotenv

from textual.binding import Binding
from textual.app import App, ComposeResult, SystemCommand
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Label

from praw import Reddit
from prawcore.exceptions import PrawcoreException

# Graphics
from Widgets.Screen import Popup
from Code.Subreddit.Subreddit import SubredditPopup
from Code.PyReddit.Home import Home

# Code
from Code.PyReddit.Login import Login


CACHE: str = "cache"  # where obtain puts images, GIFs, thumbnails, icons and emoji (relative to where the app runs, like their paths)


def _weight(folder: str) -> int:
    """
        How much a folder weighs, its subfolders included.

        Args:
            @folder: str -> The folder
        Return:
            int -> The bytes: 0 if it doesn't exist
    """
    total: int = 0
    for file in Path(folder).rglob("*"):
        with suppress(OSError):  # a download can rename or remove a file meanwhile
            total += file.stat().st_size if file.is_file() else 0
    return total


class CachePopup(Popup):
    """
        Clear cache (Ctrl+P palette): a small window that says how much the cache weighs and asks whether to delete it.
        Enter deletes it: what's on the screen stays, the rest downloads again when it's needed. Esc closes.
    """

    DEFAULT_CSS: Final[str] = """
    CachePopup {
        Vertical {
            width: 50;
        }
        .hint {
            color: $text-muted;
        }
    }
    """

    BINDINGS = [Binding("enter", "clear", "Delete")]  # Esc: Popup

    def __init__(self: Self) -> None:
        """
            Initialise the window, weighing the cache (a few ms for a thousand files).
        """
        super().__init__()
        self.weight: int = _weight(CACHE)

    def compose(self: Self) -> ComposeResult:
        """
            The box with the question and, below, the keys.

            Return:
                ComposeResult -> The widgets
        """
        with Vertical(classes="box") as box:
            box.border_title = "Clear cache"
            yield Label(f"Delete {self.weight / 2**20:.1f} MB of cache?" if self.weight else "The cache is already empty.")
            yield Label("Enter: delete · Esc: cancel" if self.weight else "Esc: close", classes="hint")

    def check_action(self: Self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """
            Enter deletes only if there is something to delete.

            Args:
                @action: str -> The action of the key
                @parameters: tuple[object, ...] -> Its parameters
            Return:
                bool | None -> True active, False not
        """
        return self.weight > 0 if action == "clear" else True

    def action_clear(self: Self) -> None:
        """
            Enter: deletes the whole cache folder and says how much space it freed.
        """
        shutil.rmtree(CACHE, ignore_errors=True)  # shortcut: on the UI thread (ms for a thousand files), in a thread if the cache gets huge
        self.app.notify(f"Cache emptied: {self.weight / 2**20:.1f} MB freed")
        self.dismiss()


class Main(App):
    """
        The Main Application, where everything is displayed
        (well... depends of the needing of course)
    """

    # Setting the CSS
    CSS_PATH: Final[str] = "Main.tcss"
    BINDINGS = [Binding("ctrl+s", "openSubreddit", "Open subreddit")]  # from every screen

    def __init__(self: Self, redditIstance: Reddit) -> None:
        """
            Initialise the app (run() starts it: see the end of this file).

            Args:
                @redditIstance: Reddit -> Reddit, already logged in
        """
        super().__init__()
        self.redditIstance: Reddit = redditIstance
        self.title: str = "PyReddit Alpha 0.5 "
        self.sub_title: str = " Home"
        self.id: str = "Main"

    def action_openSubreddit(self: Self) -> None:
        """
            Ctrl+S: the window to open a subreddit by name (only one at a time).
        """
        if not isinstance(self.screen, SubredditPopup):
            self.push_screen(SubredditPopup())

    def get_system_commands(self: Self, screen: Screen) -> Iterable[SystemCommand]:
        """
            The commands of the palette (Ctrl+P, on every screen): Textual's ones and Clear cache.

            Args:
                @screen: Screen -> The screen the palette was opened on
            Return:
                Iterable[SystemCommand] -> The commands
        """
        yield from super().get_system_commands(screen)
        yield SystemCommand("Clear cache", "Delete the downloaded images, GIFs, thumbnails, icons and emoji", self.action_clearCache)

    def action_clearCache(self: Self) -> None:
        """
            Clear cache (from the palette): the window that asks whether to delete it (only one at a time).
        """
        if not isinstance(self.screen, CachePopup):
            self.push_screen(CachePopup())

    def get_default_screen(self: Self) -> Home:
        """
            The screen shown at the start (Header & Footer are put by PyRedditScreen).

            Return:
                Home -> The home screen
        """
        return Home()


if __name__ == "__main__":
    # Checking the file .env (you need to supply one by yourself under the section Login of the README)
    if not load_dotenv(".env"):
        print("Error: Unable to load the file .env. Make sure i can open it!")
        exit(1)
    try:  # with the saved token or, the first time, through the browser
        reddit: Reddit = Login(clientID=getenv("CLIENT_ID"), clientSecret=getenv("CLIENT_SECRET"), Token=getenv("TOKEN")).getIstance()
    except PrawcoreException as error:  # no internet, Reddit down, the login refused...: a line, not a traceback
        print(f"Error: could not log in to Reddit ({error}). Check the connection and try again.")
        exit(1)
    app: Main = Main(reddit)
    stdout.write(f"\x1b]2;{app.title}-{app.sub_title}\x07")  # the title of the terminal window
    stdout.flush()
    app.run()
