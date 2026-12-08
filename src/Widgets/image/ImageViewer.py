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


from typing import Self, Final
from os import stat
from os.path import getsize

from textual.app import App, ComposeResult, RenderResult
from textual.strip import Strip
from textual.widget import Widget, Size
from textual.events import MouseMove
from textual.geometry import Size
from textual.scroll_view import ScrollView
from textual.timer import Timer
from textual import log

from PIL import Image
from rich_pixels import Pixels


GIF_FPS: Final[int] = 12  # at most this many GIF frames per second: the faster ones are skipped, the speed stays right


class ImageInfo:
    """
        A simple Class to save Information about an Image
    """
    def __init__(self: Self,
                 name: str = "name.bmp",
                 date: float = 0,
                 type: str = 'bmp',
                 width: int = 0,
                 height: int = 0,
                 size: float = 0,
                 colors: int = 2,
                 data: Image = None):
        """
            Initialize the Class.

            Args:
                @name: The File Name
                @date: The Date of creation expressed in UNIX time
                @type: Image type
                @width: Image width
                @height: Image height
                @size: Image size (in Byte)
                @colors: Number of Colors
                @data: Image data
        """
        self.name: str = name
        self.date: float = date
        self.type: str = type
        self.width: int = width
        self.height: int = height
        self.size: float = size
        self.colors: int = colors
        self.data: Image = data


