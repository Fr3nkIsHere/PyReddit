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
*                         PyReddit Subreddit Viewer Source Code                         *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import partial
from itertools import islice
from typing import Self, Final, Iterator
from urllib.parse import urlparse

from PIL import Image
from praw.models import Rule, Submission, Subreddit
from rich.console import Group, RenderableType
from rich.markdown import Markdown
from rich.padding import Padding
from rich.table import Table
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.timer import Timer
from textual.widgets import Button, Checkbox, Input, Label, OptionList, Select, Static, TabbedContent, TabPane, TextArea
from textual.widgets.option_list import Option
from textual_image.renderable import HalfcellImage, TGPImage

from Widgets.Screen import Popup, PyRedditScreen
from Widgets.LoadingBar import LoadingBar
from Widgets.image import CellImage
from Widgets.image.CellImage import CoverImage, cellImage
from Code.Subreddit.Post.Comments import NAVIGATE, _formatTime
from Code.Subreddit.Post.Media import IMAGE_EXTENSIONS, obtain
from Code.Subreddit.Post.Post import EMOJIS, PostFetcher, PostViewer, flairText, loadEmojis


POSTS_PER_PAGE: Final[int] = 25     # posts asked to Reddit and added at a time (Reddit sends up to 100: the first ones would wait for all)
PAGE_AHEAD: Final[int] = 5          # the next page starts downloading when the cursor is this many posts from the end
THUMB_COLS: Final[int] = 10         # thumbnail of a post, in cells: with cells twice as tall as wide about 5:3
THUMB_ROWS: Final[int] = 3
THUMB_WORKERS: Final[int] = 8       # thumbnails downloaded at the same time
WAITING: Final[str] = "\n" * (THUMB_ROWS - 1)  # the empty space of a thumbnail still downloading: the row doesn't grow later
MAX_IMAGE: Final[tuple[int, int]] = (2048, 2048)  # banner and icon made smaller (a banner can be 4000 px): fast to cut at every resize
PREFETCH_DELAY: Final[float] = 0.3  # seconds the cursor stays on a post before it downloads in the background
SUBREDDIT_NAME: Final[re.Pattern] = re.compile(r"[A-Za-z0-9_]{1,21}")  # letters, digits, _ (as Reddit wants them): never a "/" in the address
PREFETCH_KEEP: Final[int] = 5       # downloaded posts kept ready to open (the oldest are dropped)
SORTS: Final[dict[str, bool]] = {"hot": False, "new": False, "top": True, "rising": False, "controversial": True}  # True: with a period
PERIODS: Final[tuple[str, ...]] = ("hour", "day", "week", "month", "year", "all")
MUTED_FILE: str = "muted.json"      # the subreddits muted in PyReddit: not in the cache, so Clear cache doesn't touch it
FILE_TYPES: Final[dict[str, tuple[str, ...]]] = {"image": IMAGE_EXTENSIONS, "video": (".mp4", ".mov"), "gallery": IMAGE_EXTENSIONS}
SEARCH_SORTS: Final[dict[str, bool]] = {"relevance": True, "new": False, "top": True, "comments": True}  # the orders of a search
SEARCH_HINT: Final[str] = ('flair:Meme  author:name  title:word  self:yes  nsfw:no  site:imgur.com\n'
                           '"exact words"  AND  OR  NOT  ·  ↑↓ Tab: complete  Enter: search  Esc: close')
SEARCH_FILTERS: Final[dict[str, str]] = {  # Reddit's search filters, as the list under the search field proposes them
    "flair:": "posts with this flair", "author:": "posts by this user", "title:": "words in the title",
    "selftext:": "words in the text of the post", "self:": "yes: only text posts, no: only links",
    "nsfw:": "yes: only NSFW posts, no: none", "site:": "links to this site", "url:": "words in the link"}


def compactNumber(number: int) -> str:
    """
        A number as Reddit writes it: 1234 -> "1.2k", 1234567 -> "1.2M".

        Args:
            @number: int -> The number
        Return:
            str -> The short number
    """
    for limit, suffix in ((1_000_000, "M"), (1_000, "k")):
        if number >= limit:
            return f"{number / limit:.1f}".removesuffix(".0") + suffix
    return str(number)


def thumbnailUrl(data: dict) -> str | None:
    """
        The thumbnail of a post: the small image Reddit makes for it (for GIFs and videos one of their frames, for
        galleries their first image); for NSFW and spoilers the blurred copy Reddit makes of the preview (of a
        gallery, of its first image).

        Args:
            @data: dict -> The raw data of the post, as it comes in the list (e.g. vars(submission))
        Return:
            str | None -> The URL, None if the post has no image (text, links without preview...)
    """
    if not (data.get("over_18") or data.get("spoiler")):
        url: str = galleryThumbnail(data) or data.get("thumbnail") or ""
        return url if url.startswith("http") else None  # otherwise "self", "default", "image", "nsfw"...
    for post in [data, *(data.get("crosspost_parent_list") or [])]:  # a crosspost may have only the original's preview
        images: list[dict] = (post.get("preview") or {}).get("images") or []
        blurred: dict | None = images[0].get("variants", {}).get("obfuscated") if images else None
        if blurred:
            return (blurred.get("resolutions") or [blurred["source"]])[0]["url"]  # the smallest copy: it's blurred anyway
    return galleryThumbnail(data, blurred=True)  # None if there's no blurred copy: better nothing than the image


def galleryThumbnail(data: dict, blurred: bool = False) -> str | None:
    """
        The first image of a gallery (the first not deleted), as one of the small copies Reddit makes of each image:
        the smallest at least as wide as Reddit's thumbnails (140 px), not the original of some MB. blurred: the
        blurred copy Reddit makes for NSFW and spoilers (its smallest: it's blurred anyway).

        Args:
            @data: dict -> The raw data of the post (vars(submission)): a crosspost has the gallery in the original
            @blurred: bool -> True: only a blurred copy ("o" in media_metadata), never the clear ones ("p")
        Return:
            str | None -> The URL, None if the post isn't a gallery (or Reddit sent no copies of that kind)
    """
    for post in [data, *(data.get("crosspost_parent_list") or [])]:
        meta: dict = post.get("media_metadata") or {}
        for item in (post.get("gallery_data") or {}).get("items", []):
            copies: list[dict] = meta.get(item["media_id"], {}).get("o" if blurred else "p") or []  # none if it failed
            if copies and not item.get("is_deleted"):
                if blurred:
                    return min(copies, key=lambda copy: copy.get("x", 0))["u"]
                return next((copy["u"] for copy in copies if copy.get("x", 0) >= 140), copies[-1]["u"])  # from the smallest
    return None


def iconUrl(data: dict) -> str:
    """
        The icon of a post's subreddit, from the details Reddit adds to each post when the list asks for them (sr_detail).

        Args:
            @data: dict -> The raw data of the post (vars(submission))
        Return:
            str -> The URL, "" if Reddit didn't send it or the subreddit has no icon
    """
    detail: dict = data.get("sr_detail") or {}
    return detail.get("community_icon") or detail.get("icon_img") or ""


def _thumbnail(url: str) -> TGPImage | HalfcellImage:
    """
        Thread: a thumbnail from the cache (downloaded if missing), ready for the list.

        Args:
            @url: str -> Where to download it: its file name is the name in the cache (the blurred copy has another
                         one: a post marked NSFW later doesn't show the clear thumbnail it had in the cache)
        Return:
            TGPImage | HalfcellImage -> The thumbnail, THUMB_COLS × THUMB_ROWS cells
    """
    parts = urlparse(url)
    # shortcut: a blurred copy is recognised by blur= in its URL (all of Reddit's have it); if one hadn't, a gallery
    # seen clear and marked NSFW later would show the clear copy from the cache: then pass the kind from thumbnailUrl
    name: str = ("blurred-" if "blur=" in parts.query else "") + os.path.basename(parts.path)  # gallery copies: same file name
    with Image.open(obtain(url, f"cache/thumbs/{name}")) as image:
        return cellImage(image, THUMB_COLS, THUMB_ROWS)


def _image(url: str) -> Image.Image:
    """
        Thread: a banner or an icon from the cache (downloaded if missing), at most MAX_IMAGE.

        Args:
            @url: str -> Where to download it: its file name is the name in the cache, a new banner has a new one
        Return:
            Image.Image -> The image (PIL), already read
    """
    with Image.open(obtain(url, f"cache/subreddits/{os.path.basename(urlparse(url).path)}")) as image:
        image.thumbnail(MAX_IMAGE)
        return image.copy()  # independent from the file, closed here


