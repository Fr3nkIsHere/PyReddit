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
*                       PyReddit Post Parser & Viewer Source Code                       *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""

from praw.reddit import Submission, Redditor, Subreddit
from praw.models.comment_forest import CommentForest
from typing import Self, Final
from os import stat
from os.path import getsize
from urllib.parse import urlparse

from textual.app import App, ComposeResult, RenderResult
from textual.strip import Strip
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.widget import Widget
from textual.widgets import Static, Markdown, Link, Input, Button
from textual import log, work

from Widgets.Screen import PyRedditScreen
from Widgets.image.ImageViewer import ImageViewer
from Widgets.video.VideoPlayer import VideoPlayer
from Code.Subreddit.Post.Comments import CommentViewer, CommentTree
from Code.Subreddit.Post.Media import MediaViewer, mediaUrls, videoSource


ZOOM: Final[Binding.Group] = Binding.Group("Zoom", compact=True)  # + and - in the Footer as one entry
VOLUME: Final[Binding.Group] = Binding.Group("Volume", compact=True)  # on videos + and - are the volume

REDDIT_DOMAINS: Final[tuple[str, ...]] = ("reddit.com", "redd.it")  # redd.it covers i. / v. / preview.redd.it


def flairText(richtext: list[dict] | None, text: str | None) -> str | None:
    """
        A flair without its emoji (they are images of the subreddit, a terminal line can't draw them).

        Args:
            @richtext: list[dict] | None -> The flair pieces from Reddit ("e": "text" or "emoji")
            @text: str | None -> The plain flair text, used when there is no richtext
        Return:
            str | None -> Only the text, the emoji names (without the colons) if the flair is made only of emoji,
                          None without a flair
    """
    if not richtext:  # flair without the richtext version: the text as it is
        return text
    words: str = "".join(part.get("t", "") for part in richtext if part.get("e") == "text").strip()
    return words or " ".join(part["a"].strip(":") for part in richtext if part.get("e") == "emoji") or None


def externalUrl(data: dict) -> str | None:
    """
        The link of a post that points outside Reddit (articles, YouTube...).

        Args:
            @data: dict -> The raw data of the post (e.g. vars(submission))
        Return:
            str | None -> The URL; None for text, images, galleries, Reddit videos
    """
    host: str = urlparse(data.get("url", "")).hostname or ""
    if data.get("is_self") or not host or any(host == d or host.endswith(f".{d}") for d in REDDIT_DOMAINS):
        return None
    return data["url"]


class PostFetcher():
    """
        This is the Backend for the screen PostViewer used to fetch a reddit post
    """
    
    def __init__(self: Self, post: Submission):
        """
            Reads from the Reddit post everything the PostViewer shows.

            Args:
                @post: Submission -> The post (PRAW)
        """
        self.post: Submission = post
        self.post.add_fetch_param("rtj", "all")
        self.id: str = self.post.id
        self.name: str = self.post.title
        self.url: str = f"https://www.reddit.com{self.post.permalink}"
        self.video: str | None = videoSource(vars(self.post))  # streaming HLS del video, None se non c'è
        self.media: list[str] = [] if self.video else mediaUrls(vars(self.post))  # URL delle immagini: vuota per testo e video
        self.author: Redditor = self.post.author
        self.authorFlair: str | None = flairText(getattr(self.post, "author_flair_richtext", None), self.post.author_flair_text)
        self.subreddit: Subreddit = self.post.subreddit
        self.locked: bool = self.post.locked
        self.archived: bool = self.post.archived
        self.postFlair: str | None = flairText(getattr(self.post, "link_flair_richtext", None), self.post.link_flair_text)
        self.externalUrl: str | None = externalUrl(vars(self.post))
        self.description: str = self.post.selftext
        self.isSpoiler: bool = self.post.spoiler
        self.isNSFW: bool = self.post.over_18
        self.upvotes: int = self.post.score
        self.commentRoot: CommentForest = self.post.comments



