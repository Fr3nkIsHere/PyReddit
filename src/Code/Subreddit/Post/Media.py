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
*                       PyReddit Media Parser & Viewer Source Code                      *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""

import html
import os
import re
from typing import Self, Final
from urllib.parse import urlparse

import requests
from PIL import Image
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.events import Click
from textual.widgets import Button, Static

from Widgets.image.ImageViewer import ImageViewer
from Widgets.video.VideoPlayer import VideoPlayer, SEEK_STEP


IMAGE_EXTENSIONS: Final[tuple[str, ...]] = (".jpg", ".jpeg", ".png", ".gif", ".webp")
HEADERS: Final[dict[str, str]] = {"User-Agent": "PyReddit/0.5"}  # come verso Reddit (Login.py): imgur rifiuta python-requests (429)
OG_IMAGE: Final[re.Pattern[str]] = re.compile(r'<meta[^>]*(?:property|name)="og:image"[^>]*content="(https://[^"]+)"')
GIPHY_GIF: Final[str] = "https://media.giphy.com/media/{}/giphy.gif"  # la GIF originale di un id di GIPHY
GALLERY: Final[Binding.Group] = Binding.Group("Image", compact=True)  # nel Footer: "←→ Image"
MOVE: Final[Binding.Group] = Binding.Group("Move", compact=True)      # nel Footer: "←→↑↓ Move"
SEEK: Final[Binding.Group] = Binding.Group(f"±{SEEK_STEP} s", compact=True)  # nel Footer: "←→ ±5 s"


def videoSource(data: dict) -> str | None:
    """
        The video of a post: Reddit videos, "GIFs" uploaded as videos, external GIFs converted by Reddit
        (imgur .gifv, Redgifs...) and crossposts. HLS when there is one: it's streaming and has the audio inside
        (fallback_url is the video without audio).

        Args:
            @data: dict -> The raw data of the post (e.g. vars(submission))
        Return:
            str | None -> The URL of the video, None if the post has no video
    """
    if data.get("crosspost_parent_list"):  # un crosspost mostra il video del post originale
        data = data["crosspost_parent_list"][0]
    video: dict | None = ((data.get("secure_media") or data.get("media") or {}).get("reddit_video")
                          or (data.get("preview") or {}).get("reddit_video_preview"))
    return (video.get("hls_url") or video.get("fallback_url")) if video else None


def mediaLink(url: str) -> str | None:
    """
        The image or GIF behind a GIPHY, tenor or imgur link (posts that point there, links written in the comments).
        GIPHY and imgur have it in the address; tenor and the imgur albums only in their page: obtain reads it there.

        Args:
            @url: str -> A link
        Return:
            str | None -> What to download, None if it isn't a GIPHY / tenor / imgur image or GIF
    """
    parts = urlparse(url)
    site: re.Match[str] | None = re.search(r"(?:^|\.)(giphy|tenor|imgur)\.com$", parts.hostname or "")
    if not site:
        return None
    if parts.path.lower().endswith(IMAGE_EXTENSIONS):  # già il file: media.giphy.com/…/giphy.gif, i.imgur.com/id.png…
        return url
    if site[1] == "giphy" and (page := re.fullmatch(r"/(?:gifs|stickers|embed)/(?:[\w-]*-)?([A-Za-z0-9]+)/?", parts.path)):
        return GIPHY_GIF.format(page[1])  # l'id è l'ultimo pezzo: /gifs/titolo-id
    if site[1] == "imgur" and (page := re.fullmatch(r"/([A-Za-z0-9]{5,7})(?:\.\w+)?/?", parts.path)):
        return f"https://i.imgur.com/{page[1]}.jpeg"  # imgur dà l'originale con ogni estensione, GIF animate comprese (.gifv è una pagina)
    if site[1] == "tenor" and re.match(r"(?:/[\w-]+)?/view/", parts.path):  # anche tenor.com/it/view/…
        return url  # la GIF è scritta solo nella sua pagina: la legge obtain
    if site[1] == "imgur" and re.match(r"/(?:a|gallery)/", parts.path):
        return url  # shortcut: an album shows only its first image (the one in its page), the others need imgur's API
    return None


