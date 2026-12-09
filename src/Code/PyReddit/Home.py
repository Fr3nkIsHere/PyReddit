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
*                               PyReddit Home Source Code                               *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""

from datetime import datetime
from typing import Self, Final, Iterator

from PIL import Image
from praw import Reddit
from praw.models import Submission, Subreddit
from rich.console import Group
from rich.table import Table
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from Widgets.image.CellImage import CoverImage
from Code.Subreddit.Post.Comments import NAVIGATE
from Code.Subreddit.Subreddit import POSTS_PER_PAGE, SORTS, PostFeed, SubredditViewer, _image, compactNumber, mutedSubreddits


FEEDS: Final[dict[str, str]] = {"home": "Home", "popular": "Popular", "all": "All"}  # on the left; Home: the posts of your subreddits
HOME_SORTS: Final[dict[str, bool]] = {"best": False, "hot": False, "new": False, "top": True, "rising": False}  # Home's orders, as on Reddit (True: with a period)


class FeedList(OptionList):
    """
        On the left of the home: the feeds and, below, your subreddits. Enter shows a feed or opens a subreddit.
    """

    BINDINGS = [
        Binding("up", "cursor_up", "Previous", group=NAVIGATE),
        Binding("down", "cursor_down", "Next", group=NAVIGATE),
        Binding("enter", "select", "Open"),
        Binding("tab", "app.focus_next", "Posts"),
    ]


