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
*                     PyReddit Comment Parser & Viewer Source Code                      *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""

import asyncio
import gc
import re
from collections import defaultdict
from time import time
from typing import Self, Final

from praw.models import Comment, MoreComments
from praw.models.comment_forest import CommentForest
from rich.markdown import Markdown
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.events import Click
from textual.widget import Widget
from textual.widgets import Static

from Code.Subreddit.Post.Media import GALLERY, GIPHY_GIF, MediaViewer, mediaLink
from Widgets.Screen import PyRedditScreen


type Item = Comment | MoreComments
type ByParent = defaultdict[str, list[Item]]

NAVIGATE: Final[Binding.Group] = Binding.Group("Navigate", compact=True)      # nel Footer: "↑↓ Navigate"
FOLD: Final[Binding.Group] = Binding.Group("Close / Open", compact=True)     # nel Footer: "←→ Close / Open"


def _formatTime(utcTimestamp: float) -> str:
    """
        Converts a UTC timestamp to a time like '2h ago'.

        Args:
            @utcTimestamp: float -> The time (UNIX, UTC)
        Return:
            str -> How long ago
    """
    delta: float = time() - utcTimestamp
    hours: int = int(delta // 3600)
    if hours < 1:
        return f"{int(delta // 60)}m ago"
    if hours < 24:
        return f"{hours}h ago"
    return f"{hours // 24}d ago"


def _groupByParent(items: list[Item]) -> ByParent:
    """
        Groups comments and MoreComments by parent_id: so the tree can be rebuilt from a flat list.

        Args:
            @items: list[Item] -> Comments and MoreComments
        Return:
            ByParent -> parent_id -> its children, in order
    """
    byParent: ByParent = defaultdict(list)
    for item in items:
        byParent[item.parent_id].append(item)
    return byParent


def _media(comment: Comment) -> tuple[str, list[str]]:
    """
        The images and GIFs of a comment and its text without Reddit's links to them: the 🖼 line says they're there.
        Those put in the comment (in the subreddits that allow them, GIPHY too) and the GIPHY, tenor and imgur links
        written in the text, which stay in the text. The emotes of the sub are left out: little stickers in the text,
        not images to open.

        Args:
            @comment: Comment -> The comment (PRAW)
        Return:
            tuple[str, list[str]] -> The text, the URLs of the images (for the GIFs the GIF)
    """
    body: str = comment.body
    urls: list[str] = []
    for key, item in (getattr(comment, "media_metadata", None) or {}).items():  # the same format as a post's gallery
        source: dict = item.get("s") or {}
        giphy: re.Match[str] | None = re.fullmatch(r"giphy\|([A-Za-z0-9]+)(?:\|.*)?", key)  # giphy|id or giphy|id|downsized
        if giphy:  # Reddit often marks them "invalid", without address: the GIF of its id
            urls.append(GIPHY_GIF.format(giphy[1]))
        elif item.get("status") == "valid" and not key.startswith("emote|") and ("u" in source or "gif" in source):
            urls.append(source.get("u") or source["gif"])
        else:
            continue  # not ready yet (or failed), or an emote
        # In the text Reddit puts a markdown image or link to it (![gif](giphy|id)) or its bare URL (preview.redd.it/id.png?...)
        body = re.sub(rf"!?\[[^\]]*\]\([^)]*{re.escape(key)}[^)]*\)|https?://\S*{re.escape(key)}\S*", "", body)
    links: list[str | None] = [mediaLink(url.rstrip(".,;:!?*")) for url in re.findall(r"https?://[^\s)\]>]+", body)]
    return body, list(dict.fromkeys(urls + [link for link in links if link]))  # the same link twice: one image


def _build(items: list[Item], byParent: ByParent) -> list[Widget]:
    """
        One widget per item: CommentTree for the comments, MoreLine for the "load more comments".

        Args:
            @items: list[Item] -> Comments and MoreComments of the same level
            @byParent: ByParent -> All the replies, grouped by parent (see _groupByParent)
        Return:
            list[Widget] -> The widgets, in order
    """
    return [MoreLine(item) if isinstance(item, MoreComments) else CommentTree(item, byParent) for item in items]


class CommentTree(Vertical):
    """
        A comment with its replies in a single container: the header is the title of the top border,
        the vertical line is the left border, inside there are the text and the replies (nested the same way).
        Fewer widgets per comment = much faster opening of big threads.
    """

    DEFAULT_CSS: Final[str] = """
    CommentTree {
        height: auto;
        border-top: blank;
        border-title-align: left;
        border-left: solid $panel-lighten-2;
        padding-left: 1;
    }

    CommentTree:hover {
        border-left: solid $accent;
    }

    CommentTree.-collapsed > * {
        display: none;
    }
    CommentTree > MediaViewer {
        height: 12;  /* the images under the text: small, one at a time */
    }
    """

    def __init__(self: Self, comment: Comment, byParent: ByParent) -> None:
        """
            Initialise the comment and, inside it, its replies.

            Args:
                @comment: Comment -> The comment (PRAW)
                @byParent: ByParent -> All the replies, grouped by parent
        """
        body, media = _media(comment)
        super().__init__(Static(Markdown(body), classes="body"), *([MediaLine(len(media))] if media else []),
                         *_build(byParent[comment.fullname], byParent))
        self.comment: Comment = comment  # L'oggetto PRAW resta qui: servirà per votare, rispondere, ecc.
        self.media: list[str] = media    # its images and GIFs: Enter (or a click on the 🖼 line) shows them under the text
        self.viewer: MediaViewer | None = None  # the images under the text, while they're shown
        self.border_title = self._headerText()

    def _headerText(self: Self) -> Text:
        """
            The header, like '▼ alice · ⬆ 42 · 1h ago'; when closed it also says how many replies it hides.

            Return:
                Text -> The header
        """
        collapsed: bool = self.has_class("-collapsed")
        score: str = "–" if self.comment.score_hidden else str(self.comment.score)
        info: str = f" · ⬆ {score} · {_formatTime(self.comment.created_utc)}"
        if collapsed:
            hidden: int = len(self.query(CommentTree))
            if hidden:
                info += f" · {hidden} {'reply' if hidden == 1 else 'replies'}"
        return Text.assemble(
            ("▶ " if collapsed else "▼ ", "bold cyan"),
            (str(self.comment.author) if self.comment.author else "[deleted]", "bold"),
            (info, "dim"),
        )

    def on_click(self: Self, event: Click) -> None:
        # Solo sui bordi (intestazione o linea verticale): un click nel testo non deve chiudere il commento
        """
            A click on the header closes / opens the comment.

            Args:
                @event: Click -> Textual's click event
        """
        if event.widget is self:
            event.stop()
            self.setCollapsed(not self.has_class("-collapsed"))

    def setCollapsed(self: Self, collapsed: bool) -> None:
        """
            Closes / opens the comment (click or ← →) and updates the header.

            Args:
                @collapsed: bool -> True to close
        """
        self.set_class(collapsed, "-collapsed")
        self.border_title = self._headerText()

    def showMedia(self: Self, show: bool) -> None:
        """
            Enter (or a click on the 🖼 line): shows / hides the comment's images under its text, small and one at a time.
            The keys stay to the comments: n / b change image, f opens them full screen.

            Args:
                @show: bool -> True to show them, False to hide them
        """
        if show and self.viewer is None:
            self.viewer = MediaViewer(self.media, f"comment_{self.comment.id}", hidden=False)  # opened on purpose: NSFW not hidden
            self.viewer.can_focus = False  # one Tab stop for all the comments: its keys come from CommentViewer
            self.mount(self.viewer, after=self.query_one(MediaLine))
        elif not show and self.viewer is not None:
            self.viewer.remove()
            self.viewer = None
        self.query_one(MediaLine).shown(self.viewer is not None)
        self.refresh_bindings()  # in the Footer: Show / Hide images, and b n with more than one

    def fullScreen(self: Self) -> None:
        """
            f: the comment's images full screen, with zoom, from the one under the text: Esc comes back here.
        """
        self.app.push_screen(CommentMedia(self.media, self.comment, self.viewer.index if self.viewer else 0))


class MediaLine(Static):
    """
        The "🖼 2 images" line of a comment with images or GIFs: Enter (or a click) shows / hides them under the text.
    """

    DEFAULT_CSS: Final[str] = """
    MediaLine {
        color: $accent;
    }
    MediaLine:hover {
        text-style: underline;
    }
    """

    def __init__(self: Self, count: int) -> None:
        """
            Initialise the line.

            Args:
                @count: int -> How many images and GIFs the comment has
        """
        super().__init__()
        self.count: int = count
        self.shown(False)

    def shown(self: Self, shown: bool) -> None:
        """
            Writes the line: how many images, and what Enter does now.

            Args:
                @shown: bool -> True if the images are shown under the text
        """
        self.update(f"🖼 {self.count} {'image' if self.count == 1 else 'images'} · Enter to {'hide' if shown else 'show'}")

    def on_click(self: Self, event: Click) -> None:
        """
            A click shows / hides the images (and doesn't close the comment).

            Args:
                @event: Click -> Textual's click event
        """
        event.stop()
        tree: CommentTree = self.query_ancestor(CommentTree)
        tree.showMedia(tree.viewer is None)


class CommentMedia(PyRedditScreen):
    """
        The images and GIFs of a comment, full screen, with the same viewer as the posts:
        ← → between them, zoom, GIFs animated (f on the comment). Esc goes back to the comments.
    """

    BINDINGS = [Binding("escape", "app.pop_screen", "Close")]

    def __init__(self: Self, urls: list[str], comment: Comment, start: int = 0) -> None:
        """
            Initialise the screen.

            Args:
                @urls: list[str] -> The URLs of the images and GIFs
                @comment: Comment -> Their comment (PRAW)
                @start: int -> The image to start from (the one shown under the comment)
        """
        super().__init__()
        self.urls: list[str] = urls
        self.commentId: str = comment.id
        self.start: int = start
        self.sub_title: str = f" u/{comment.author or '[deleted]'}: {len(urls)} {'image' if len(urls) == 1 else 'images'}"

    def compose(self: Self) -> ComposeResult:
        """
            Header, Footer and the viewer (the cache names start with comment_: never the same as a post's).

            Return:
                ComposeResult -> The widgets
        """
        yield from super().compose()
        viewer: MediaViewer = MediaViewer(self.urls, f"comment_{self.commentId}", hidden=False)  # opened on purpose: NSFW not hidden
        viewer.index = self.start
        yield viewer

    def on_mount(self: Self) -> None:
        """
            The keys go to the viewer.
        """
        self.query_one(MediaViewer).focus()


class MoreLine(Static):
    """
        The "load more comments" line: it downloads the hidden comments and takes their place.
    """

    DEFAULT_CSS: Final[str] = """
    MoreLine {
        color: $accent;
    }

    MoreLine:hover {
        text-style: underline;
    }
    """

    def __init__(self: Self, more: MoreComments) -> None:
        # count == 0 è il "continue this thread" di Reddit: il thread va oltre la profondità massima
        """
            Initialise the line.

            Args:
                @more: MoreComments -> The hidden comments (PRAW)
        """
        super().__init__(f"+ load {more.count} more comments" if more.count else "continue this thread →")
        self.more: MoreComments = more

    def on_click(self: Self, event: Click) -> None:
        """
            A click starts the download.

            Args:
                @event: Click -> Textual's click event
        """
        event.stop()
        self.start()

    def start(self: Self) -> None:
        """
            Click or Enter: starts the download (once).
        """
        if not self.loading:  # evita due download se si clicca due volte
            self.loading = True
            self.load()

    @work(thread=True)
    def load(self: Self) -> None:
        """
            Thread: downloads the hidden comments, so the interface doesn't freeze during the request.
        """
        try:
            result: CommentForest | list[Item] = self.more.comments()
        except Exception as error:  # rete, permessi, ecc.: si avvisa e la riga resta per riprovare
            self.app.call_from_thread(self._failed, error)
            return
        self.app.call_from_thread(self._show, result)

    def _failed(self: Self, error: Exception) -> None:
        """
            The download failed: a notification says why, and the line stays to try again.

            Args:
                @error: Exception -> What went wrong
        """
        self.loading = False
        self.notify(f"Could not load comments: {error}", severity="error")

    def _show(self: Self, result: CommentForest | list[Item]) -> None:
        """
            The comments arrived: mounts them in place of the line and moves the cursor to the first one.

            Args:
                @result: CommentForest | list[Item] -> The downloaded comments
        """
        if not self.is_attached:  # il post è stato chiuso mentre si scaricava: non c'è più dove mostrarli
            return
        # Reddit dà una lista piatta (un CommentForest per "continue this thread"): si ricostruisce l'albero
        items: list[Item] = result.list() if isinstance(result, CommentForest) else result
        byParent: ByParent = _groupByParent(items)
        widgets: list[Widget] = _build(byParent[self.more.parent_id], byParent)
        self.parent.mount_all(widgets, before=self)
        if widgets and self.has_class("-selected"):  # il cursore era qui: passa al primo commento arrivato
            self.query_ancestor(CommentViewer).select(widgets[0])
        self.remove()


class CommentViewer(VerticalScroll):
    """
        Scrollable widget with all the comments of a post.
        It's a single Tab stop: inside there is a cursor (the selected comment) that moves with the keyboard.
    """

    DEFAULT_CSS: Final[str] = """
    CommentViewer:focus CommentTree.-selected {
        border-left: thick $accent;
        border-title-style: bold reverse;
    }

    CommentViewer:focus MoreLine.-selected {
        text-style: bold reverse;
    }
    """

    # Sostituiscono ↑ ↓ di VerticalScroll; PgUp / PgDn / Home / End scorrono come prima
    BINDINGS = [
        Binding("up", "move(-1)", "Previous comment", group=NAVIGATE),
        Binding("down", "move(1)", "Next comment", group=NAVIGATE),
        Binding("left", "close", "Close / go to parent", group=FOLD),
        Binding("right", "open", "Open", group=FOLD),
        Binding("enter", "load", "Load more"),
        Binding("enter", "media(True)", "Show images"),  # same key: check_action keeps only the right one (and the Footer shows it)
        Binding("enter", "media(False)", "Hide images"),
        Binding("b", "image(-1)", "Previous image", group=GALLERY),
        Binding("n", "image(1)", "Next image", group=GALLERY),
        Binding("f", "fullScreen", "Full screen"),
        Binding("a", "screen.reply", "Reply"),  # la casella per scrivere è della schermata del post
    ]

    FIRST_BATCH: Final[int] = 10  # bastano a riempire lo schermo, così si vedono subito
    BATCH: Final[int] = 50        # i successivi a blocchi più grandi: ogni blocco ricalcola il layout di tutto

    def __init__(self: Self, commentRoot: CommentForest | None = None, id: str | None = None, classes: str | None = None) -> None:
        """
            Initialise the comment viewer.

            Args:
                @commentRoot: CommentForest | None -> The comments of the post (None: "No comments yet")
                @id: str | None -> The ID of the widget in the DOM
                @classes: str | None -> The CSS classes of the widget
        """
        super().__init__(id=id, classes=classes)
        self.commentRoot: CommentForest | None = commentRoot
        self.selected: Widget | None = None  # CommentTree o MoreLine sotto il cursore

    def compose(self: Self) -> ComposeResult:
        """
            Only the "No comments yet" line, if there are none: the comments are mounted by _load.

            Return:
                ComposeResult -> The widgets
        """
        if not self.commentRoot:
            yield Static("No comments yet")

    def on_mount(self: Self) -> None:
        """
            Starts loading the comments.
        """
        if self.commentRoot:
            self._load()

    @work(exclusive=True)
    async def _load(self: Self) -> None:
        """
            Mounts the comments in batches, letting each one be drawn: the interface stays responsive while loading.
            At the end it freezes the garbage collector on them (gc.freeze), so the video doesn't stutter.
        """
        roots: list[Item] = list(self.commentRoot)
        byParent: ByParent = _groupByParent(self.commentRoot.list())
        first: int = self.FIRST_BATCH
        for batch in [roots[:first]] + [roots[i:i + self.BATCH] for i in range(first, len(roots), self.BATCH)]:
            await self.mount_all(_build(batch, byParent))
            if self.selected is None and self.has_focus:  # focus arrivato prima dei commenti: cursore sul primo
                self.action_move(0)
            drawn: asyncio.Event = asyncio.Event()
            self.call_after_refresh(drawn.set)  # senza questa attesa Textual disegna solo alla fine di tutto
            await drawn.wait()
        # Il garbage collector ricontrolla ogni oggetto vivo: con migliaia di widget dei commenti ci mette 50-100 ms
        # e il video si ferma. gc.freeze() gli fa ignorare quelli che ci sono adesso (on_unmount li rimette)
        gc.freeze()

    def on_unmount(self: Self) -> None:
        """
            The post closes: unfreezes the garbage collector, so its objects can be freed.
        """
        gc.unfreeze()  # il post si chiude: i suoi oggetti tornano normali e possono essere liberati

    def on_focus(self: Self) -> None:
        """
            Arriving with Tab the cursor starts from the first comment.
        """
        if self.selected is None or not self.selected.is_attached:
            self.action_move(0)  # arrivando col Tab il cursore parte dal primo commento

    def check_action(self: Self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """
            Which keys are active: Enter only on a "load more" line.

            Args:
                @action: str -> The action of the key
                @parameters: tuple[object, ...] -> Its parameters
            Return:
                bool | None -> True active, False hidden
        """
        if action == "load":
            return isinstance(self.selected, MoreLine)
        tree: CommentTree | None = self.selected if isinstance(self.selected, CommentTree) and self.selected.media else None
        if action == "media":  # (True,): Show images, (False,): Hide images
            return tree is not None and (tree.viewer is None) == parameters[0]
        if action == "image":
            return tree is not None and tree.viewer is not None and len(tree.media) > 1
        if action == "fullScreen":
            return tree is not None
        return True

    def _items(self: Self) -> list[Widget]:
        """
            Visible comments and "load more" lines, in reading order: the ones inside a closed comment don't count.
            One walk that doesn't go into the closed comments: 1 ms per ↑ ↓ with 1500 comments (searching all of them
            and checking the parents of each took 40).

            Return:
                list[Widget] -> The items the cursor can stop on
        """
        items: list[Widget] = []
        def visit(widget: Widget) -> None:
            for child in widget.children:
                if isinstance(child, (CommentTree, MoreLine)):
                    items.append(child)
                    if isinstance(child, CommentTree) and not child.has_class("-collapsed"):
                        visit(child)
        visit(self)
        return items

    def select(self: Self, item: Widget) -> None:
        """
            Moves the cursor (the highlight) to an item and scrolls to it.

            Args:
                @item: Widget -> The comment or "load more" line
        """
        if self.selected is not None:
            self.selected.remove_class("-selected")
        self.selected = item.add_class("-selected")
        # Dopo il refresh: un "load more" appena caricato non ha ancora una posizione sullo schermo
        self.call_after_refresh(self.scroll_to_widget, item, animate=False)
        self.refresh_bindings()  # "Load more" compare nel Footer solo sopra una riga "load more"

    def action_move(self: Self, step: int) -> None:
        """
            ↑ ↓: previous / next comment.

            Args:
                @step: int -> -1 up, +1 down
        """
        items: list[Widget] = self._items()
        if not items:
            return
        index: int = items.index(self.selected) + step if self.selected in items else 0
        self.select(items[max(0, min(index, len(items) - 1))])

    def action_close(self: Self) -> None:
        """
            ←: closes the selected comment, or goes to its parent if it's already closed.
        """
        item: Widget | None = self.selected
        if isinstance(item, CommentTree) and not item.has_class("-collapsed"):
            item.setCollapsed(True)
        elif item is not None and isinstance(item.parent, CommentTree):  # già chiuso (o "load more"): sale al genitore
            self.select(item.parent)

    def action_open(self: Self) -> None:
        """
            →: opens the selected comment.
        """
        if isinstance(self.selected, CommentTree):
            self.selected.setCollapsed(False)

    def action_load(self: Self) -> None:
        """
            Enter on "load more": downloads the hidden comments.
        """
        if isinstance(self.selected, MoreLine):
            self.selected.start()

    def action_media(self: Self, show: bool) -> None:
        """
            Enter on a comment with images or GIFs: shows / hides them under its text (scrolling to them if they're below).

            Args:
                @show: bool -> True to show them, False to hide them
        """
        if isinstance(self.selected, CommentTree) and self.selected.media:
            self.selected.showMedia(show)
            if self.selected.viewer is not None:
                self.call_after_refresh(self.scroll_to_widget, self.selected.viewer, animate=False)

    def action_image(self: Self, step: int) -> None:
        """
            n / b: next / previous of the images shown under the selected comment (they go round).

            Args:
                @step: int -> +1 next, -1 previous
        """
        if isinstance(self.selected, CommentTree) and self.selected.viewer is not None:
            self.selected.viewer.action_step(step)

    def action_fullScreen(self: Self) -> None:
        """
            f: the images of the selected comment full screen.
        """
        if isinstance(self.selected, CommentTree) and self.selected.media:
            self.selected.fullScreen()
