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
    """

    def __init__(self: Self, comment: Comment, byParent: ByParent) -> None:
        """
            Initialise the comment and, inside it, its replies.

            Args:
                @comment: Comment -> The comment (PRAW)
                @byParent: ByParent -> All the replies, grouped by parent
        """
        super().__init__(Static(Markdown(comment.body), classes="body"), *_build(byParent[comment.fullname], byParent))
        self.comment: Comment = comment  # L'oggetto PRAW resta qui: servirà per votare, rispondere, ecc.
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
        return True

    def _items(self: Self) -> list[Widget]:
        """
            Visible comments and "load more" lines, in reading order: the ones inside a closed comment don't count.

            Return:
                list[Widget] -> The items the cursor can stop on
        """
        return [item for item in self.query("CommentTree, MoreLine")
                if not any(ancestor.has_class("-collapsed") for ancestor in item.ancestors)]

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
