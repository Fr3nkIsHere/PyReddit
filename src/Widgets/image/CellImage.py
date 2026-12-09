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
*                            PyReddit Cell Image Source Code                            *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""

import sys
import threading
from base64 import b64encode
from contextlib import suppress
from io import BytesIO
from multiprocessing.shared_memory import SharedMemory
from typing import Self, Final

from PIL import Image, ImageOps
from rich.table import Table
from textual.app import RenderResult
from textual.geometry import Size
from textual.widget import Widget
# shortcut: private module of textual-image (the cell size it measured, how it asks the terminal), upgrade if it becomes public
from textual_image._terminal import capture_until_primary_da, get_cell_size, prepare_terminal_sequence
from textual_image.renderable import HalfcellImage, Image as BestImage, TGPImage
import textual_image.renderable.tgp as tgp  # shortcut: its private _send_tgp_message (tmux too) for our kitty messages, own writer if it changes


# kitty's real images, detected by textual-image when imported (before Textual starts): False forces half cells.
# Everywhere else half cells: Sixel, the other choice of textual-image, can't be drawn inside lines of text (a list)
KITTY: Final[bool] = BestImage is TGPImage
# One message at a time to kitty: the pieces of an image stay together.
# shortcut: textual-image's own sends (thumbnails, banner) don't take it: a thumbnail drawn while a GIF frame is going out could be lost, wrap its send if it happens
KITTY_LOCK: Final[threading.Lock] = threading.Lock()
# kitty numbers the rows and columns of an image with these marks: an image covers at most 297 cells per side
KITTY_MAX_CELLS: Final[int] = len(tgp._NUMBER_TO_DIACRITIC)  # shortcut: textual-image's private table, 297 by hand if it changes


def kittyReadsSharedMemory() -> bool:
    """
        Asks kitty if it can read images from shared memory, the fast way for the video frames: it can only on the same
        computer (not over SSH). Like textual-image's question, it must be asked before Textual starts reading the keyboard.

        Return:
            bool -> True if kitty read the test pixel
    """
    memory: SharedMemory | None = None
    try:
        memory = SharedMemory(create=True, size=3, track=False)  # one black pixel. track=False: kitty removes it, not Python
        name: str = b64encode(f"/{memory.name}".encode()).decode()
        with capture_until_primary_da(2) as response:  # everyone answers "\x1b[c", after kitty: no waiting on silence
            sys.__stdout__.write(prepare_terminal_sequence(f"\x1b_Gi=31,a=q,t=s,f=24,s=1,v=1;{name}\x1b\\") + "\x1b[c")
            sys.__stdout__.flush()
        return "i=31;OK" in response.sequence
    except Exception:  # no shared memory, no answer...: the frames go through the terminal
        return False
    finally:
        if memory is not None:
            memory.close()
            with suppress(FileNotFoundError):
                memory.unlink()  # kitty removes it once read: if it's still here, nobody read it


# The video frames: kitty reads them from shared memory (RAM, same computer), otherwise they go through the terminal.
# A player that sees kitty not reading them (tmux attached from another computer...) sets it to False
KITTY_SHM: bool = KITTY and kittyReadsSharedMemory()


def cellImage(image: Image.Image, cols: int, rows: int) -> TGPImage | HalfcellImage | Table:
    """
        The image cut to fill cols × rows cells without deforming it (the middle is kept, like Reddit's thumbnails):
        with kitty the real pixels, elsewhere half cells. kitty receives the image the first time it's drawn, after
        that only the cells that point to it are written, like any text.

        Args:
            @image: Image.Image -> The image (PIL)
            @cols: int -> Width in cells
            @rows: int -> Height in cells (never more than KITTY_MAX_CELLS here: banner, icon, thumbnails)
        Return:
            TGPImage | HalfcellImage | Table -> A Rich renderable of cols × rows cells (Table: kitty pieces side by side)
    """
    cell = get_cell_size()  # pixels of a cell: the crop keeps the proportions of the box the image goes in
    image = image.convert("RGBA" if image.mode in ("RGBA", "LA", "P") else "RGB")  # transparent icons stay transparent
    fitted: Image.Image = ImageOps.fit(image, (cols * cell.width, rows * cell.height))
    if not KITTY:
        return HalfcellImage(fitted, width=cols, height=rows)
    # shortcut: images sent to kitty are never deleted (kitty drops the oldest past its memory quota), delete them if kitty slows down
    pieces: list[TGPImage] = []
    for left in range(0, cols, KITTY_MAX_CELLS):  # wider than kitty can number (the banner in a big terminal): side-by-side pieces
        width: int = min(KITTY_MAX_CELLS, cols - left)
        pieces.append(TGPImage(fitted.crop((left * cell.width, 0, (left + width) * cell.width, fitted.height)), width=width, height=rows))
    if len(pieces) == 1:
        return pieces[0]
    grid: Table = Table.grid()  # one row, no space between the pieces
    grid.add_row(*pieces)
    return grid