def postText(post: Submission, withSubreddit: bool = False) -> Text:
    """
        The text of a post in the list: the title and, below, score · comments · author · time, flair, NSFW / spoiler
        (with withSubreddit first its subreddit, after its icon in kitty). It reads only fields that Reddit sends in
        the list: any other one would make PRAW download the whole post.

        Args:
            @post: Submission -> The post, as it comes from the list
            @withSubreddit: bool -> True to say its subreddit (the home: posts of many subreddits)
        Return:
            Text -> The text (Text, not markup: titles like "[OC] ..." stay as they are)
    """
    flair: str | Text | None = flairText(post.link_flair_richtext, post.link_flair_text)
    author: str = f"u/{post.author}" if post.author else "[deleted]"
    # shortcut: the icon only in kitty (elsewhere 2 half cells would be a blot of colour), draw it with half cells if it's missed
    icon: Text | str = EMOJIS.get(iconUrl(vars(post)), "") if withSubreddit else ""  # once loadEmojis sent it
    return Text.assemble(
        (post.title, "bold"), "\n",
        Text.assemble(icon, " " if icon else "", (post.subreddit_name_prefixed, "bold"), (" · ", "dim")) if withSubreddit else "",
        (f"⬆ {compactNumber(post.score)} · 💬 {compactNumber(post.num_comments)} · {author} · {_formatTime(post.created_utc)}", "dim"),
        Text.assemble("  ", flair, style="cyan") if flair else "",  # in kitty with its emoji
        ("  NSFW", "bold red") if post.over_18 else "",
        ("  Spoiler", "bold yellow") if post.spoiler else "",
    )


def postRow(post: Submission, image: RenderableType, withSubreddit: bool = False) -> Table:
    """
        The row of a post in the list: the thumbnail on the left, postText on its right.

        Args:
            @post: Submission -> The post, as it comes from the list
            @image: RenderableType -> The thumbnail; WAITING while it downloads (its empty space), "" if there's none
            @withSubreddit: bool -> True to say its subreddit (see postText)
        Return:
            Table -> The row
    """
    row: Table = Table.grid(padding=(0, 1))
    row.add_column(width=THUMB_COLS)  # also without a thumbnail: the titles stay aligned
    row.add_column()
    row.add_row(image, postText(post, withSubreddit))
    return row


def ruleRow(number: int, rule: Rule, expanded: bool) -> RenderableType:
    """
        A rule of the subreddit: "▸ 1. Name"; open, "▾ 1. Name" with its explanation below.

        Args:
            @number: int -> Its number, from 1
            @rule: Rule -> The rule (PRAW)
            @expanded: bool -> True to show the explanation
        Return:
            RenderableType -> The row
    """
    title: Text = Text.assemble(("▾ " if expanded else "▸ ", "cyan"), (f"{number}. {rule.short_name}", "bold"))
    if not (expanded and rule.description):
        return title
    return Group(title, Padding(Markdown(rule.description), (0, 0, 0, 2)))


def mutedSubreddits() -> set[str]:
    """
        The subreddits muted in PyReddit (Reddit doesn't let apps mute them), in lower case: the home doesn't show
        their posts (in its feeds and in the searches in all of Reddit).

        Return:
            set[str] -> Their names: none if the file isn't there or is broken
    """
    try:
        with open(MUTED_FILE) as file:
            return {name.lower() for name in json.load(file) if isinstance(name, str)}
    except (OSError, ValueError, TypeError):  # TypeError: not a list
        return set()


def setMuted(name: str, muted: bool) -> None:
    """
        Mutes / unmutes a subreddit in PyReddit: the file is written again, never half written (like the cache).

        Args:
            @name: str -> The name of the subreddit
            @muted: bool -> True to mute it, False to unmute it
    """
    names: set[str] = mutedSubreddits()
    names = names | {name.lower()} if muted else names - {name.lower()}
    with open(f"{MUTED_FILE}.part", "w") as file:
        json.dump(sorted(names), file, indent=1)
    os.replace(f"{MUTED_FILE}.part", MUTED_FILE)


def searchSuggestions(before: str, values: dict[str, list[str]]) -> tuple[int, list[tuple[str, str]]]:
    """
        What the list under the search field proposes for the word being written (the one before the cursor): after
        flair:, author: or site: their values containing what's written, otherwise the filters starting with it.

        Args:
            @before: str -> The text before the cursor
            @values: dict[str, list[str]] -> The values to propose after flair, author and site
        Return:
            tuple[int, list[tuple[str, str]]] -> Where the word starts and, for each suggestion, what takes the
                                                 word's place and what the list shows
    """
    if found := re.search(r'(?:^|[\s(-])(\w+):(?:"([^"]*)|([^\s"]*))$', before):  # key:value, or key:"two wo
        key, written = found[1].lower(), (found[2] if found[2] is not None else found[3]).lower()
        suggestions: list[tuple[str, str]] = []
        for value in values.get(key, []):
            if written in value.lower():
                quoted: str = value if re.fullmatch(r"[\w.-]+", value) else f'"{value}"'  # Reddit: words together
                suggestions.append((f"{key}:{quoted} ", value))
        return found.start(1), suggestions
    word = re.search(r'(?:^|[\s(-])(\w+)$', before)
    if word is None:
        return len(before), []
    return word.start(1), [(name, f"{name}  {what}") for name, what in SEARCH_FILTERS.items() if name.startswith(word[1].lower())]


class PostList(OptionList):
    """
        The list of the posts: the same keys of OptionList, but with a name, so the Footer shows them.
    """

    DEFAULT_CSS: Final[str] = """
    PostList {
        width: 1fr;
        height: 1fr;
    }
    """

    BINDINGS = [
        Binding("up", "cursor_up", "Previous post", group=NAVIGATE),
        Binding("down", "cursor_down", "Next post", group=NAVIGATE),
        Binding("enter", "select", "Open"),
        Binding("tab", "app.focus_next", "Sidebar"),
    ]

    def _replace_option_prompt(self: Self, index: int, prompt: RenderableType) -> None:
        # shortcut: Textual's private caches (8.2.8, pinned in requirements.txt); if an update renames them, delete this method: Textual's own works, only slower
        """
            Replaces the row of a post (its thumbnail or the emoji of its flair arrived). Textual would measure again
            every row, drawing them all: 171 ms for each thumbnail with 500 posts. When the height stays the same (the
            thumbnail takes exactly the place of its empty space) only the rows on screen are drawn again.

            Args:
                @index: int -> The row
                @prompt: RenderableType -> Its new content
        """
        option: Option = self.get_option_at_index(index)
        height: int | None = self._heights.get(index)  # as it was measured (None: not laid out yet)
        option._set_prompt(prompt)
        padding = self.get_component_styles("option-list--option").padding
        width: int = self.scrollable_content_region.width - self._get_left_gutter_width() - padding.width  # as Textual measures it
        if height is not None and self._get_visual(option).get_height(self.styles, width) + option._divider == height:
            self._option_render_cache.clear()  # only the rows drawn on screen are drawn again
            self.refresh()
        else:
            self._clear_caches()


class RuleList(OptionList):
    """
        The rules of the subreddit, in the sidebar: Enter opens / closes the explanation of the selected one.
    """

    BINDINGS = [
        Binding("up", "cursor_up", "Previous rule", group=NAVIGATE),
        Binding("down", "cursor_down", "Next rule", group=NAVIGATE),
        Binding("enter", "select", "Open / close"),
        Binding("tab", "app.focus_next", "Posts"),
    ]