class Home(PostFeed):
    """
        The first screen, like Reddit's home: on the left the feeds (Home: the posts of your subreddits, Popular,
        All) and your subreddits; in the middle the posts of the feed, each with its subreddit (o changes the order,
        see PostFeed); on the right your profile. Enter on a feed shows it, on a subreddit opens it; / searches in
        all of Reddit (Esc goes back to the feed). The subreddits muted in PyReddit (m in their screen) are left out
        of the feeds and of the searches.
    """

    AUTO_FOCUS = "PostList"  # the posts at the start, not the feeds (the first in the screen)
    HORIZONTAL_BREAKPOINTS = [(0, "-narrow"), (110, "-wide")]  # under 110 columns no profile: the posts keep their room
    SHOW_SUBREDDIT = True

    DEFAULT_CSS: Final[str] = """
    Home {
        FeedList {
            width: 26;
            height: 1fr;
        }
        #profile {
            width: 30;
            height: auto;
            padding: 1 1 0 1;
            border: tall $border-blurred;  /* like the lists next to it */
            border-title-color: $text;     /* u/name: it never has the focus that would light it */
            border-title-style: bold;
        }
        #avatar {
            width: 10;
            height: 5;  /* with cells twice as tall as wide, a square */
        }
        #me {
            padding-top: 1;
        }
        &.-narrow #profile {
            display: none;
        }
    }
    """

    def __init__(self: Self) -> None:
        """
            Initialise the home on the Home feed: everything downloads after it opens, in threads.
        """
        super().__init__(FEEDS["home"], "Reddit", HOME_SORTS)
        self.feed: str = "home"                      # the feed in the middle, one of FEEDS
        self.communities: dict[str, Subreddit] = {}  # your subreddits, by their option in the list on the left
        self.feedList: FeedList = FeedList(*(Option(self._feedName(feed), id=feed) for feed in FEEDS))
        self.feedList.border_title = "Feeds"
        self.avatar: CoverImage = CoverImage(id="avatar")
        self.me: Static = Static(id="me")
        self.profile: Vertical = Vertical(self.avatar, self.me, id="profile")
        self.profile.border_title = "Profile"

    def compose(self: Self) -> ComposeResult:
        """
            Header and Footer; the feeds, the posts and the profile side by side; at the bottom the loading bar.

            Return:
                ComposeResult -> The widgets
        """
        yield from super().compose()
        with Horizontal():
            yield self.feedList
            yield self.postList
            yield self.profile
        yield self.loadingBar  # last: at the bottom, above the Footer

    def on_mount(self: Self) -> None:
        """
            Starts all the downloads together: your profile, your subreddits and the first page of Home.
        """
        self.loadingBar.start("profile")
        self._loadProfile()
        self.loadingBar.start("subreddits")
        self._loadCommunities()
        self._reload()

    def _feedName(self: Self, feed: str) -> str:
        """
            A feed in the list on the left: ▸ before the one in the middle.

            Args:
                @feed: str -> The feed, one of FEEDS
            Return:
                str -> Its row
        """
        return f"{'▸' if feed == self.feed else ' '} {FEEDS[feed]}"

    @work(thread=True)
    def _loadProfile(self: Self) -> None:
        """
            Thread: your name, karma and cake day, then your avatar.
        """
        try:
            me = self.app.redditIstance.user.me()
            profile: dict = {"name": me.name, "posts": me.link_karma, "comments": me.comment_karma,
                             "karma": getattr(me, "total_karma", me.link_karma + me.comment_karma),
                             "created": me.created_utc, "avatar": getattr(me, "icon_img", "")}
        except Exception as error:  # network, or not logged in (me() is None)
            self.app.call_from_thread(self._failed, "profile", f"Could not load your profile: {error}")
            return
        self.app.call_from_thread(self._showProfile, profile)
        if profile["avatar"]:
            self.app.call_from_thread(self.loadingBar.start, "avatar")
            try:
                image: Image.Image | None = _image(profile["avatar"])
            except Exception:  # not downloadable or not an image: the space stays empty
                image = None
            self.app.call_from_thread(self._showImage, self.avatar, "avatar", image)

    def _showProfile(self: Self, profile: dict) -> None:
        """
            Your profile arrived: u/name on the box and, below the avatar, the karma (all, of the posts, of the
            comments) and the cake day.

            Args:
                @profile: dict -> name, karma, posts, comments, created (the day of the account, UNIX) and avatar
        """
        karma: Table = Table.grid(padding=(0, 3))
        karma.add_row(Text(compactNumber(profile["posts"]), "bold"), Text(compactNumber(profile["comments"]), "bold"))
        karma.add_row(Text("Post karma", "dim"), Text("Comment karma", "dim"))
        born: datetime = datetime.fromtimestamp(profile["created"])
        self.profile.border_title = f"u/{profile['name']}"
        self.me.update(Group(Text(f"{compactNumber(profile['karma'])} karma", "bold"), "", karma, "",
                             Text.assemble("🎂 ", (f"{born.day} {born:%b %Y}", "bold"), ("  Cake day", "dim"))))
        self.loadingBar.done("profile")

    @work(thread=True)
    def _loadCommunities(self: Self) -> None:
        """
            Thread: the subreddits you joined, in alphabetical order (the users you follow aren't there, Reddit lists them too).
        """
        try:
            communities: list[Subreddit] = sorted(
                (subreddit for subreddit in self.app.redditIstance.user.subreddits(limit=None) if subreddit.subreddit_type != "user"),
                key=lambda subreddit: subreddit.display_name.lower())
        except Exception as error:  # network...
            self.app.call_from_thread(self._failed, "subreddits", f"Could not load your subreddits: {error}")
            return
        self.app.call_from_thread(self._showCommunities, communities)

    def _showCommunities(self: Self, communities: list[Subreddit]) -> None:
        """
            Your subreddits arrived: below the feeds, under their title.
            shortcut: the list is read once, joining / leaving a subreddit meanwhile (j) shows only when the app starts again

            Args:
                @communities: list[Subreddit] -> The subreddits (PRAW), already downloaded: their screen doesn't ask again
        """
        self.communities = {f"r/{subreddit.display_name}": subreddit for subreddit in communities}
        if communities:
            self.feedList.add_options([None, Option(Text("Your communities", "bold"), disabled=True),  # disabled: ↑ ↓ skip it
                                       *(Option(f"  {name}", id=name) for name in self.communities)])
        self.loadingBar.done("subreddits")

    def on_option_list_option_selected(self: Self, event: OptionList.OptionSelected) -> None:
        """
            Enter (or a click) on the left: a feed goes in the middle, a subreddit opens (on a post: PostFeed's,
            Textual calls it too).

            Args:
                @event: OptionList.OptionSelected -> The chosen feed, subreddit or post
        """
        if event.option_list is not self.feedList:
            return
        if event.option_id in FEEDS:
            self._showFeed(event.option_id)
        else:
            self.app.push_screen(SubredditViewer(self.communities[event.option_id]))

    def _showFeed(self: Self, feed: str) -> None:
        """
            A feed in the middle, from its first page in its first order (Best for Home, Hot for the others);
            a search shown closes.

            Args:
                @feed: str -> The feed, one of FEEDS
        """
        self.feed, self.where = feed, FEEDS[feed]
        self.sorts = HOME_SORTS if feed == "home" else SORTS
        self.sort, self.period, self.searchQuery = next(iter(self.sorts)), None, None
        for name in FEEDS:
            self.feedList.replace_option_prompt(name, self._feedName(name))
        self._reload()

    def check_action(self: Self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """
            Esc only closes a search: the home is the first screen, there's nothing behind it.

            Args:
                @action: str -> The action of the key
                @parameters: tuple[object, ...] -> Its parameters
            Return:
                bool | None -> True active, False hidden
        """
        return False if action == "back" else super().check_action(action, parameters)

    def _listing(self: Self) -> Iterator[Submission]:
        """
            The posts of the feed in the order now or, during a search, the results in all of Reddit; without the
            subreddits muted in PyReddit.

            Return:
                Iterator[Submission] -> The posts from the first, without limit
        """
        reddit: Reddit = self.app.redditIstance
        options: dict = {"limit": None, "request_limit": POSTS_PER_PAGE,  # one page per request: the first comes sooner
                         "params": {"sr_detail": True}}  # sr_detail: each post comes with its subreddit's icon
        if self.searchQuery is not None:  # r/all: PRAW doesn't restrict the search to one subreddit
            posts = reddit.subreddit("all").search(self.searchQuery, sort=self.sort, time_filter=self.period or "all", **options)
        else:
            source = reddit.front if self.feed == "home" else reddit.subreddit(self.feed)
            posts = getattr(source, self.sort)(**options, **({"time_filter": self.period} if self.period else {}))
        muted: set[str] = mutedSubreddits()
        # shortcut: a subreddit muted meanwhile (m in its screen) leaves the list only when it starts again (o, /, Esc, a feed)
        # filter, not a generator: after a network error the next page can try again (a generator would be over)
        return filter(lambda post: post.subreddit.display_name.lower() not in muted, posts)