class ImageViewer(ScrollView):
    """
        This is A Widget to display an image with Textual & Rich Pixels
    """

    DEFAULT_CSS: Final[str] = (lambda f: f.read())(open("src/Widgets/image/ImageViewer.tcss"))

    can_focus = False  # the keys arrive from the MediaViewer around it: one Tab stop for the image

    ZOOM_STEP: Final[float] = 1.25  # +25% for every + (or mouse wheel)
    MAX_ZOOM: Final[float] = 8.0    # 800%
    MAX_LEVEL: Final[int] = 10      # 1.25 ** 10 > 8: the last step stops exactly at 800%
    PAN_STEP: Final[float] = 0.1    # every arrow moves 10% of the visible area

    def __init__(self: Self, 
                 path: str = "", 
                 name: str | None = None,
                 id: str | None = None,
                 classes: str | None = None) -> None:

        """
        Initialise the image viewer widget.

        Args:
            @path: The Image Path needed to be shown.
            @name: The name of the header widget.
            @id: The ID of the header widget in the DOM.
            @classes: The CSS classes of the header widget.
        """

        super().__init__(name=name, id=id, classes=classes)

        # Setting up some varaiables
        self.path: str = path

        self.width: int = 80               # Some Default values
        self.height: int = 60              #
        self.mouseX: int | None = 0        #
        self.mouseY: int | None = 0        #

        self.iwidth: int = self.width           # Image width
        self.iheight: int = self.height         # Image height
        self.zoomLevel: int = 0                 # 0 = 100% (the whole image fits the widget)
        self.center: tuple[float, float] = (0, 0)   # Center of the visible area, in pixels of the original image

        # Acquire Image info
        self.imageInfo: ImageInfo = self.acquire()

        self.iheight: int = self.imageInfo.height   # Image height
        self.iwidth: int = self.imageInfo.width     # Image width
        self.center = (self.iwidth / 2, self.iheight / 2)

        # GIF: the file stays open and the frames are read one at a time while it plays (all of them could be hundreds of MB)
        self.animation: Image.Image | None = Image.open(self.path)
        if not getattr(self.animation, "is_animated", False):
            self.animation.close()
            self.animation = None
        self.paused: bool = False
        self.timer: Timer | None = None

    def on_mount(self: Self) -> None:
        """
            Starts the animation, if the image is an animated GIF.
        """
        if self.animation:
            self._schedule(self.animation.info.get("duration", 100) / 1000)

    def on_unmount(self: Self) -> None:
        """
            Closes the GIF file.
        """
        if self.animation:
            self.animation.close()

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
            except EOFError:
                self.animation.seek(0)
            elapsed += max(self.animation.info.get("duration", 100), 10) / 1000  # 0 ms in some GIFs: never stop here
        self.imageInfo.data = self.animation.convert("RGBA")
        self.refresh()
        self._schedule(elapsed)

    def togglePause(self: Self) -> None:
        """
            Space: pauses / plays the GIF.
        """
        self.paused = not self.paused
        if self.paused:
            self.timer.stop()
        else:
            self._schedule(0)

        self.virtualSize: Size = Size(self.iwidth, self.iheight)   # Virtual Size
        

    def resize(self: Self, width: int, height: int) -> None:
        """
        Resize the Widget with the appropriate width & height

        Args:
            @width: The width of the terminal
            @height: The height of the terminal
        
        ! This only resize the widget, doesn't zoom the image. For it there is the _on_scroll() methods
        +
        ! In this case it will (for simplicity) based of the position of the Widget for PyReddit (left)
        """
        self.width: int = int(width/3 * 2)
        self.height: int = height - 5

    def _on_mouse_scroll_up(self: Self, event: MouseMove) -> None:
        """
            Mouse wheel up: zoom in.

            Args:
                @event: MouseMove -> Textual's mouse event
        """
        
        log(f"ImageViewer()._on_mouse_scroll_up() >>> Debug! X: {self.mouseX} || Y: {self.mouseY}")

        self.zoomBy(1)

    def _on_mouse_scroll_down(self: Self, event: MouseMove) -> None:
        """
            Mouse wheel down: zoom out.

            Args:
                @event: MouseMove -> Textual's mouse event
        """

        log(f"ImageViewer()._on_mouse_scroll_down() >>> Debug! X: {self.mouseX} || Y: {self.mouseY}")

        self.zoomBy(-1)
    
    def on_mouse_move(self: Self, event: MouseMove) -> None:
        """
            Saves the mouse position relative to the widget.

            Args:
                @event: MouseMove -> Textual's mouse event
        """
        self.mouseX: int = event.x
        self.mouseY: int = event.y
        
    def acquire(self: Self) -> ImageInfo:
        """
            Opens the image and reads its info.

            Return:
                ImageInfo -> Name, date, type, size and pixels of the image
        """

        try:
            info: ImageInfo = ImageInfo()
            modeToBpp: dict[str: int] = {
                "1": 1,
                "L": 8,
                "P": 8,
                "RGB": 24,
                "RGBA": 32,
                "CMYK": 32,
                "YCbCr": 24,
                "LAB": 24,
                "HSV": 24,
                "I": 32,
                "F": 32
            }
            with Image.open(self.path) as image:
                info.name: str = self.path
                info.date: float = stat(info.name).st_atime
                info.type: str = self.path.split('.')[-1]
                info.width: int = image.width
                info.height: int = image.height
                info.size: int = getsize(self.path)
                info.colors: int = modeToBpp.get(image.mode, 24)
                info.data: bytes = image.copy()

            return info

        except IOError:
            return None
        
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
        # Rich Pixels draws half cells: every terminal cell is 1 pixel wide and 2 pixels tall
        boxWidth, boxHeight = self.size.width, self.size.height * 2
        scale: float = min(boxWidth / self.iwidth, boxHeight / self.iheight) * self.zoom
        width: float = min(self.iwidth, boxWidth / scale)
        height: float = min(self.iheight, boxHeight / scale)
        x: float = min(max(self.center[0], width / 2), self.iwidth - width / 2)
        y: float = min(max(self.center[1], height / 2), self.iheight - height / 2)
        return x, y, width, height, scale

    def render(self: Self) -> Pixels | str:
        """
            Draws the visible area of the image, resized to fit the widget.

            Return:
                Pixels | str -> The image ("" while the widget has no size)
        """
        if not self.size.width or not self.size.height:  # not laid out yet
            return ""
        x, y, width, height, scale = self._view()
        area: Image = self.imageInfo.data.crop((int(x - width / 2), int(y - height / 2), int(x + width / 2), int(y + height / 2)))
        return Pixels.from_image(area, resize=(max(1, int(width * scale)), max(1, int(height * scale))))
