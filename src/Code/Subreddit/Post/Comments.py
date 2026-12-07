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

from typing import Self, Final
import textwrap
from datetime import datetime
from textual.app import ComposeResult
from textual.widgets import Static
from textual.containers import VerticalScroll, Vertical
from textual.message import Message
from praw.models.comment_forest import CommentForest
from rich.text import Text

def _format_time(utc_timestamp: float) -> str:
    """Converte il timestamp UTC in stringa tipo '2h ago'."""
    delta: float = datetime.utcnow().timestamp() - utc_timestamp
    hours: int = int(delta // 3600)
    if hours < 1:
        return f"{int(delta // 60)}m ago"
    if hours < 24:
        return f"{hours}h ago"
    return f"{hours // 24}d ago"

class CommentBlock(Static):
    """Singolo commento, con indentazione per depth e wrap testo."""
    
    DEFAULT_CSS: Final[str] = """
    CommentBlock {
        height: auto;
        layout: vertical;
    }
    
    CommentBlock:hover {
        background: $boost;
    }
    
    CommentBlock .comment-header {
        height: auto;
    }
    
    CommentBlock .comment-body {
        height: auto;
    }
    
    CommentBlock .comment-footer {
        height: auto;
        padding: 0 0 0 4;
    }
    
    CommentBlock .copy-link-btn {
        width: auto;
        min-width: 15;
        height: 1;
        padding: 0 1;
    }
    """
    
    class Toggled(Message):
        """Message sent when comment is toggled."""
        def __init__(self: Self, comment_block: CommentBlock) -> None:
            self.comment_block: str = comment_block
            super().__init__()
    
    def __init__(self: Self, author: str, body: str, depth: int = 0, time_utc: float | None = None, comment_id: str | None = None, score: int = 0):
        super().__init__()
        self.author: str = author
        self.body: str = body
        self.depth: int = depth
        self.time_utc: float | None = time_utc
        self.comment_id: str = comment_id or f"{author}_{depth}"
        self.collapsed: bool = False
        self.has_replies: bool = False
        self.score: int = score
        self._header_widget: Static | None = None
        self._body_widget: Static | None = None
        self._footer_widget: Horizontal | None = None
        
    def set_has_replies(self, has_replies: bool) -> None:
        """Set whether this comment has replies."""
        self.has_replies: bool = has_replies
        self.refresh()

    def render(self: Self) -> Text:
        """Return a Rich Text object with proper indentation."""
        base_indent: str = "  " * self.depth  # 2 spaces per depth level
        text_indent: str = base_indent + "    "  # Extra 4 spaces for the comment text
        
        # Create the collapse indicator - more visible symbols
        if self.has_replies:
            collapse_indicator: str = "▼ " if not self.collapsed else "▶ "
        else:
            collapse_indicator: str = "• "
        
        # Create header with Rich Text for better control
        text: Text = Text()
        text.append(base_indent)
        
        # Add colored indicator
        if self.has_replies:
            if not self.collapsed:
                text.append("▼ ", style="bold cyan")
            else:
                text.append("▶ ", style="bold cyan")
        else:
            text.append("• ", style="dim")
        
        # Add author
        text.append(self.author, style="bold")
        
        # Add timestamp
        time_str: str = _format_time(self.time_utc) if self.time_utc else ''
        if time_str:
            text.append(f" • {time_str}", style="dim")
        
        text.append("\n")
        
        # If collapsed, show only header
        if self.collapsed:
            return text
        
        # Wrap the body text with proper indentation
        max_width: int = max(40, 76 - self.depth * 2)  # Adjust width based on depth
        
        # Split body into lines and wrap each
        lines: list[str] = self.body.split('\n')
        wrapped_lines: list[str] = []
        for line in lines:
            if line.strip():  # Non-empty line
                wrapped: str = textwrap.fill(
                    line,
                    width=max_width,
                    initial_indent='',
                    subsequent_indent='',
                    break_long_words=False,
                    break_on_hyphens=False
                )
                # Add text indentation to each wrapped line
                for wrapped_line in wrapped.split('\n'):
                    wrapped_lines.append(text_indent + wrapped_line)
            else:  # Empty line
                wrapped_lines.append(text_indent)
        
        body_text: str = "\n".join(wrapped_lines) + "\n"
        
        # Add body to text
        text.append(body_text)
        
        return text
    
    def on_click(self) -> None:
        """Handle click to toggle collapse state."""
        if self.has_replies:
            self.collapsed = not self.collapsed
            self.post_message(self.Toggled(self))
            self.refresh()


class CommentTree(Vertical):
    """Container for a comment and its replies."""
    
    DEFAULT_CSS: Final[str] = """
    CommentTree {
        height: auto;
    }
    
    CommentTree > #reply_container {
        height: auto;
    }
    """
    
    def __init__(self, comment_block: CommentBlock, comment_id: str):
        super().__init__()
        self.comment_block: CommentBlock = comment_block
        self.comment_id: str = comment_id
        self.replies: list[CommentTree] = []
        
    def compose(self) -> ComposeResult:
        """Compose the comment and its replies container."""
        yield self.comment_block
        
    def add_reply(self, reply_tree: CommentTree) -> None:
        """Add a reply to this comment."""
        self.replies.append(reply_tree)
        
    def on_mount(self) -> None:
        """Mount replies after the component is mounted."""
        if self.replies:
            self.comment_block.has_replies = True
            self.comment_block.refresh()
            for reply in self.replies:
                self.mount(reply)
        
    def toggle_replies(self) -> None:
        """Show or hide replies."""
        for reply in self.replies:
            reply.display = not self.comment_block.collapsed


class CommentViewer(VerticalScroll):
    """Widget scrollabile per mostrare tutti i commenti di un post."""
    
    can_focus = True
    
    def __init__(self: Self, commentRoot: CommentForest | None = None, id: str | None = None, classes: str | None = None) -> None:
        super().__init__(id=id, classes=classes)
        self.commentRoot = commentRoot
        self.comment_trees: dict[str, CommentTree] = {}

    def compose(self) -> ComposeResult:
        """Crea i blocchi dei commenti e li aggiunge al container."""
        if not self.commentRoot:
            # Commenti di prova
            for i in range(20):
                comment_id = f"test_{i}"
                block = CommentBlock(
                    f"utente{i}", 
                    f"Questo è un commento di prova numero {i}. Lorem ipsum dolor sit amet, consectetur adipiscing elit. Sed do eiusmod tempor incididunt ut labore et dolore magna aliqua.",
                    depth=i % 3,
                    comment_id=comment_id
                )
                tree = CommentTree(block, comment_id)
                self.comment_trees[comment_id] = tree
                
                # Add some fake replies for testing collapse
                if i % 3 == 0 and i < 15:
                    reply_id = f"test_{i}_reply"
                    reply_block = CommentBlock(
                        f"utente{i+100}",
                        "Questa è una risposta al commento principale.",
                        depth=(i % 3) + 1,
                        comment_id=reply_id
                    )
                    reply_tree = CommentTree(reply_block, reply_id)
                    tree.add_reply(reply_tree)
                
                yield tree
        else:
            # Commenti reali da PRAW
            yield from self._process_comments(self.commentRoot.list())

    def _process_comments(self, comments, depth: int = 0):
        """Processa ricorsivamente i commenti e le loro risposte."""
        for comment in comments:
            if hasattr(comment, "body") and comment.body:
                comment_id = getattr(comment, "id", f"comment_{depth}_{id(comment)}")
                
                # Check if there are valid replies first
                has_valid_replies = False
                reply_trees = []
                if hasattr(comment, "replies") and comment.replies:
                    try:
                        reply_list = list(comment.replies) if hasattr(comment.replies, '__iter__') else []
                        for reply in reply_list:
                            if hasattr(reply, "body") and reply.body:
                                for reply_tree in self._process_comments([reply], depth=depth + 1):
                                    reply_trees.append(reply_tree)
                                    has_valid_replies = True
                    except Exception:
                        pass
                
                # Create comment block with has_replies info
                block = CommentBlock(
                    str(comment.author) if comment.author else "[deleted]", 
                    comment.body, 
                    depth=depth, 
                    time_utc=getattr(comment, "created_utc", None),
                    comment_id=comment_id
                )
                block.has_replies = has_valid_replies
                
                # Create comment tree
                tree = CommentTree(block, comment_id)
                self.comment_trees[comment_id] = tree
                
                # Add the collected replies
                for reply_tree in reply_trees:
                    tree.add_reply(reply_tree)
                
                yield tree
    
    def on_comment_block_toggled(self, message: CommentBlock.Toggled) -> None:
        """Handle comment toggle events."""
        # Find the parent CommentTree and toggle its replies
        for tree in self.comment_trees.values():
            if tree.comment_block == message.comment_block:
                tree.toggle_replies()
                break