def mediaUrls(data: dict) -> list[str]:
    """
        The images of a post (galleries and GIFs too, GIPHY, tenor and imgur ones too), in the right order.

        Args:
            @data: dict -> The raw data of the post (e.g. vars(submission))
        Return:
            list[str] -> The URLs of the images: empty for text and video posts
    """
    if data.get("crosspost_parent_list"):  # un crosspost mostra i media del post originale
        data = data["crosspost_parent_list"][0]
    link: str | None = mediaLink(data.get("url", ""))  # GIPHY, tenor, imgur: la loro immagine o GIF
    if data.get("is_video") or (data.get("post_hint") == "rich:video" and not link):  # YouTube & co.: niente da mostrare
        return []
    if data.get("is_gallery"):
        meta: dict = data.get("media_metadata") or {}
        items: list[dict] = (data.get("gallery_data") or {}).get("items", [])
        sources: list[dict] = [meta[i["media_id"]]["s"] for i in items
                               if not i.get("is_deleted") and meta.get(i["media_id"], {}).get("status") == "valid"]
        return [s.get("u") or s["gif"] for s in sources if "u" in s or "gif" in s]  # "gif": immagini animate
    images: list[dict] = (data.get("preview") or {}).get("images", [])
    gif: dict | None = images[0].get("variants", {}).get("gif") if images else None
    if gif:  # GIF: la copia ridotta di Reddit (fino a 1080 px) pesa molto meno dell'originale e basta al terminale
        return [(gif.get("resolutions") or [gif["source"]])[-1]["url"]]
    if images and data.get("domain", "").endswith("imgur.com"):  # imgur: prima la copia di Reddit, così a imgur non si chiede niente
        return [images[0]["source"]["url"]]
    if link:  # GIPHY e tenor: la GIF animata (la copia di Reddit è ferma); imgur se Reddit non ne ha una copia
        return [link]
    if data.get("post_hint") == "image" or data.get("url", "").lower().endswith(IMAGE_EXTENSIONS):
        return [data["url"]]
    return [images[0]["source"]["url"]] if images else []  # link ad articoli ecc.: l'anteprima


def _isImage(path: str) -> bool:
    """
        Checks that a file exists and is really a readable image.

        Args:
            @path: str -> The file
        Return:
            bool -> True if it's a valid image
    """
    try:
        with Image.open(path) as image:
            image.verify()
        return True
    except Exception:  # file mancante, pagina HTML, immagine troncata...
        return False


def obtain(url: str, path: str) -> str:
    """
        Gives the image from the cache, downloading it if it's missing or not a valid image.
        From a page (tenor, imgur albums) it takes the image the page shows in its previews (og:image).

        Args:
            @url: str -> Where to download it
            @path: str -> Where it's saved in the cache
        Return:
            str -> The path of the image (with the right extension)
    """
    if _isImage(path):
        return path
    response: requests.Response = requests.get(url, timeout=20, headers=HEADERS)
    response.raise_for_status()
    page: re.Match[str] | None = (OG_IMAGE.search(response.text)
                                  if response.headers.get("Content-Type", "").startswith("text/html") else None)
    if page:  # una pagina: si scarica l'immagine che mostra nelle anteprime (solo https)
        response = requests.get(html.unescape(page[1]), timeout=20, headers=HEADERS)
        response.raise_for_status()
    if not response.headers.get("Content-Type", "").startswith("image/"):
        raise ValueError(f"not an image ({response.headers.get('Content-Type')})")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(f"{path}.part", "wb") as file:
        file.write(response.content)
    os.replace(f"{path}.part", path)  # mai un file a metà in cache, anche se l'app si chiude durante il download
    if not _isImage(path):
        raise ValueError("the downloaded file is not a valid image")
    return path


