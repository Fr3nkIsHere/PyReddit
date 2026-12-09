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
*                            PyReddit Save Popup Source Code                            *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""

from pathlib import Path
from typing import Final, Iterable, Self

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import DirectoryTree, Input, Label
from textual.widgets.directory_tree import DirEntry
from textual.widgets.tree import TreeNode

from Widgets.Screen import Popup


def _shown(folder: Path) -> str:
    """
        A folder as it's written for people: the home as ~.

        Args:
            @folder: Path -> The folder
        Return:
            str -> e.g. ~/Immagini/Cats
    """
    home: Path = Path.home()
    return "~" + str(folder)[len(str(home)):] if folder == home or home in folder.parents else str(folder)


def _validName(name: str) -> bool:
    """
        A name a file or folder can have (one level: no / inside, not . or ..).

        Args:
            @name: str -> The name
        Return:
            bool -> True if it can be used
    """
    return bool(name) and "/" not in name and "\0" not in name and name not in (".", "..")


class FolderTree(DirectoryTree):
    """
        What's in a folder, as in a file manager: folders first, then files, without the hidden ones.
        Enter on a folder goes into it (see SavePopup), it doesn't open it under itself.
    """

    def __init__(self: Self, path: Path) -> None:
        """
            Initialise the list.

            Args:
                @path: Path -> The folder shown
        """
        super().__init__(path)
        self.show_root = False   # only its content
        self.auto_expand = False  # Enter goes into the folder: no need to open it here first
        self.cameFrom: str | None = None  # going up: the folder it came from, where the cursor starts

    def _populate_node(self: Self, node: TreeNode[DirEntry], content: Iterable[Path]) -> None:
        # shortcut: DirectoryTree's private method (textual 8.2.8, pinned in requirements.txt); if it changes, the cursor starts on no line (↓ goes to the first)
        """
            The content of the folder arrived: the cursor goes on the first line (without the folder itself on top,
            Textual leaves it on none) or, going up, on the folder it came from.

            Args:
                @node: TreeNode[DirEntry] -> The folder
                @content: Iterable[Path] -> What's in it
        """
        super()._populate_node(node, content)
        if node is self.root and node.children:
            names: list[str] = [child.data.path.name for child in node.children]
            self.cursor_line = names.index(self.cameFrom) if self.cameFrom in names else 0

    def filter_paths(self: Self, paths: Iterable[Path]) -> Iterable[Path]:
        """
            Without the hidden files and folders (the ones starting with a dot).

            Args:
                @paths: Iterable[Path] -> What's in the folder
            Return:
                Iterable[Path] -> What's shown
        """
        return [path for path in paths if not path.name.startswith(".")]


