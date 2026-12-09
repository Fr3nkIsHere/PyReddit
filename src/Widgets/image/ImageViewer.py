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
*                          PyReddit ImageViewer Source Code                             *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""


from typing import Self, Final, Iterator

from textual.app import App
from textual.events import MouseScrollDown, MouseScrollUp
from textual.geometry import Size
from textual.scroll_view import ScrollView
from textual.timer import Timer
from textual import work
from textual.worker import get_current_worker

from PIL import Image, ImageSequence
from textual_image.renderable import HalfcellImage, TGPImage

from Widgets.image import CellImage
from Widgets.image.CellImage import kittyCells, kittyCommand, kittySend


GIF_FPS: Final[int] = 12  # at most this many GIF frames per second: the faster ones are skipped, the speed stays right


class ImageViewer(ScrollView):
    """
        This is A Widget to display an image with Textual in half cells (textual-image) or, in kitty, with its real
        pixels: there the GIFs are animated by kitty itself.
    """

    DEFAULT_CSS: Final[str] = """
    ImageViewer {
        width: auto;
        height: auto;
        border: round rgb(200,200,200);
        content-align: center middle;
    }
    """

    can_focus = False  # the keys arrive from the MediaViewer around it: one Tab stop for the image

    ZOOM_STEP: Final[float] = 1.25  # +25% for every + (or mouse wheel)
    MAX_ZOOM: Final[float] = 8.0    # 800%
    MAX_LEVEL: Final[int] = 10      # 1.25 ** 10 > 8: the last step stops exactly at 800%
    PAN_STEP: Final[float] = 0.1    # every arrow moves 10% of the visible area

    def __init__(self: Self, 
                 path: str = "", 
                 image: Image.Image | None = None,
                 name: str | None = None,
                 id: str | None = None,
                 classes: str | None = None) -> None:

        """
        Initialise the image viewer widget.

        Args:
            @path: The Image Path needed to be shown.
            @image: The image already decoded (the download thread does it): without it, it's read from path here.
            @name: The name of the header widget.
            @id: The ID of the header widget in the DOM.
            @classes: The CSS classes of the header widget.
        """

        super().__init__(name=name, id=id, classes=classes)

        self.path: str = path
        self.width: int = 80    # the size when the CSS doesn't give one (in MediaViewer it takes all the room)
        self.height: int = 60
        if image is None:  # not given: read here
            with Image.open(path) as file:
                image = file.copy()
        self.image: Image.Image = image         # what is shown: of a GIF, the frame now
        self.iwidth: int = image.width          # Image width
        self.iheight: int = image.height        # Image height
        self.zoomLevel: int = 0                 # 0 = 100% (the whole image fits the widget)
        self.center: tuple[float, float] = (self.iwidth / 2, self.iheight / 2)  # Center of the visible area, in pixels of the original image

        # GIF: the file stays open and the frames are read one at a time while it plays (all of them could be hundreds of MB)
        self.animation: Image.Image | None = Image.open(self.path)
        try:
            animated: bool = getattr(self.animation, "is_animated", False)
        except Exception:  # broken right after the first frame (file cut or damaged): shown as a still image
            animated = False
        if not animated:
            self.animation.close()
            self.animation = None
        self.paused: bool = False
        self.timer: Timer | None = None

        # kitty: the image is sent in a thread (see _sendKitty), the widget only draws the cells where kitty shows it
        self.kittyKey: tuple | None = None    # the view sent last: visible area, size, zoom
        self.kittyId: int = 0                 # the image kitty is showing (0: none yet)
        self.previousId: int = 0              # the one before: deleted at the next change (its cells may still be on screen)
        self.kittyCells: TGPImage | str = ""  # the cells of kittyId

    def on_mount(self: Self) -> None:
        """
            Starts the animation, if the image is an animated GIF (in kitty it's kitty that animates it: see _sendKitty).
        """
        if self.animation and not CellImage.KITTY:
            self._schedule(self.animation.info.get("duration", 100) / 1000)

    def on_unmount(self: Self) -> None:
        """
            Closes the GIF file and deletes the images from kitty.
        """
        if self.animation:
            self.animation.close()
        for imageId in (self.kittyId, self.previousId):
            if imageId:
                kittyCommand(a="d", d="I", i=imageId)  # uppercase I: kitty also frees the data

    def _schedule(self: Self, delay: float) -> None:
        """
            Schedules the next GIF frame (never faster than GIF_FPS).

            Args:
                @delay: float -> Seconds until the next frame
        """
        self.timer = self.set_timer(max(delay, 1 / GIF_FPS), self._nextFrame)

    def _nextFrame(self: Self) -> None:
        """
            Goes on of at least 1/GIF_FPS of GIF time (skipping the frames in between) and draws it; at the end it loops.
        """
        elapsed: float = 0
        while elapsed < 1 / GIF_FPS:
            try:
                self.animation.seek(self.animation.tell() + 1)
            except Exception:  # the end, or a broken frame (file cut or damaged): from the first one again, like in a browser
                self.animation.seek(0)
            elapsed += max(self.animation.info.get("duration", 100), 10) / 1000  # 0 ms in some GIFs: never stop here
        self.image = self.animation.convert("RGBA")
        self.refresh()
        self._schedule(elapsed)

    def togglePause(self: Self) -> None:
        """
            Space: pauses / plays the GIF.
        """
        self.paused = not self.paused
        if CellImage.KITTY:  # kitty animates it: its animation stops / starts again
            if self.kittyId:
                kittyCommand(a="a", i=self.kittyId, s=1 if self.paused else 3, v=1)
        elif self.paused:
            self.timer.stop()
        else:
            self._schedule(0)

    def _on_mouse_scroll_up(self: Self, event: MouseScrollUp) -> None:
        """
            Mouse wheel up: zoom in.

            Args:
                @event: MouseScrollUp -> Textual's mouse event
        """
        self.zoomBy(1)

    def _on_mouse_scroll_down(self: Self, event: MouseScrollDown) -> None:
        """
            Mouse wheel down: zoom out.

            Args:
                @event: MouseScrollDown -> Textual's mouse event
        """
        self.zoomBy(-1)

    def get_content_width(self: Self, container: Size, viewport: Size) -> int:
        """
            The width Textual gives to the widget.

            Args:
                @container: Size -> The size of the container
                @viewport: Size -> The size of the screen
            Return:
                int -> The width
        """
        return self.width

    def get_content_height(self: Self, container: Size, viewport: Size, width: int) -> int:
        """
            The height Textual gives to the widget.

            Args:
                @container: Size -> The size of the container
                @viewport: Size -> The size of the screen
                @width: int -> The width already decided
            Return:
                int -> The height
        """
        return self.height

    @property
    def zoom(self: Self) -> float:
        """
            The zoom factor.

            Return:
                float -> 1 = 100%
        """
        return min(self.ZOOM_STEP ** self.zoomLevel, self.MAX_ZOOM)

    def zoomBy(self: Self, step: int) -> None:
        """
            +1 zooms in, -1 zooms out (never below 100%), around the center of the visible area.

            Args:
                @step: int -> +1 in, -1 out
        """
        self.zoomLevel = max(0, min(self.zoomLevel + step, self.MAX_LEVEL))
        self.refresh()
        self.refresh_bindings()  # the arrows change meaning (move / next image): update the Footer

    def pan(self: Self, dx: int, dy: int) -> None:
        """
            Moves the visible area of PAN_STEP in the direction (dx, dy).

            Args:
                @dx: int -> -1 left, +1 right
                @dy: int -> -1 up, +1 down
        """
        x, y, width, height, _ = self._view()
        self.center = (x + dx * width * self.PAN_STEP, y + dy * height * self.PAN_STEP)
        self.refresh()

    def _view(self: Self) -> tuple[float, float, float, float, float]:
        """
            The visible area of the original image (kept inside the image).

            Return:
                tuple[float, float, float, float, float] -> Center x, center y, width, height and the scale
                                                            from original pixels to widget pixels
        """
        # Half cells: every terminal cell is 1 pixel wide and 2 pixels tall; kitty its real pixels,
        # in at most KITTY_MAX_CELLS cells per side (as far as it can number them)
        cell = CellImage.get_cell_size() if CellImage.KITTY else Size(1, 2)
        most: float = CellImage.KITTY_MAX_CELLS if CellImage.KITTY else float("inf")
        boxWidth, boxHeight = min(self.size.width, most) * cell.width, min(self.size.height, most) * cell.height
        scale: float = min(boxWidth / self.iwidth, boxHeight / self.iheight) * self.zoom
        width: float = min(self.iwidth, boxWidth / scale)
        height: float = min(self.iheight, boxHeight / scale)
        x: float = min(max(self.center[0], width / 2), self.iwidth - width / 2)
        y: float = min(max(self.center[1], height / 2), self.iheight - height / 2)
        return x, y, width, height, scale

    def render(self: Self) -> HalfcellImage | TGPImage | str:
        """
            Draws the visible area of the image, resized to fit the widget. In kitty the cells where kitty shows it:
            the image itself is sent by _sendKitty, in a thread, when the visible area, the size or the zoom change.

            Return:
                HalfcellImage | TGPImage | str -> The image ("" while the widget has no size; in kitty until it's sent)
        """
        if not self.size.width or not self.size.height:  # not laid out yet
            return ""
        x, y, width, height, scale = self._view()
        box: tuple[int, int, int, int] = (int(x - width / 2), int(y - height / 2), int(x + width / 2), int(y + height / 2))
        if CellImage.KITTY:
            if (box, self.size, scale) != self.kittyKey:
                self.kittyKey = (box, self.size, scale)
                cell = CellImage.get_cell_size()
                factor: float = min(scale, 1)  # never bigger than the original: kitty enlarges it by itself
                self._sendKitty(self.app, self.kittyKey, box, (max(1, round(width * factor)), max(1, round(height * factor))),
                                max(1, round(width * scale / cell.width)), max(1, round(height * scale / cell.height)))
            return self.kittyCells
        cols, rows = max(1, int(width * scale)), max(1, int(height * scale) + 1) // 2  # a cell: 2 pixels, one above the other
        area: Image.Image = self.image.crop(box).resize((cols, rows * 2), Image.Resampling.NEAREST).convert("RGBA")  # small first: then cheap
        behind: Image.Image = Image.new("RGBA", area.size, (*self.background_colors[1].rgb, 255))
        return HalfcellImage(Image.alpha_composite(behind, area), width=cols, height=rows)  # half cells can't be transparent: what's behind shows

    def _frames(self: Self, box: tuple[int, int, int, int], size: tuple[int, int]) -> Iterator[tuple[Image.Image, int]]:
        """
            Thread: the frames for kitty, cut to the visible area and resized, each with how long it stays (ms).
            A still image is one frame. As with the half cells a frame stays at least 1/GIF_FPS: the shorter ones
            are skipped and their time goes to the frame before.

            Args:
                @box: tuple[int, int, int, int] -> The visible area, in pixels of the original image
                @size: tuple[int, int] -> The size to send, in pixels
            Return:
                Iterator[tuple[Image.Image, int]] -> The frames and their duration
        """
        if not self.animation:
            yield self.image.crop(box).convert("RGBA").resize(size), 0
            return
        kept: tuple[Image.Image, int] | None = None
        try:
            with Image.open(self.path) as gif:  # its own copy: a zoom can start another send while this one still reads
                for frame in ImageSequence.Iterator(gif):
                    duration: int = max(frame.info.get("duration", 100), 10)  # 0 ms in some GIFs
                    if kept and kept[1] < 1000 / GIF_FPS:
                        kept = (kept[0], kept[1] + duration)
                        continue
                    if kept:
                        yield kept
                    kept = (frame.crop(box).convert("RGBA").resize(size), duration)
        except Exception:  # a broken frame (file cut or damaged), or the cache emptied meanwhile: the GIF ends at the last good one
            pass
        if kept:
            yield kept

    @work(thread=True, exclusive=True, group="kitty")
    def _sendKitty(self: Self, app: App, key: tuple, box: tuple[int, int, int, int], size: tuple[int, int],
                   cols: int, rows: int) -> None:
        """
            Thread: sends the visible area to kitty with its place, cols × rows cells; a GIF frame by frame, and kitty
            animates it by itself (it starts with the first frames while the others are still being sent).
            As soon as the first frame is there, _showKitty puts its cells in the widget.

            Args:
                @app: App -> The app (from a thread the widget can't find it any more once it's closed)
                @key: tuple -> The view being sent: to recognise it when it arrives
                @box: tuple[int, int, int, int] -> The visible area, in pixels of the original image
                @size: tuple[int, int] -> The size to send, in pixels
                @cols: int -> Width of the image, in cells
                @rows: int -> Height of the image, in cells
        """
        worker = get_current_worker()
        imageId: int = next(TGPImage._image_id_counter)  # shortcut: textual-image's private counter (never the ID of a thumbnail), own counter if it changes
        for index, (frame, gap) in enumerate(self._frames(box, size)):
            if worker.is_cancelled:  # zoomed / moved again, or closed: this one won't be seen
                kittyCommand(a="d", d="I", i=imageId)
                return
            if index:
                kittySend(frame, a="f", i=imageId, z=gap, X=1)  # whole frames: each one replaces the one before
                continue
            kittySend(frame, a="t", i=imageId)
            kittyCommand(a="p", U=1, i=imageId, c=cols, r=rows)  # its place: the cells drawn by kittyCells
            if self.animation:
                kittyCommand(a="a", i=imageId, r=1, z=gap)  # the first frame has no duration of its own
                kittyCommand(a="a", i=imageId, s=1 if self.paused else 2, v=1)  # 2: at the last frame it waits for the next
            app.call_from_thread(self._showKitty, imageId, key, cols, rows)
        if self.animation:
            kittyCommand(a="a", i=imageId, s=1 if self.paused else 3, v=1)  # all there: 3 loops for ever

    def _showKitty(self: Self, imageId: int, key: tuple, cols: int, rows: int) -> None:
        """
            The first frame of an image is in kitty: its cells take the place of the old ones.

            Args:
                @imageId: int -> The image
                @key: tuple -> The view it shows (old, if it changed meanwhile)
                @cols: int -> Width, in cells
                @rows: int -> Height, in cells
        """
        if not self.is_attached or key != self.kittyKey:  # closed, or zoomed / moved again meanwhile
            kittyCommand(a="d", d="I", i=imageId)
            return
        if self.previousId:  # the one before the image just replaced: its cells are surely gone from the screen
            kittyCommand(a="d", d="I", i=self.previousId)
        self.previousId, self.kittyId = self.kittyId, imageId
        self.kittyCells = kittyCells(imageId, cols, rows)
        self.refresh()