class MediaViewer(Vertical):
    """
        The media of a post: images one at a time (◀ ▶ or ← → for a gallery), GIFs or a video.
        With the image zoomed (+) the arrows move it, at 100% they change image (like on the phone).
        If the post is NSFW or spoiler the media stays hidden (and isn't downloaded) until Enter, a click or t.
        Without media (text posts) the box isn't shown.
    """

    DEFAULT_CSS: Final[str] = """
    MediaViewer {
        height: 100%;
    }

    MediaViewer > .bar {
        height: 1;
        align-horizontal: center;
    }

    MediaViewer > .bar > #counter {
        width: auto;
        padding: 0 1;
    }

    MediaViewer > ImageViewer {
        width: 100%;
        height: 1fr;
    }

    MediaViewer > .message {
        width: 100%;
        height: 1fr;
        content-align: center middle;
    }
    """

    # Stessi tasti per due cose: check_action tiene attiva solo quella giusta (e il Footer mostra quella)
    BINDINGS = [
        Binding("left", "step(-1)", "Previous image", group=GALLERY),
        Binding("right", "step(1)", "Next image", group=GALLERY),
        Binding("left", "pan(-1, 0)", "Move left", group=MOVE),
        Binding("right", "pan(1, 0)", "Move right", group=MOVE),
        Binding("up", "pan(0, -1)", "Move up", group=MOVE),
        Binding("down", "pan(0, 1)", "Move down", group=MOVE),
        Binding("enter", "reveal", "Show"),
        Binding("space", "pause", "Pause/Play"),
        Binding("t", "nsfwToggle", "Toggle NSFW"),
        Binding("left", f"seek({-SEEK_STEP})", "Back", group=SEEK),
        Binding("right", f"seek({SEEK_STEP})", "Forward", group=SEEK),
    ]

    can_focus = True

    def __init__(self: Self, urls: list[str], postId: str, hidden: bool, video: str | None = None, id: str | None = None) -> None:
        """
            Initialise the media viewer.

            Args:
                @urls: list[str] -> The URLs of the images (empty for a video)
                @postId: str -> The ID of the post: the name of the images in the cache
                @hidden: bool -> NSFW / spoiler: hidden until shown
                @video: str | None -> The URL of the video, if the post has one
                @id: str | None -> The ID of the widget in the DOM
        """
        super().__init__(id=id)
        self.urls: list[str] = urls
        self.video: str | None = video  # un post ha immagini oppure un video
        self.postId: str = postId
        self.hidden: bool = hidden
        self.index: int = 0
        self.sensitive: bool = hidden

    def compose(self: Self) -> ComposeResult:
        """
            The gallery bar (◀ 1/3 ▶) and the message line; the image / video is mounted when it's ready.

            Return:
                ComposeResult -> The widgets
        """
        with Horizontal(classes="bar"):
            yield Button("◀", id="previous", compact=True)
            yield Static(id="counter")
            yield Button("▶", id="next", compact=True)
        yield Static(classes="message")

    def on_mount(self: Self) -> None:
        """
            Hides what isn't needed (the bar without a gallery) and shows the first media.
        """
        self.display = bool(self.urls or self.video)
        self.query_one(".bar").display = len(self.urls) > 1
        for button in self.query(Button):  # ◀ ▶ restano per il mouse, ma fuori dal giro del Tab
            button.can_focus = False
        self._showCurrent()

    def check_action(self: Self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """
            Which keys are active (and shown in the Footer): the arrows change meaning with zoom, gallery and video.

            Args:
                @action: str -> The action of the key
                @parameters: tuple[object, ...] -> Its parameters
            Return:
                bool | None -> True active, False hidden
        """
        zoomed: bool = any(image.zoomLevel for image in self.query(ImageViewer))
        if action == "step":
            return len(self.urls) > 1 and not self.hidden and not zoomed
        if action == "pan":
            return zoomed
        if action == "pause":  # GIF e video
            return any(image.animation for image in self.query(ImageViewer)) or bool(self.query(VideoPlayer))
        if action == "seek":
            return bool(self.query(VideoPlayer))
        if action == "reveal":
            return self.hidden
        if action == "nsfwToggle":
            return self.sensitive
        return True

    def _showCurrent(self: Self) -> None:
        """
            Shows the current media: the NSFW / spoiler message, the video player or the image (downloaded in a thread).
        """
        if not self.urls and not self.video:
            return
        if self.urls:
            self.query_one("#counter", Static).update(f"{self.index + 1}/{len(self.urls)}")
        if self.hidden:
            self._message("NSFW / spoiler: click or press Enter to show")
        elif self.video:  # il lettore si arrangia da solo: streaming, audio, messaggi
            self.query_one(".message").display = False
            self.mount(VideoPlayer(self.video, muted=self.sensitive))
        else:
            self._message("Loading…")
            self._load(self.index)
        self.refresh_bindings()

    def _message(self: Self, text: str) -> None:
        """
            Removes image and video and shows a message in their place.

            Args:
                @text: str -> The message
        """
        self.query(ImageViewer).remove()
        self.query(VideoPlayer).remove()
        message: Static = self.query_one(".message", Static)
        message.update(text)
        message.display = True

    @work(thread=True, exclusive=True)
    def _load(self: Self, index: int) -> None:
        """
            Thread: downloads the image, so the screen opens at once and the image arrives when it's ready.

            Args:
                @index: int -> Which image of the gallery
        """
        # La prima immagine ha il nome di sempre, così la cache già scaricata resta valida
        path: str = f"cache/{self.postId}.jpg" if index == 0 else f"cache/{self.postId}_{index}.jpg"
        try:
            path = obtain(self.urls[index], path)
        except Exception as error:  # rete, file che non è un'immagine...: si avvisa e l'app continua
            self.app.call_from_thread(self._failed, index, error)
            return
        self.app.call_from_thread(self._showImage, index, path)

    def _current(self: Self, index: int) -> bool:
        """
            Is a download still useful? Meanwhile the user may have moved to another image or closed the post.

            Args:
                @index: int -> The image that was downloaded
            Return:
                bool -> True if it's still the one to show
        """
        return index == self.index and self.is_attached

    def _failed(self: Self, index: int, error: Exception) -> None:
        """
            The download failed: shows why (if that image is still the current one).

            Args:
                @index: int -> The image that failed
                @error: Exception -> What went wrong
        """
        if self._current(index):
            self._message(f"Image unavailable: {error}")

    def _showImage(self: Self, index: int, path: str) -> None:
        """
            The download is over: shows the image (if it's still the current one).

            Args:
                @index: int -> The downloaded image
                @path: str -> Its file
        """
        if self._current(index):
            self.query_one(".message").display = False
            self.query(ImageViewer).remove()
            self.mount(ImageViewer(path=path))
            self.refresh_bindings()  # immagine nuova = zoom al 100%: le frecce tornano a cambiare immagine

    def action_step(self: Self, step: int) -> None:
        """
            ← →: previous / next image of the gallery (it goes round).

            Args:
                @step: int -> -1 previous, +1 next
        """
        if len(self.urls) > 1 and not self.hidden:
            self.index = (self.index + step) % len(self.urls)
            self._showCurrent()

    def action_pan(self: Self, dx: int, dy: int) -> None:
        """
            Arrows on a zoomed image: moves the visible area.

            Args:
                @dx: int -> -1 left, +1 right
                @dy: int -> -1 up, +1 down
        """
        for image in self.query(ImageViewer):
            image.pan(dx, dy)

    def action_pause(self: Self) -> None:
        """
            Space: pauses / plays the GIF or the video.
        """
        for image in self.query(ImageViewer):
            image.togglePause()
        for player in self.query(VideoPlayer):
            player.togglePause()

    def action_seek(self: Self, seconds: int) -> None:
        """
            ← → on a video: goes back / forward.

            Args:
                @seconds: int -> How much: negative goes back
        """
        for player in self.query(VideoPlayer):
            player.seek(seconds)

    def action_reveal(self: Self) -> None:
        """
            Enter or click: shows the hidden NSFW / spoiler media.
        """
        self.hidden = False
        self._showCurrent()
    
    def action_nsfwToggle(self: Self) -> None:
        """
            t: hides / shows again the NSFW / spoiler media.
        """
        self.hidden = not self.hidden
        self._showCurrent()

    def on_button_pressed(self: Self, event: Button.Pressed) -> None:
        """
            ◀ ▶ with the mouse: previous / next image.

            Args:
                @event: Button.Pressed -> Which button
        """
        event.stop()
        self.action_step(-1 if event.button.id == "previous" else 1)

    def on_click(self: Self, event: Click) -> None:
        """
            A click on the hidden media shows it.

            Args:
                @event: Click -> Textual's click event
        """
        if self.hidden:
            self.action_reveal()