class SavePopup(Popup[Path]):
    """
        A small file manager to choose where to save a file: on top the folder it goes in, then what's in it
        (↑ ↓, Enter goes into a folder, on a file takes its name, Backspace goes to the folder above), the name of
        the file (Tab, already written: it can be changed) and Enter saves. Ctrl+N creates a folder. If a file with
        that name exists it asks first: Enter again replaces it. It gives back the whole path (dismiss).
    """

    DEFAULT_CSS: Final[str] = """
    SavePopup {
        #save {
            width: 90;
            max-width: 100%;
        }
        FolderTree {
            height: 16;
            background: $surface;
        }
        #where {
            text-style: bold;
        }
        #newFolder {
            display: none;
        }
        #message {
            width: 100%;  # here and in the hint: on a narrow terminal two lines instead of a cut
            height: auto;
            color: $text-muted;
            &.-error {
                color: $error;
            }
        }
        .hint {
            width: 100%;
            color: $text-muted;
        }
    }
    """

    BINDINGS = [
        Binding("escape", "close", "Close"),  # with the new folder box open it closes only that
        Binding("backspace", "up", "Folder above"),  # in the text boxes Backspace deletes a letter (theirs comes first)
        Binding("ctrl+n", "newFolder", "New folder"),
    ]

    def __init__(self: Self, folder: Path, name: str, title: str) -> None:
        """
            Initialise the window.

            Args:
                @folder: Path -> Where it starts
                @name: str -> The name of the file, ready to be changed
                @title: str -> The title of the box ("Save image", "Save video")
        """
        super().__init__()
        self.folder: Path = folder
        self.fileName: str = name
        self.boxTitle: str = title
        self.replacing: Path | None = None  # the existing file Enter asked about: Enter again replaces it

    def compose(self: Self) -> ComposeResult:
        """
            The box: the folder, its content, the new folder box (hidden), the name, the message line and the keys.

            Return:
                ComposeResult -> The widgets
        """
        with Vertical(id="save", classes="box") as box:
            box.border_title = self.boxTitle
            yield Label(_shown(self.folder), id="where")
            yield FolderTree(self.folder)
            yield Input(placeholder="Name of the new folder", id="newFolder")
            yield Input(self.fileName, placeholder="Name of the file", id="name")
            yield Label(id="message")
            yield Label("Enter: open / save · Backspace: up · Tab: name · Ctrl+N: new folder · Esc: cancel", classes="hint")

    def on_mount(self: Self) -> None:
        """
            The cursor starts on the content of the folder.
        """
        self.query_one(FolderTree).focus()

    def _message(self: Self, text: str, error: bool = False) -> None:
        """
            Writes in the message line.

            Args:
                @text: str -> The message ("" clears it)
                @error: bool -> True: in red
        """
        message: Label = self.query_one("#message", Label)
        message.update(text)
        message.set_class(error, "-error")

    def _go(self: Self, folder: Path, cameFrom: str | None = None) -> None:
        """
            Goes into a folder: it's where the file will be saved.

            Args:
                @folder: Path -> The folder
                @cameFrom: str | None -> Going up, the folder it came from: the cursor starts on it
        """
        self.folder = folder
        tree: FolderTree = self.query_one(FolderTree)
        tree.cameFrom = cameFrom
        tree.path = folder
        self.query_one("#where", Label).update(_shown(folder))
        self.replacing = None
        self._message("")

    def on_directory_tree_directory_selected(self: Self, event: DirectoryTree.DirectorySelected) -> None:
        """
            Enter (or a click) on a folder: goes into it.

            Args:
                @event: DirectoryTree.DirectorySelected -> The folder
        """
        event.stop()
        self._go(event.path)

    def on_directory_tree_file_selected(self: Self, event: DirectoryTree.FileSelected) -> None:
        """
            Enter (or a click) on a file: its name goes in the name box (to replace it), with the cursor there.

            Args:
                @event: DirectoryTree.FileSelected -> The file
        """
        event.stop()
        name: Input = self.query_one("#name", Input)
        name.value = event.path.name
        name.focus()

    def action_up(self: Self) -> None:
        """
            Backspace: the folder above.
        """
        self._go(self.folder.parent, self.folder.name)  # above / there's / again

    def action_newFolder(self: Self) -> None:
        """
            Ctrl+N: the box for the name of a new folder, here.
        """
        box: Input = self.query_one("#newFolder", Input)
        box.value = ""
        box.display = True
        box.focus()

    def action_close(self: Self) -> None:
        """
            Esc: closes the new folder box if it's open, otherwise the window (nothing is saved).
        """
        box: Input = self.query_one("#newFolder", Input)
        if box.display:
            box.display = False  # Textual moves the cursor back to the list
        else:
            self.app.pop_screen()

    def on_input_changed(self: Self, event: Input.Changed) -> None:
        """
            The name changed: the message (and the question about replacing) was for the old one.

            Args:
                @event: Input.Changed -> The box
        """
        if event.input.id == "name":
            self.replacing = None
            self._message("")

    def on_input_submitted(self: Self, event: Input.Submitted) -> None:
        """
            Enter in a box: in the new folder one it creates the folder and goes into it; in the name one it saves
            (it asks first if the file exists).

            Args:
                @event: Input.Submitted -> The box and what's written in it
        """
        event.stop()
        name: str = event.value.strip()
        if not _validName(name):
            self._message("Not a valid name", True)
            return
        if event.input.id == "newFolder":
            try:
                (self.folder / name).mkdir()
            except OSError as error:  # it exists, no permission...
                self._message(f"Could not create the folder: {error.strerror or error}", True)
                return
            event.input.display = False  # the cursor goes back to the list
            self._go(self.folder / name)
            return
        target: Path = self.folder / name
        if target.is_dir():
            self._message(f"{name} is a folder: choose another name", True)
        elif target.exists() and self.replacing != target:
            self.replacing = target
            self._message(f"{name} already exists: Enter again to replace it", True)
        else:
            self.dismiss(target)