class PostViewer(PyRedditScreen):
    """
        This is the Screen used to view a post.
        Tab / Shift+Tab: Image -> Title -> Flair -> Original post -> Author -> Text -> Comments (-> Image)
    """
    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("v", "fullscreen", "Full screen"),
        Binding("plus", "zoom(1)", "Zoom in", key_display="+", group=ZOOM),
        Binding("minus", "zoom(-1)", "Zoom out", key_display="-", group=ZOOM),
        Binding("plus", "volume(1)", "Volume up", key_display="+", group=VOLUME),
        Binding("minus", "volume(-1)", "Volume down", key_display="-", group=VOLUME),
        Binding("m", "mute", "Mute"),
        Binding("c", "write", "Comment"),
        Binding("r", "refresh", "Refresh"),
    ]
    CSS_PATH: Final[str] = "./PostViewer.tcss"

    def __init__(self: Self, fetcher: PostFetcher):
        """
            Initialise the post screen.

            Args:
                @fetcher: PostFetcher -> The post's data
        """
        super().__init__()
        self.fetcher: PostFetcher  = fetcher
        self.mediaViewer: MediaViewer = MediaViewer(
            self.fetcher.media, self.fetcher.id, hidden=self.fetcher.isNSFW or self.fetcher.isSpoiler,
            video=self.fetcher.video, id="image"
        )
        self.title: str = "PyReddit Alpha 0.5 "
        self.sub_title: str =  f" {self.fetcher.name} : r/{self.fetcher.subreddit.display_name}"
        self.returnFocus: Widget | None = None  # where the focus goes back after writing a comment

    def compose(self: Self) -> ComposeResult:
        """
            Media on the left; title, flair, author, text and comments on the right; the comment box at the bottom.

            Return:
                ComposeResult -> The widgets
        """
        yield from super().compose()
        yield Horizontal(
                self.mediaViewer,
                Vertical(
                    Markdown(f"# {self.fetcher.name} {'🔒' if self.fetcher.locked else '' }", id="title"),
                    Horizontal(
                        Static(f"📌 {self.fetcher.postFlair}", id="postFlair") if self.fetcher.postFlair else Static("", id="postFlair"),
                        Link("See the original Post!", url=self.fetcher.url, tooltip=self.fetcher.url),
                        Static(f"u/{self.fetcher.author} • {self.fetcher.authorFlair}" if self.fetcher.authorFlair else f"u/{self.fetcher.author}", id="authorInfo"),
                        id="info"
                    ),
                    Horizontal(
                        Static(f"⬆ {self.fetcher.upvotes} ⬇"),
                        id="data"
                    ),
                    VerticalScroll(
                        *([Link(f"🔗 {urlparse(self.fetcher.externalUrl).hostname} — {self.fetcher.externalUrl}",
                                url=self.fetcher.externalUrl, id="externalLink")] if self.fetcher.externalUrl else []),
                        Markdown(self.fetcher.description, id="descText") if self.fetcher.description else Static("", id="descText"),
                        id="desc"
                    ),
                    CommentViewer(commentRoot=self.fetcher.commentRoot, id="comments", classes="scrollable"),
                    Horizontal(
                        Input(placeholder="Create a Comment", type="text", id="commentCreate"),
                        Button("Send", id="sendButton"),
                        id="sender"
                    ),
                    id="verticalContainer"
                ),
                id="mainContainer"
        )

    def on_mount(self: Self) -> None:
        # Plain text widgets can't get the focus by default: this makes them Tab stops
        """
            Decides which sections are in the Tab order and hides the empty ones.
        """
        for widget in self.query("#title, #postFlair, #authorInfo"):
            widget.can_focus = True
        # Empty sections are hidden, so Tab skips them
        self.query_one("#postFlair").display = bool(self.fetcher.postFlair)
        self.query_one("#desc").display = bool(self.fetcher.description or self.fetcher.externalUrl)
        # Only the external link: it's the Tab stop (Enter opens the browser), the box around it isn't
        self.query_one("#desc").can_focus = bool(self.fetcher.description)

    def check_action(self: Self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """
            Which keys are active (and shown in the Footer): False hides them, None shows them disabled.

            Args:
                @action: str -> The action of the key
                @parameters: tuple[object, ...] -> Its parameters
            Return:
                bool | None -> True active, False hidden, None disabled
        """
        typing: bool = isinstance(self.focused, Input)  # + and - are written in the box (Textual hides only the letter keys)
        if action == "fullscreen":
            return bool(self.fetcher.media or self.fetcher.video)
        if action == "zoom":
            return bool(self.fetcher.media) and not typing
        if action in ("volume", "mute"):  # only once the player knows the video has audio
            return any(player.hasAudio for player in self.query(VideoPlayer)) and not typing
        if action in ("write", "reply"):
            return None if self.fetcher.locked or self.fetcher.archived else True
        return True

    def action_back(self: Self) -> None:
        """
            Esc: closes the comment box if it's open, otherwise goes back (Textual closes the full screen before this).
        """
        if self.query_one("#sender").display:
            self._closeSender()
        else:
            self.app.pop_screen()

    def action_fullscreen(self: Self) -> None:
        """
            v: the media full screen (Header and Footer stay), v again or Esc to go back.
        """
        if self.maximized:
            self.minimize()
        else:
            self.mediaViewer.focus()  # so the arrows go to the image
            self.maximize(self.mediaViewer)

    def action_zoom(self: Self, step: int) -> None:
        """
            + -: zooms the image in / out.

            Args:
                @step: int -> +1 in, -1 out
        """
        for image in self.query(ImageViewer):  # none while it's loading or hidden (NSFW / spoiler)
            image.zoomBy(step)

    def action_volume(self: Self, step: int) -> None:
        """
            + - on a video: volume up / down.

            Args:
                @step: int -> +1 up, -1 down
        """
        for player in self.query(VideoPlayer):
            player.changeVolume(step)

    def action_mute(self: Self) -> None:
        """
            m: mutes / unmutes the video.
        """
        for player in self.query(VideoPlayer):
            player.toggleMute()

    def action_write(self: Self) -> None:
        """
            c: opens the box to comment the post.
        """
        self._openSender("Comment on the post")

    def action_reply(self: Self) -> None:
        """
            a (from the comments): opens the box to reply to the selected comment.
        """
        selected: Widget | None = self.query_one(CommentViewer).selected
        if isinstance(selected, CommentTree):
            self._openSender(f"Reply to u/{selected.comment.author or '[deleted]'}")

    def _openSender(self: Self, placeholder: str) -> None:
        """
            Opens the comment box (leaving the full screen) and moves the focus there.

            Args:
                @placeholder: str -> What the empty box says ("Comment the post", "Reply to u/...")
        """
        self.minimize()  # in full screen the box would be hidden
        sender: Widget = self.query_one("#sender")
        if not sender.display:
            self.returnFocus = self.focused
        sender.display = True
        input: Input = self.query_one("#commentCreate", Input)
        input.placeholder = placeholder
        input.focus()

    def _closeSender(self: Self) -> None:
        """
            Closes the comment box and gives the focus back to where it was.
        """
        self.query_one("#commentCreate", Input).clear()
        if self.returnFocus is not None and self.returnFocus.is_attached:
            self.returnFocus.focus()
        self.query_one("#sender").display = False

    def on_input_submitted(self: Self, event: Input.Submitted) -> None:
        """
            Enter in the comment box: sends it.

            Args:
                @event: Input.Submitted -> Textual's event
        """
        self._send()

    def on_button_pressed(self: Self, event: Button.Pressed) -> None:
        """
            The Send button: sends the comment.

            Args:
                @event: Button.Pressed -> Which button
        """
        if event.button.id == "sendButton":
            self._send()

    def _send(self: Self) -> None:
        # shortcut: only the interface, nothing is sent to Reddit; upgrade when sending is implemented
        """
            Sending isn't implemented yet: only a warning, then the box closes.
        """
        self.notify("Not sent: sending comments is not implemented yet", severity="warning")
        self._closeSender()

    def action_refresh(self: Self) -> None:
        """
            r: downloads the post again.
        """
        self.notify("Refreshing…")
        self._refresh()

    @work(thread=True, exclusive=True)
    def _refresh(self: Self) -> None:
        """
            Thread: downloads the post again (the screen stays usable), then replaces this screen with a new one.
        """
        try:
            fetcher: PostFetcher = PostFetcher(self.app.redditIstance.submission(id=self.fetcher.id))
        except Exception as error:  # network, deleted post...: warn and keep the old one
            self.app.call_from_thread(self.notify, f"Could not refresh: {error}", severity="error")
            return
        self.app.call_from_thread(lambda: self.app.switch_screen(PostViewer(fetcher)))