def kittySend(image: Image.Image, **keys: int | str) -> None:
    """
        Sends an image to kitty (a="t") or a frame of an animation (a="f"), as PNG (see kittyData).

        Args:
            @image: Image.Image -> The image (PIL), already at the size to send
            @keys: int | str -> The keys of the protocol for the first piece (a, i, z...)
    """
    buffer: BytesIO = BytesIO()
    image.save(buffer, format="png", compress_level=1)  # fast: it's encoded at every zoom and for every frame
    kittyData(buffer.getvalue(), f=100, **keys)


def kittyData(data: bytes, **keys: int | str) -> None:
    """
        Sends data to kitty through the terminal (a PNG, a raw frame...), in base64 pieces of 4096 bytes.
        It can be called from a thread: the pieces never get mixed with those of another image or a command.

        Args:
            @data: bytes -> The data, in the format the keys say (f=100 PNG, f=24 RGB, o="z" compressed...)
            @keys: int | str -> The keys of the protocol for the first piece (a, i, f, s, v...)
    """
    encoded: str = b64encode(data).decode()
    pieces: list[str] = [encoded[start:start + 4096] for start in range(0, len(encoded), 4096)]
    with KITTY_LOCK:
        for index, piece in enumerate(pieces):
            more: int = int(index < len(pieces) - 1)
            if index == 0:
                tgp._send_tgp_message(m=more, q=2, payload=piece, **keys)
            else:  # the protocol wants only m on the next pieces (and a=f for the frames)
                tgp._send_tgp_message(a="f" if keys.get("a") == "f" else None, m=more, q=2, payload=piece)


def kittyCommand(**keys: int | str) -> None:
    """
        Sends a command to kitty (placement, animation, deletion, a frame in shared memory), never in the middle of an image being sent.

        Args:
            @keys: int | str -> The keys of the protocol (a, i...), payload too
    """
    with KITTY_LOCK:
        tgp._send_tgp_message(q=2, **keys)


def kittyCells(imageId: int, cols: int, rows: int) -> TGPImage:
    """
        The cells where kitty draws an image already sent with its placement (a="p", U=1).

        Args:
            @imageId: int -> The ID of the image
            @cols: int -> Width, in cells
            @rows: int -> Height, in cells
        Return:
            TGPImage -> A Rich renderable of cols × rows cells: it only draws them, it doesn't send anything
    """
    cells: TGPImage = TGPImage(Image.new("RGBA", (1, 1)), width=cols, height=rows)
    cells.terminal_image_id = imageId  # shortcut: textual-image only draws the cells of an image it thinks already sent, own renderable if it changes
    return cells


class CoverImage(Widget):
    """
        An image that fills the widget, cut in the middle where it doesn't fit (the banner, the icon).
        It's prepared again only when the widget changes size: otherwise kitty would get it again at every redraw.
    """

    def __init__(self: Self, id: str | None = None) -> None:
        """
            Initialise the widget, empty until show().

            Args:
                @id: str | None -> The ID of the widget in the DOM
        """
        super().__init__(id=id)
        self.image: Image.Image | None = None
        self.drawn: tuple[Size, TGPImage | HalfcellImage | str] = (Size(0, 0), "")  # the size it was prepared for

    def show(self: Self, image: Image.Image) -> None:
        """
            Shows an image.

            Args:
                @image: Image.Image -> The image (PIL)
        """
        self.image = image
        self.drawn = (Size(0, 0), "")
        self.refresh()

    def render(self: Self) -> RenderResult:
        """
            The image at the size of the widget.

            Return:
                RenderResult -> The image, or "" while there is none
        """
        if self.image is not None and self.size.area and self.drawn[0] != self.size:
            self.drawn = (self.size, cellImage(self.image, self.size.width, self.size.height))
        return self.drawn[1]