class PostFeed(PyRedditScreen):
    """
        A list of posts, the base of a subreddit and of the home: the posts with their thumbnails, POSTS_PER_PAGE at
        a time (the next ones when the cursor reaches the last post). ↑ ↓ to move, Enter opens: the post under the
        cursor downloads in the background, so Enter usually opens it at once. o changes the order, / searches (Esc
        goes back to the posts), r downloads the list again, Esc goes back. Each screen says where its posts come
        from (_listing) and starts the first page with _reload when it opens.
        Everything downloads in threads, and the loading bar says what's still missing.
    """

    BINDINGS = [
        Binding("escape", "back", "Back"),  # same key: check_action keeps only the right one (and the Footer shows it)
        Binding("escape", "closeSearch", "Close search"),
        Binding("o", "sort", "Sort"),
        Binding("slash", "search", "Search"),
        Binding("r", "refresh", "Refresh"),
    ]

    SHOW_SUBREDDIT: bool = False  # True: posts of many subreddits, each row says which one (with its icon, in kitty)
    STEP_POSTS: bool = False      # True: in a post, Ctrl+← / Ctrl+→ open the post before / after in the list

    def __init__(self: Self, where: str, searchPlace: str, sorts: dict[str, bool]) -> None:
        """
            Initialise the list, empty: the first page downloads when the screen opens.

            Args:
                @where: str -> The name of the list in the Header (r/name, Home...)
                @searchPlace: str -> Where / searches, for the Header and the search window
                @sorts: dict[str, bool] -> The orders of the posts (True: with a period), the first one at the start
        """
        super().__init__()
        self.where: str = where
        self.searchPlace: str = searchPlace
        self.sorts: dict[str, bool] = sorts
        self.sort: str = next(iter(sorts))      # the order of the list (o changes it) and its period (Top, Controversial...)
        self.period: str | None = None
        self.searchQuery: str | None = None     # /: the search shown in the list instead of the posts (None: the posts)
        self.postsOrder: tuple[str, str | None] = (self.sort, None)  # during a search, the order of the posts Esc goes back to
        self.flairs: list[str] | None = None    # the flairs a subreddit lets you choose, for the search (downloaded at the first /)
        self.searchPopup: SearchPopup | None = None  # the last search window opened: the flairs go there when they arrive
        self.listing: Iterator[Submission] = iter(())  # the posts of the order now, made by _reload: every page goes on from the last one
        self.thumbs: dict[str, RenderableType] = {}  # the thumbnail now in each row (to draw it again with the emoji)
        self.posts: dict[str, Submission] = {}  # the posts in the list: Hot posts move while you read, a page can repeat one
        self.more: bool = True                  # False once there are no more posts
        self.fetching: bool = False             # a page is downloading
        self.ready: dict[str, PostFetcher] = {} # posts downloaded and ready to open, the newest last
        self.downloading: set[str] = set()      # posts downloading
        self.opening: str | None = None         # the post Enter is waiting for
        self.prefetchTimer: Timer | None = None
        self.loadingBar: LoadingBar = LoadingBar()
        self.postList: PostList = PostList()

    def _failed(self: Self, what: str, message: str) -> None:
        """
            A download failed: the loading bar forgets it and a notification says why.

            Args:
                @what: str -> The download, as the loading bar calls it
                @message: str -> What to say
        """
        self.loadingBar.done(what)
        self.notify(message, severity="error")

    def _showImage(self: Self, widget: CoverImage, what: str, image: Image.Image | None) -> None:
        """
            An image of the screen arrived (icon, banner, avatar).

            Args:
                @widget: CoverImage -> Where it goes
                @what: str -> Its name for the loading bar ("icon", "banner"...)
                @image: Image.Image | None -> The image, None if it couldn't be downloaded
        """
        if image is not None:
            widget.show(image)
        self.loadingBar.done(what)

    def _loadMore(self: Self) -> None:
        """
            Downloads the next page, if there are more posts and one isn't already downloading.
        """
        if self.more and not self.fetching:
            self.fetching = True
            self.loadingBar.start("posts")
            self._load()

    @work(thread=True)
    def _load(self: Self) -> None:
        """
            Thread: downloads the next page (PRAW goes on from where the last one ended), then shows it.
        """
        listing: Iterator[Submission] = self.listing  # o can change the order meanwhile: this page is of this one
        try:
            posts: list[Submission] = list(islice(listing, POSTS_PER_PAGE))
        except Exception as error:  # network, private or banned subreddit...: warn and let it try again
            self.app.call_from_thread(self._pageFailed, error, listing)
            return
        self.app.call_from_thread(self._show, posts, listing)  # if Esc closed the list meanwhile, it fills a list nobody sees

    def _pageFailed(self: Self, error: Exception, listing: Iterator[Submission]) -> None:
        """
            The page couldn't be downloaded: says why. Going back on the last post (↑ ↓) tries again.

            Args:
                @error: Exception -> What went wrong
                @listing: Iterator[Submission] -> The order it was downloading
        """
        if self._stale(listing):
            return
        self.fetching = False
        self._failed("posts", f"Could not load the posts: {error}")

    def _stale(self: Self, listing: Iterator[Submission]) -> bool:
        """
            A page of an order no longer shown (o changed it while the page was downloading): it's thrown away and
            the first page of the new order starts.

            Args:
                @listing: Iterator[Submission] -> The order of the page
            Return:
                bool -> True if the page is to throw away
        """
        if listing is self.listing:
            return False
        self.fetching = False
        self.loadingBar.done("posts")
        self._loadMore()
        return True

    def _show(self: Self, posts: list[Submission], listing: Iterator[Submission]) -> None:
        """
            Adds a page to the list (without the posts already in it) and starts downloading its thumbnails;
            at the start the cursor goes on the first post.

            Args:
                @posts: list[Submission] -> The page: fewer than POSTS_PER_PAGE posts means there are no more
                @listing: Iterator[Submission] -> The order of the page
        """
        if self._stale(listing):
            return
        self.fetching = False
        self.loadingBar.done("posts")
        self.more = len(posts) == POSTS_PER_PAGE
        options: list[Option | None] = []
        thumbnails: list[tuple[str, str]] = []
        for post in posts:
            if post.id in self.posts:  # OptionList refuses two options with the same ID
                continue
            self.posts[post.id] = post
            url: str | None = thumbnailUrl(vars(post))
            if url:
                thumbnails.append((post.id, url))
            self.thumbs[post.id] = WAITING if url else ""
            options += [Option(self._row(post.id), id=post.id), None]  # None: a line after the post
        self.postList.add_options(options)
        if not self.posts:  # the first page is empty: said, or the empty list looks like it's still loading
            self.notify(f'Nothing found for "{self.searchQuery}"' if self.searchQuery is not None else "No posts")
        emojis: list[Submission] = [post for post in posts if CellImage.KITTY and post.id in self.thumbs and (
            (self.SHOW_SUBREDDIT and iconUrl(vars(post))) or any(part.get("e") == "emoji" for part in post.link_flair_richtext or []))]
        if emojis:  # kitty: the flairs with their emoji (and the subreddits with their icon), as soon as they're there
            self._loadEmojis(emojis)
        if thumbnails:
            self.loadingBar.start("images", len(thumbnails))
            self._loadThumbnails(thumbnails)
        if self.postList.highlighted is None:
            self.postList.highlighted = 0
        elif self.postList.highlighted >= self.postList.option_count - PAGE_AHEAD:
            self._loadMore()  # still near the end (the page had only repeats): the next page

    def _row(self: Self, postId: str) -> Table:
        """
            The row of a post in the list, with the thumbnail it has now (and its subreddit, with SHOW_SUBREDDIT).

            Args:
                @postId: str -> The post, already in the list
            Return:
                Table -> The row
        """
        return postRow(self.posts[postId], self.thumbs[postId], self.SHOW_SUBREDDIT)

    @work(thread=True)
    def _loadThumbnails(self: Self, thumbnails: list[tuple[str, str]]) -> None:
        """
            Thread: downloads the thumbnails of a page, THUMB_WORKERS at a time; each one appears as soon as it's ready.

            Args:
                @thumbnails: list[tuple[str, str]] -> The posts and the URLs of their thumbnails
        """
        with ThreadPoolExecutor(THUMB_WORKERS) as pool:
            futures = {pool.submit(_thumbnail, url): postId for postId, url in thumbnails}
            for future in as_completed(futures):
                try:
                    image: RenderableType = future.result()
                except Exception:  # not downloadable or not an image: its empty space stays, the rows don't jump
                    image = WAITING
                self.app.call_from_thread(self._showThumbnail, futures[future], image)

    @work(thread=True)
    def _loadEmojis(self: Self, posts: list[Submission]) -> None:
        """
            Thread: kitty: sends the emoji of these posts' flairs (and, with SHOW_SUBREDDIT, the icons of their
            subreddits), once each; then their rows are drawn again.

            Args:
                @posts: list[Submission] -> The posts (not their IDs: o can empty the list meanwhile)
        """
        loadEmojis([post.link_flair_richtext for post in posts], [iconUrl(vars(post)) for post in posts] if self.SHOW_SUBREDDIT else [])
        self.app.call_from_thread(self._showFlairs, [post.id for post in posts])

    def _showFlairs(self: Self, postIds: list[str]) -> None:
        """
            The emoji of the flairs (and the icons) are in kitty: the rows are drawn again with them.

            Args:
                @postIds: list[str] -> The posts
        """
        for postId in postIds:
            if postId in self.posts:  # o may have changed the order meanwhile
                self.postList.replace_option_prompt(postId, self._row(postId))

    def _showThumbnail(self: Self, postId: str, image: RenderableType) -> None:
        """
            A thumbnail arrived: its row is drawn again with it.

            Args:
                @postId: str -> The post
                @image: RenderableType -> The thumbnail, WAITING (its empty space) if it couldn't be downloaded
        """
        if postId in self.posts:  # o may have changed the order meanwhile
            self.thumbs[postId] = image
            self.postList.replace_option_prompt(postId, self._row(postId))
        self.loadingBar.done("images")

    def on_option_list_option_highlighted(self: Self, event: OptionList.OptionHighlighted) -> None:
        """
            The cursor moved on the posts: PAGE_AHEAD posts from the end the next page starts downloading (it's there
            before the cursor reaches the end); if it stays
            PREFETCH_DELAY seconds on a post, that post downloads in the background.

            Args:
                @event: OptionList.OptionHighlighted -> The post under the cursor (the other lists send it too: skipped)
        """
        if event.option_list is not self.postList:
            return
        if event.option_index >= self.postList.option_count - PAGE_AHEAD:
            self._loadMore()
        if self.prefetchTimer is not None:
            self.prefetchTimer.stop()
        self.prefetchTimer = self.set_timer(PREFETCH_DELAY, partial(self._prefetch, event.option_id))

    def _prefetch(self: Self, postId: str) -> None:
        """
            The cursor stayed PREFETCH_DELAY seconds on a post: it downloads in the background, but only if the list is
            in view (Ctrl+→ moves the cursor and opens the post at once: it would download it a second time).

            Args:
                @postId: str -> The ID of the post
        """
        if self.app.screen is self:
            self._download(postId)

    def on_option_list_option_selected(self: Self, event: OptionList.OptionSelected) -> None:
        """
            Enter (or a click) on a post: opens it, at once if it's already downloaded. The other lists of the
            screen have their handler in the subclass: Textual calls both.

            Args:
                @event: OptionList.OptionSelected -> The chosen post
        """
        if event.option_list is not self.postList:
            return
        self._open(event.option_id)

    def _open(self: Self, postId: str) -> None:
        """
            Opens a post of the list, at once if it's already downloaded; otherwise when it's downloaded (the loading
            bar says "post" meanwhile).

            Args:
                @postId: str -> The ID of the post
        """
        if self.prefetchTimer is not None:
            self.prefetchTimer.stop()  # it opens now: the prefetch would download it again after
        if postId in self.ready:
            self._wait(None)  # the post Enter was waiting for won't open: this one does
            self._showPost(self.ready.pop(postId))
        else:
            self._wait(postId)  # it opens when downloaded (see _fetched); Enter on another post changes it
            self._download(postId)

    def _wait(self: Self, postId: str | None) -> None:
        """
            The post to open as soon as it's downloaded (None: none); meanwhile the loading bar says "post".

            Args:
                @postId: str | None -> The ID of the post
        """
        if self.opening is None and postId is not None:
            self.loadingBar.start("post")
        elif self.opening is not None and postId is None:
            self.loadingBar.done("post")
        self.opening = postId

    def _download(self: Self, postId: str) -> None:
        """
            Downloads a post in the background, if it isn't already downloaded or downloading.

            Args:
                @postId: str -> The ID of the post
        """
        if postId not in self.ready and postId not in self.downloading:
            self.downloading.add(postId)
            self._fetch(postId)

    @work(thread=True)
    def _fetch(self: Self, postId: str) -> None:
        """
            Thread: downloads a post with its comments. Always a new PRAW post: one already downloaded can't be
            prepared again (PostFetcher's add_fetch_param).

            Args:
                @postId: str -> The ID of the post
        """
        try:
            fetcher: PostFetcher = PostFetcher(self.app.redditIstance.submission(id=postId))
        except Exception as error:  # network, deleted post...
            self.app.call_from_thread(self._fetched, postId, None, error)
            return
        self.app.call_from_thread(self._fetched, postId, fetcher, None)

    def _fetched(self: Self, postId: str, fetcher: PostFetcher | None, error: Exception | None) -> None:
        """
            A post finished downloading: it's kept ready and, if Enter is waiting for it, it opens (not over a window
            opened meanwhile, o / Ctrl+S...: it stays ready, Enter opens it at once).

            Args:
                @postId: str -> The ID of the post
                @fetcher: PostFetcher | None -> The post, None if it failed
                @error: Exception | None -> Why it failed
        """
        self.downloading.discard(postId)
        if fetcher is not None:
            self.ready[postId] = fetcher
            while len(self.ready) > PREFETCH_KEEP:
                del self.ready[next(iter(self.ready))]  # the oldest
        if postId != self.opening or self not in self.app.screen_stack:  # nobody waits for it, or Esc closed the list
            return
        self._wait(None)
        if fetcher is None:
            self.notify(f"Could not open the post: {error}", severity="error")
        elif self.app.screen is self:  # not in the stack only: on top, or it would open over the window
            self._showPost(self.ready.pop(postId))

    def _showPost(self: Self, fetcher: PostFetcher) -> None:
        """
            The screen of a downloaded post, over the list; with STEP_POSTS it can go to the post before / after.

            Args:
                @fetcher: PostFetcher -> The post
        """
        self.app.push_screen(PostViewer(fetcher, self._step if self.STEP_POSTS else None))

    def _step(self: Self, direction: int) -> None:
        """
            Ctrl+← / Ctrl+→ in a post (the post has just closed): the cursor goes on the post before / after it and
            that one opens, as with Enter. Esc from it comes back here, with the cursor on it.

            Args:
                @direction: int -> -1 the post before, +1 the post after
        """
        index: int = (self.postList.highlighted or 0) + direction
        if index < 0:
            self.notify("This is the first post")
        elif index >= self.postList.option_count:  # the next page is still downloading (or there are no more posts)
            self.notify("The next posts are still loading" if self.more else "There are no more posts")
        else:
            self.postList.highlighted = index
            self._open(self.postList.get_option_at_index(index).id)

    def check_action(self: Self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """
            Which keys are active (and shown in the Footer): Esc says Back or (during a search) Close search.

            Args:
                @action: str -> The action of the key
                @parameters: tuple[object, ...] -> Its parameters
            Return:
                bool | None -> True active, False hidden
        """
        if action == "back":
            return self.searchQuery is None
        if action == "closeSearch":
            return self.searchQuery is not None
        return True

    def action_back(self: Self) -> None:
        """
            Esc: back to the screen before.
        """
        self.app.pop_screen()

    def action_sort(self: Self) -> None:
        """
            o: the window to choose the order of the list (the orders of a search, during a search).
        """
        sorts: dict[str, bool] = self.sorts if self.searchQuery is None else SEARCH_SORTS
        self.app.push_screen(SortPopup(sorts, self.sort, self.period), self._sorted)

    def _sorted(self: Self, choice: tuple[str, str | None]) -> None:
        """
            An order was chosen: the list starts again with it.

            Args:
                @choice: tuple[str, str | None] -> The order and its period (None: it has none)
        """
        if choice == (self.sort, self.period):
            return
        self.sort, self.period = choice
        self._reload()

    def action_search(self: Self) -> None:
        """
            /: the window to search posts (with the search now in it, to change it).
        """
        self.searchPopup = SearchPopup(self.searchPlace, self.searchQuery or "", self._searchValues())
        self.app.push_screen(self.searchPopup, self._searched)

    def _searchValues(self: Self) -> dict[str, list[str]]:
        """
            What the list under the search field proposes after flair:, author: and site:: the flairs you can choose
            and those of the posts in the list, the authors and the sites of the posts.

            Return:
                dict[str, list[str]] -> The values of each filter, without repeats
        """
        posts: list[dict] = [vars(post) for post in self.posts.values()]  # vars: nothing is asked to Reddit
        flairs: list[str] = [re.sub(r":[\w-]+:", "", text).strip()  # the emoji codes (:name:) aren't words: only the text
                             for text in (self.flairs or []) + [post.get("link_flair_text") or "" for post in posts]]
        return {"flair": list(dict.fromkeys(flair for flair in flairs if flair)),
                "author": list(dict.fromkeys(post["author"].name for post in posts if post.get("author"))),  # None: [deleted]
                "site": list(dict.fromkeys(post["domain"] for post in posts if not post.get("domain", "self.").startswith("self.")))}

    def _searched(self: Self, query: str) -> None:
        """
            A search was written: its results go in the list instead of the posts. From the posts it starts by
            relevance (their order is kept for Esc); changing the search keeps the order of the results.

            Args:
                @query: str -> Words and filters, in Reddit's syntax
        """
        if query == self.searchQuery:
            return
        if self.searchQuery is None:
            self.postsOrder = (self.sort, self.period)
            self.sort, self.period = "relevance", "all"
        self.searchQuery = query
        self._reload()

    def action_closeSearch(self: Self) -> None:
        """
            Esc during a search: back to the posts, in the order they had.
        """
        # shortcut: the posts download again from their first page (the list before the search isn't kept), keep it if going back feels slow
        self.searchQuery = None
        self.sort, self.period = self.postsOrder
        self._reload()

    def action_refresh(self: Self) -> None:
        """
            r: the list downloads again from its first page, in the same order (or search). The posts already
            downloaded to open are thrown away: they would open as they were.
        """
        self.ready.clear()
        self._reload()

    def _listing(self: Self) -> Iterator[Submission]:
        """
            The posts of the order now or, during a search, its results: each screen says where they come from.

            Return:
                Iterator[Submission] -> The posts from the first, without limit (PRAW downloads the pages as they're read)
        """
        raise NotImplementedError

    def _reload(self: Self) -> None:
        """
            The list starts again from its first page (also the first time, when the screen opens), with the order
            and the search now; the posts downloading to open go on.
        """
        self.listing = self._listing()
        shown: str = (f"{self.where} · {self.sort.title()}" if self.searchQuery is None
                      else f'{self.searchPlace} · Search "{self.searchQuery}" · {self.sort.title()}')
        self.sub_title = f" {shown}" + (f" · {self.period}" if self.period else "")
        self.postList.clear_options()
        self.posts.clear()
        self.thumbs.clear()
        self.more = True
        self._loadMore()  # if a page of the old list is still downloading, this starts when it arrives (_stale)
        self.refresh_bindings()  # the Footer: Esc is Back or Close search


class SubredditViewer(PostFeed):
    """
        A subreddit: banner, icon and name on top; below, its posts (Hot, o changes the order: see PostFeed) and, on
        the right, title, description, members, online and the rules. Tab goes to the rules, Esc back; / searches in
        its posts, j joins / leaves it, m mutes it in PyReddit (the home doesn't show it), c writes a post.
    """

    BINDINGS = [
        Binding("j", "join(True)", "Join"),  # same key: check_action keeps only the right one (and the Footer shows it)
        Binding("j", "join(False)", "Leave"),
        Binding("m", "mute(True)", "Mute"),
        Binding("m", "mute(False)", "Unmute"),
        Binding("c", "create", "Create post"),
    ]

    STEP_POSTS = True  # Ctrl+← / Ctrl+→ in a post (not in the home)

    DEFAULT_CSS: Final[str] = """
    SubredditViewer {
        #banner {
            height: 4;
        }
        #community {
            height: 2;
        }
        #icon {
            width: 4;  /* with cells twice as tall as wide, 4 × 2 is a square */
        }
        #names {
            width: 1fr;
            padding-left: 1;
        }
        #sidebar {
            width: 36;
        }
        #about {
            padding: 0 1 1 1;
        }
        RuleList {
            height: 1fr;
        }
    }
    """

    def __init__(self: Self, subreddit: Subreddit) -> None:
        """
            Initialise the subreddit screen: everything downloads after it opens, in threads.

            Args:
                @subreddit: Subreddit -> The subreddit (PRAW)
        """
        name: str = f"r/{subreddit.display_name}"
        super().__init__(name, name, SORTS)
        self.subreddit: Subreddit = subreddit
        self.joined: bool | None = None         # joined on Reddit (None: not known yet, or not logged in)
        self.joining: bool = False              # j: Reddit is answering
        self.muted: bool = subreddit.display_name.lower() in mutedSubreddits()
        self.rules: list[Rule] = []
        self.expanded: set[int] = set()         # rules with the explanation open
        self.info: dict = {"title": "", "description": "", "members": 0, "membersText": "Members",
                           "online": 0, "onlineText": "Online"}
        self.banner: CoverImage = CoverImage(id="banner")
        self.icon: CoverImage = CoverImage(id="icon")
        self.names: Static = Static(self._names(), id="names")
        self.about: Static = Static(id="about")
        self.ruleList: RuleList = RuleList()
        self.ruleList.border_title = "Rules"

    def compose(self: Self) -> ComposeResult:
        """
            Header and Footer; banner, icon and names on top; the posts and, on the right, the sidebar; at the
            bottom the loading bar.

            Return:
                ComposeResult -> The widgets
        """
        yield from super().compose()
        yield self.banner
        with Horizontal(id="community"):
            yield self.icon
            yield self.names
        with Horizontal(id="body"):
            yield self.postList
            with Vertical(id="sidebar"):
                yield self.about
                yield self.ruleList
        yield self.loadingBar  # last: at the bottom, above the Footer

    def on_mount(self: Self) -> None:
        """
            Starts all the downloads together: the subreddit's info, its card, its rules and the first page.
        """
        self.loadingBar.start("info")
        self._loadAbout()
        self._loadCard()  # not in the loading bar: only the names of members and online, if the subreddit has them
        self.loadingBar.start("rules")
        self._loadRules()
        self._reload()

    @work(thread=True)
    def _loadAbout(self: Self) -> None:
        """
            Thread: title, description, members and online of the subreddit, then its icon and banner.
        """
        subreddit: Subreddit = self.subreddit
        try:
            about: dict = {"title": subreddit.title, "description": subreddit.public_description,
                           "members": subreddit.subscribers, "online": getattr(subreddit, "active_user_count", None),
                           "bannerColor": getattr(subreddit, "banner_background_color", None),
                           "joined": getattr(subreddit, "user_is_subscriber", None)}
        except Exception as error:  # network, private or banned subreddit...
            self.app.call_from_thread(self._failed, "info", f"Could not load the subreddit: {error}")
            return
        self.app.call_from_thread(self._showInfo, about, "info")
        images: list[tuple[CoverImage, str, str]] = [
            (self.icon, "icon", getattr(subreddit, "community_icon", "") or getattr(subreddit, "icon_img", "")),
            (self.banner, "banner", getattr(subreddit, "banner_background_image", "")
             or getattr(subreddit, "mobile_banner_image", "") or getattr(subreddit, "banner_img", "")),
        ]
        for widget, what, url in images:
            if not url:
                continue
            self.app.call_from_thread(self.loadingBar.start, what)
            try:
                image: Image.Image | None = _image(url)
            except Exception:  # not downloadable or not an image: the space stays empty
                image = None
            self.app.call_from_thread(self._showImage, widget, what, image)

    @work(thread=True)
    def _loadCard(self: Self) -> None:
        """
            Thread: the card of the subreddit in Reddit's sidebar, with the names it gives to members and online.
        """
        try:
            card = self.subreddit.widgets.id_card
        except Exception:  # no card (old subreddits) or network: the normal names stay
            return
        changes: dict = {"members": getattr(card, "subscribersCount", None), "membersText": getattr(card, "subscribersText", None),
                         "online": getattr(card, "currentlyViewingCount", None), "onlineText": getattr(card, "currentlyViewingText", None)}
        self.app.call_from_thread(self._showInfo, changes, None)

    def _showInfo(self: Self, changes: dict, what: str | None) -> None:
        """
            Writes the info that arrived: the title next to the icon (and whether you joined) and, in the sidebar,
            title, description, members and online with the names the subreddit gives them (online only if Reddit sends it).

            Args:
                @changes: dict -> The new values: the empty ones are skipped, what's already there stays
                @what: str | None -> The download it ends, for the loading bar (None: none)
        """
        if "joined" in changes:  # False too: the update below would skip it
            self.joined = changes.pop("joined")
            self.refresh_bindings()
        self.info.update({key: value for key, value in changes.items() if value})
        info: dict = self.info
        if changes.get("bannerColor"):
            self.banner.styles.background = changes["bannerColor"]  # behind the banner, or instead of it
        self.names.update(self._names())
        counts: Table = Table.grid(padding=(0, 3))
        shown: list[tuple[int, str]] = [(number, label) for number, label in
                                        ((info["members"], info["membersText"]), (info["online"], info["onlineText"])) if number]
        counts.add_row(*(Text(compactNumber(number), "bold") for number, _ in shown))
        counts.add_row(*(Text(label, "dim") for _, label in shown))
        self.about.update(Group(Text(info["title"], "bold"), Text(info["description"]), "", counts))
        if what:
            self.loadingBar.done(what)

    @work(thread=True)
    def _loadRules(self: Self) -> None:
        """
            Thread: the rules of the subreddit.
        """
        try:
            rules: list[Rule] = list(self.subreddit.rules)
        except Exception as error:
            self.app.call_from_thread(self._failed, "rules", f"Could not load the rules: {error}")
            return
        self.app.call_from_thread(self._showRules, rules)

    def _showRules(self: Self, rules: list[Rule]) -> None:
        """
            The rules arrived: one row each, closed.

            Args:
                @rules: list[Rule] -> The rules (PRAW), in order
        """
        self.rules = rules
        self.ruleList.add_options([ruleRow(number, rule, False) for number, rule in enumerate(rules, 1)])
        self.ruleList.highlighted = 0  # options added later have no cursor: Enter would do nothing
        self.loadingBar.done("rules")

    def on_option_list_option_selected(self: Self, event: OptionList.OptionSelected) -> None:
        """
            Enter (or a click) on a rule: opens / closes its explanation (on a post: PostFeed's, Textual calls it too).

            Args:
                @event: OptionList.OptionSelected -> The chosen rule or post
        """
        if event.option_list is self.ruleList:
            number: int = event.option_index
            self.expanded ^= {number}
            self.ruleList.replace_option_prompt_at_index(number, ruleRow(number + 1, self.rules[number], number in self.expanded))

    def check_action(self: Self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """
            Which keys are active (and shown in the Footer): j Join or Leave, m Mute or Unmute; Esc as PostFeed says.

            Args:
                @action: str -> The action of the key
                @parameters: tuple[object, ...] -> Its parameters
            Return:
                bool | None -> True active, False hidden
        """
        if action == "join":  # (True,): Join, (False,): Leave; neither until Reddit says (or if you aren't logged in)
            return self.joined is not None and self.joined != parameters[0]
        if action == "mute":  # (True,): Mute, (False,): Unmute
            return self.muted != parameters[0]
        return super().check_action(action, parameters)

    def _names(self: Self) -> Text:
        """
            The names next to the icon: the title and, below, r/name, with Joined and Muted when they are.

            Return:
                Text -> The two lines
        """
        name: str = f"r/{self.subreddit.display_name}"
        return Text.assemble((self.info["title"] or name, "bold"), "\n", (name, "dim"),
                             ("  ✓ Joined", "green") if self.joined else "", ("  🔇 Muted", "dim") if self.muted else "")

    def action_search(self: Self) -> None:
        """
            /: the window to search in the posts (see PostFeed). The first time the flairs you can choose download
            too: until they arrive, the list proposes those of the posts in the list.
        """
        super().action_search()
        if self.flairs is None:
            self.flairs = []  # downloading: once is enough
            self._loadSearchFlairs()

    @work(thread=True)
    def _loadSearchFlairs(self: Self) -> None:
        """
            Thread: the flairs the subreddit lets you choose (Reddit doesn't give everyone the complete list).
        """
        try:
            flairs: list[str] = [choice["flair_text"] for choice in self.subreddit.flair.link_templates.user_selectable()]
        except Exception:  # network, or none to choose: only those of the posts
            return
        self.app.call_from_thread(self._showSearchFlairs, flairs)

    def _showSearchFlairs(self: Self, flairs: list[str]) -> None:
        """
            The flairs arrived: kept for the next searches and, if the search window is open (even if it was closed
            and opened again meanwhile), in its list.

            Args:
                @flairs: list[str] -> Their texts
        """
        self.flairs = flairs
        if self.searchPopup.is_attached:
            self.searchPopup.values = self._searchValues()
            self.searchPopup.suggest()

    def _listing(self: Self) -> Iterator[Submission]:
        """
            The posts of the subreddit in the order now or, during a search, its results (in this subreddit only:
            PRAW's restrict_sr).

            Return:
                Iterator[Submission] -> The posts from the first, without limit
        """
        if self.searchQuery is None:
            return getattr(self.subreddit, self.sort)(limit=None, request_limit=POSTS_PER_PAGE,
                                                      **({"time_filter": self.period} if self.period else {}))
        # New has no period, Reddit wants one anyway
        return self.subreddit.search(self.searchQuery, sort=self.sort, time_filter=self.period or "all", limit=None,
                                     request_limit=POSTS_PER_PAGE)

    def action_join(self: Self, join: bool) -> None:
        """
            j: joins (or leaves) the subreddit on Reddit.

            Args:
                @join: bool -> True to join, False to leave
        """
        if not self.joining:  # j pressed again while Reddit answers: once is enough
            self.joining = True
            self._join(join)

    @work(thread=True)
    def _join(self: Self, join: bool) -> None:
        """
            Thread: asks Reddit to join / leave.

            Args:
                @join: bool -> True to join, False to leave
        """
        try:
            if join:
                self.subreddit.subscribe()
            else:
                self.subreddit.unsubscribe()
        except Exception as error:  # network, banned subreddit...
            self.app.call_from_thread(self._joined, join, error)
            return
        self.app.call_from_thread(self._joined, join, None)

    def _joined(self: Self, join: bool, error: Exception | None) -> None:
        """
            Reddit answered: the names and the Footer change and a notification says it (or why it failed).

            Args:
                @join: bool -> True if it was joining, False leaving
                @error: Exception | None -> Why it failed, None if it worked
        """
        self.joining = False
        name: str = f"r/{self.subreddit.display_name}"
        if error is not None:
            self.notify(f"Could not {'join' if join else 'leave'} {name}: {error}", severity="error")
            return
        self.joined = join
        self.names.update(self._names())
        self.refresh_bindings()
        self.notify(f"{'Joined' if join else 'Left'} {name}")

    def action_mute(self: Self, mute: bool) -> None:
        """
            m: mutes / unmutes the subreddit in PyReddit (on Reddit nothing changes).

            Args:
                @mute: bool -> True to mute, False to unmute
        """
        name: str = f"r/{self.subreddit.display_name}"
        try:
            setMuted(self.subreddit.display_name, mute)
        except OSError as error:  # the file can't be written
            self.notify(f"Could not {'mute' if mute else 'unmute'} {name}: {error}", severity="error")
            return
        self.muted = mute
        self.names.update(self._names())
        self.refresh_bindings()
        self.notify(f"{'Muted' if mute else 'Unmuted'} {name} in PyReddit")

    def action_create(self: Self) -> None:
        """
            c: the window to write a post in the subreddit.
        """
        self.app.push_screen(PostCreator(self.subreddit))


class SubredditPopup(Popup):
    """
        Ctrl+S: a small window to write the name of a subreddit (italy, r/italy...). Enter checks that it exists and
        opens it; if it can't, the window stays open and says so. Esc closes it.
    """

    DEFAULT_CSS: Final[str] = """
    SubredditPopup {
        Vertical {
            width: 50;
        }
        #message {
            height: auto;
            color: $text-muted;
            &.-error {
                color: $error;
            }
        }
    }
    """


    def compose(self: Self) -> ComposeResult:
        """
            The box with the field for the name and, below, the message line.

            Return:
                ComposeResult -> The widgets
        """
        with Vertical(classes="box") as box:
            box.border_title = "Open a subreddit"
            yield Input(placeholder="r/name")
            yield Label(id="message")

    def _message(self: Self, text: str, error: bool) -> None:
        """
            Writes the message under the field.

            Args:
                @text: str -> The message
                @error: bool -> True: in the colour of the errors
        """
        message: Label = self.query_one("#message", Label)
        message.update(text)
        message.set_class(error, "-error")

    def on_input_submitted(self: Self, event: Input.Submitted) -> None:
        """
            Enter: checks the name (without asking Reddit if it can't be a name) and tries to open it.

            Args:
                @event: Input.Submitted -> The written name
        """
        name: str = event.value.strip().removeprefix("/").removeprefix("r/")
        if not SUBREDDIT_NAME.fullmatch(name):  # also keeps "/" out of the address asked to Reddit
            self._message("Subreddit non esistente", True)
            return
        self._message("Connecting…", False)
        self._open(name)

    @work(thread=True, exclusive=True)
    def _open(self: Self, name: str) -> None:
        """
            Thread: asks Reddit for the subreddit (its /about): it doesn't exist, is private or banned -> the message.

            Args:
                @name: str -> The name, already checked
        """
        subreddit: Subreddit = self.app.redditIstance.subreddit(name)
        try:
            subreddit.id  # reading a field downloads /about: here it fails if Reddit can't give it
        except Exception:  # not found (Reddit redirects to the search), private, banned, network...
            self.app.call_from_thread(self._message, "Subreddit non esistente", True)
            return
        self.app.call_from_thread(self._opened, subreddit)

    def _opened(self: Self, subreddit: Subreddit) -> None:
        """
            The subreddit exists: the window closes and the subreddit opens (unless Esc closed the window meanwhile).
            With another window on top of it (Ctrl+P) it only says so: pop_screen would close that one.

            Args:
                @subreddit: Subreddit -> The subreddit (PRAW), already downloaded: its screen doesn't ask again
        """
        if self not in self.app.screen_stack:
            return
        if self.app.screen is not self:
            self._message(f"Found r/{subreddit.display_name}: press Enter to open it", False)
            return
        self.app.pop_screen()
        self.app.push_screen(SubredditViewer(subreddit))


class SortPopup(Popup[tuple[str, str | None]]):
    """
        o: a small window with the orders of the list (of the posts: Hot, New, Top, Rising, Controversial; of a
        search: Relevance, New, Top, Comments); the ones with › then ask the period. Enter (or a click) chooses,
        Esc closes without changing anything.
    """

    DEFAULT_CSS: Final[str] = """
    SortPopup {
        OptionList {
            width: 30;
        }
    }
    """


    def __init__(self: Self, sorts: dict[str, bool], sort: str, period: str | None) -> None:
        """
            Initialise the window.

            Args:
                @sorts: dict[str, bool] -> The orders to choose from (True: with a period), SORTS or SEARCH_SORTS
                @sort: str -> The order now: the cursor starts there
                @period: str | None -> Its period
        """
        super().__init__()
        self.sorts: dict[str, bool] = sorts
        self.sort: str = sort
        self.period: str | None = period
        self.chosen: str | None = None  # the order chosen, while its period is asked

    def compose(self: Self) -> ComposeResult:
        """
            The list of the orders: › says that a period follows.

            Return:
                ComposeResult -> The widgets
        """
        menu: OptionList = OptionList(*(Option(name.title() + ("  ›" if period else ""), id=name)
                                        for name, period in self.sorts.items()), classes="box")
        menu.border_title = "Sort"
        yield menu

    def on_mount(self: Self) -> None:
        """
            The cursor on the order now.
        """
        self.query_one(OptionList).highlighted = list(self.sorts).index(self.sort)

    def on_option_list_option_selected(self: Self, event: OptionList.OptionSelected) -> None:
        """
            Enter (or a click): an order without period closes the window; one with a period shows the periods
            (the cursor on the one now, or on Day); a period closes it.

            Args:
                @event: OptionList.OptionSelected -> The chosen order or period
        """
        menu: OptionList = event.option_list
        if self.chosen is not None:
            self.dismiss((self.chosen, event.option_id))
        elif self.sorts[event.option_id]:
            self.chosen = event.option_id
            menu.clear_options()
            menu.add_options([Option(period.title(), id=period) for period in PERIODS])
            menu.border_title = f"{self.chosen.title()} · period"
            menu.highlighted = PERIODS.index(self.period or "day")
        else:
            self.dismiss((event.option_id, None))


class SearchPopup(Popup[str]):
    """
        /: a small window to search posts (in a subreddit, or from the home in all of Reddit): one field for words
        and Reddit's filters (the lines below recall them). While you write, the list under the field proposes the filters and, after flair:,
        author: and site:, their values: ↑ ↓ choose, Tab (or a click) puts it in the field. Enter searches (not with
        the field empty), Esc closes without changing anything.
    """

    DEFAULT_CSS: Final[str] = """
    SearchPopup {
        align: center top;  /* it grows downwards: the field stays still when the list appears */
        Vertical {
            width: 84;
            margin-top: 3;
        }
        #suggestions {
            max-height: 8;
            border: none;  /* empty, it takes no room */
            background: $surface;
        }
        Label {
            color: $text-muted;
        }
    }
    """

    BINDINGS = [  # Esc: Popup
        Binding("tab", "complete", "Complete", show=False),  # Textual: the next field; here the field is the only one
        Binding("down", "move(1)", show=False),
        Binding("up", "move(-1)", show=False),
    ]

    def __init__(self: Self, where: str, searchQuery: str, values: dict[str, list[str]]) -> None:
        """
            Initialise the window.

            Args:
                @where: str -> Where it searches, for the title (r/name, Reddit)
                @searchQuery: str -> The search now, in the field to change it ("" if none)
                @values: dict[str, list[str]] -> What the list proposes after flair:, author: and site:
        """
        super().__init__()
        self.where: str = where
        self.searchQuery: str = searchQuery
        self.values: dict[str, list[str]] = values
        self.replacements: list[str] = []  # what each suggestion in the list puts in the field
        self.wordStart: int = 0            # the word they're for: from here to where the cursor was when it was written
        self.wordEnd: int = 0

    def compose(self: Self) -> ComposeResult:
        """
            The box with the field, the list of the suggestions and the filters.

            Return:
                ComposeResult -> The widgets
        """
        with Vertical(classes="box") as box:
            box.border_title = f"Search in {self.where}"
            yield Input(self.searchQuery, placeholder="Words and filters")
            suggestions: OptionList = OptionList(id="suggestions")
            suggestions.can_focus = False  # the cursor stays in the field: ↑ ↓ and Tab work from there
            yield suggestions
            yield Label(SEARCH_HINT)

    def check_action(self: Self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """
            ↑ ↓ and Tab work only while the list has suggestions.

            Args:
                @action: str -> The action of the key
                @parameters: tuple[object, ...] -> Its parameters
            Return:
                bool | None -> True active, False not
        """
        return bool(self.replacements) if action in ("complete", "move") else True

    def on_input_changed(self: Self, event: Input.Changed) -> None:
        """
            Something was written (or a suggestion went in): the list proposes for the word before the cursor.

            Args:
                @event: Input.Changed -> The new text
        """
        self.suggest()

    def suggest(self: Self) -> None:
        """
            The suggestions for the word before the cursor in the list, the first one chosen.
        """
        field: Input = self.query_one(Input)
        self.wordEnd = field.cursor_position
        self.wordStart, found = searchSuggestions(field.value[:self.wordEnd], self.values)
        self.replacements = [replacement for replacement, _ in found]
        suggestions: OptionList = self.query_one(OptionList)
        suggestions.clear_options()
        suggestions.add_options([shown for _, shown in found])
        if found:
            suggestions.highlighted = 0

    def action_move(self: Self, step: int) -> None:
        """
            ↑ ↓: chooses another suggestion.

            Args:
                @step: int -> 1 the next one, -1 the one before
        """
        suggestions: OptionList = self.query_one(OptionList)
        if step > 0:
            suggestions.action_cursor_down()
        else:
            suggestions.action_cursor_up()

    def action_complete(self: Self) -> None:
        """
            Tab: the chosen suggestion goes in the field.
        """
        self._complete(self.query_one(OptionList).highlighted or 0)

    def on_option_list_option_selected(self: Self, event: OptionList.OptionSelected) -> None:
        """
            A click on a suggestion: it goes in the field.

            Args:
                @event: OptionList.OptionSelected -> The suggestion
        """
        event.stop()
        self._complete(event.option_index)

    def _complete(self: Self, index: int) -> None:
        """
            A suggestion takes the place of the word it's for and the cursor goes after it: the list then proposes
            for what follows (after flair:, the flairs).

            Args:
                @index: int -> The suggestion's place in the list
        """
        field: Input = self.query_one(Input)
        replacement: str = self.replacements[index]
        field.value = field.value[:self.wordStart] + replacement + field.value[self.wordEnd:]
        field.cursor_position = self.wordStart + len(replacement)

    def on_input_submitted(self: Self, event: Input.Submitted) -> None:
        """
            Enter: the search goes to the list (Reddit reads the filters itself).

            Args:
                @event: Input.Submitted -> What was written
        """
        event.stop()
        if event.value.strip():
            self.dismiss(event.value.strip())


class PostCreator(Popup):
    """
        c: the big window to write a post in the subreddit, of every kind: text, link, image, video, gallery, poll;
        title, flair (the ones the subreddit lets you choose), NSFW and spoiler for all of them. The kinds the
        subreddit doesn't accept can't be chosen. Only the interface for now: Post checks the fields, then says
        sending isn't there yet. Esc closes.
    """

    DEFAULT_CSS: Final[str] = """
    PostCreator {
        #creator {
            width: 90%;
            height: 90%;
        }
        TabbedContent {
            height: 1fr;
        }
        ContentSwitcher {
            height: 1fr;
        }
        TabPane {
            height: 1fr;  /* Textual: auto, the poll would be cut at the bottom instead of scrolling */
        }
        TextArea {
            height: 1fr;
        }
        #poll {
            overflow-y: auto;
        }
        #pollBody {
            height: 4;
        }
        .row {
            height: auto;
        }
        #flair {
            width: 1fr;
        }
        #message {
            height: auto;
            color: $error;
        }
        #buttons {
            align-horizontal: right;
        }
    }
    """


    def __init__(self: Self, subreddit: Subreddit) -> None:
        """
            Initialise the window: the flairs download after it opens.

            Args:
                @subreddit: Subreddit -> The subreddit (PRAW)
        """
        super().__init__()
        self.subreddit: Subreddit = subreddit

    def compose(self: Self) -> ComposeResult:
        """
            The title; a tab for each kind with its fields; flair, NSFW, spoiler; the message line; Cancel and Post.

            Return:
                ComposeResult -> The widgets
        """
        with Vertical(id="creator", classes="box") as box:
            box.border_title = f"Create a post in r/{self.subreddit.display_name}"
            yield Input(placeholder="Title", max_length=300, id="title")  # Reddit's limit
            with TabbedContent(id="kind"):
                with TabPane("Text", id="text"):
                    yield TextArea(placeholder="Text (optional, markdown)", id="body")
                with TabPane("Link", id="link"):
                    yield Input(placeholder="https://…", id="url")
                with TabPane("Image", id="image"):
                    yield Input(placeholder="Path of the image: png, jpg, gif, webp", id="imageFile")
                with TabPane("Video", id="video"):
                    yield Input(placeholder="Path of the video: mp4, mov", id="videoFile")
                with TabPane("Gallery", id="gallery"):
                    yield TextArea(placeholder="Paths of the images, one per line (from 2 to 20)", id="galleryFiles")
                with TabPane("Poll", id="poll"):
                    yield TextArea(placeholder="Text (optional)", id="pollBody")
                    for number in range(1, 7):  # Reddit: from 2 to 6 options
                        yield Input(placeholder=f"Option {number}" + (" (optional)" if number > 2 else ""), classes="option")
                    yield Select([(f"{days} day{'s' if days > 1 else ''}", days) for days in range(1, 8)],
                                 value=3, allow_blank=False, id="duration")
            with Horizontal(classes="row"):
                yield Select([], prompt="Flair: loading…", disabled=True, id="flair")
                yield Checkbox("NSFW", id="nsfw")
                yield Checkbox("Spoiler", id="spoiler")
            yield Label(id="message")
            with Horizontal(id="buttons", classes="row"):
                yield Button("Cancel", id="cancel")
                yield Button("Post", variant="primary", id="post")

    def on_mount(self: Self) -> None:
        """
            Turns off the kinds the subreddit doesn't accept (from what Reddit already sent: nothing is asked again),
            puts the cursor on the title and starts downloading the flairs.
        """
        about: dict = vars(self.subreddit)  # empty until the subreddit's info arrives: then everything is allowed
        kind: str = about.get("submission_type", "any")  # "any", "link" or "self" (text only)
        allowed: dict[str, bool] = {"text": kind != "link", "link": kind != "self",
                                    "image": kind != "self" and about.get("allow_images", True),
                                    "video": kind != "self" and about.get("allow_videos", True),
                                    "gallery": kind != "self" and about.get("allow_galleries", True),
                                    "poll": about.get("allow_polls", True)}
        tabs: TabbedContent = self.query_one(TabbedContent)
        for name in (name for name, accepted in allowed.items() if not accepted):
            tabs.disable_tab(name)
        tabs.active = next((name for name, accepted in allowed.items() if accepted), "text")
        self.query_one("#title", Input).focus()
        self._loadFlairs()

    @work(thread=True)
    def _loadFlairs(self: Self) -> None:
        """
            Thread: the flairs the subreddit lets you choose for a post.
        """
        try:
            flairs: list[tuple[str, str]] = [(choice["flair_text"], choice["flair_template_id"])
                                             for choice in self.subreddit.flair.link_templates.user_selectable()
                                             if choice.get("flair_text")]
        except Exception:  # network, or the subreddit has no flairs: the post goes without
            flairs = []
        self.app.call_from_thread(self._showFlairChoices, flairs)

    def _showFlairChoices(self: Self, flairs: list[tuple[str, str]]) -> None:
        """
            The flairs arrived: they go in their list (if the window is still open).

            Args:
                @flairs: list[tuple[str, str]] -> Text and ID of each flair
        """
        if not self.is_attached:
            return
        select: Select = self.query_one("#flair", Select)
        select.set_options(flairs)
        select.prompt = "Flair" if flairs else "No flairs"
        select.disabled = not flairs

    def on_button_pressed(self: Self, event: Button.Pressed) -> None:
        """
            Cancel closes the window, Post posts.

            Args:
                @event: Button.Pressed -> Which button
        """
        event.stop()
        if event.button.id == "cancel":
            self.app.pop_screen()
        else:
            self._post()

    def _problem(self: Self) -> str | None:
        """
            What's missing or wrong for the chosen kind, as Reddit would refuse it.

            Return:
                str | None -> The problem, None if the post is complete
        """
        kind: str = self.query_one(TabbedContent).active
        if not self.query_one("#title", Input).value.strip():
            return "Write a title"
        if kind == "link" and not re.fullmatch(r"https?://\S+", self.query_one("#url", Input).value.strip()):
            return "Write the address of the link: https://…"
        if kind in FILE_TYPES:
            files: list[str] = ([self.query_one(f"#{kind}File", Input).value.strip()] if kind != "gallery" else
                                [line.strip() for line in self.query_one("#galleryFiles", TextArea).text.splitlines() if line.strip()])
            if kind == "gallery" and not 2 <= len(files) <= 20:
                return "A gallery has from 2 to 20 images"
            wrong: str | None = next((file for file in files if not (os.path.isfile(os.path.expanduser(file))
                                                                     and file.lower().endswith(FILE_TYPES[kind]))), None)
            if wrong is not None:
                return f"Not a file of the right kind ({', '.join(FILE_TYPES[kind])}): {wrong or 'no path'}"
        if kind == "poll" and sum(1 for option in self.query(".option").results(Input) if option.value.strip()) < 2:
            return "A poll needs at least 2 options"
        return None

    def _post(self: Self) -> None:
        # shortcut: only the interface, nothing is sent to Reddit; upgrade when sending is implemented (subreddit.submit…)
        """
            Post: if something is missing it says what; otherwise (sending isn't implemented yet) only a warning,
            then the window closes.
        """
        problem: str | None = self._problem()
        if problem:
            self.query_one("#message", Label).update(problem)
            return
        self.notify("Not sent: creating posts is not implemented yet", severity="warning")
        self.app.pop_screen()
