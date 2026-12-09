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
*                          PyReddit VideoPlayer Source Code                             *
*                                                                                       *
*                                                                                       *
*****************************************************************************************
"""

import atexit
import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import zlib
from base64 import b64encode
from collections import deque
from contextlib import suppress
from multiprocessing.shared_memory import SharedMemory
from typing import Self, Final

from rich.color import Color
from rich.segment import Segment
from rich.style import Style
from textual import work
from textual.events import Resize
from textual.geometry import Region, Size
from textual.strip import Strip
from textual.timer import Timer
from textual.widget import Widget
from textual.worker import Worker, get_current_worker
from textual_image.renderable import TGPImage

from Widgets.image import CellImage
from Widgets.image.CellImage import kittyCells, kittyCommand, kittyData


VIDEO_FPS: Final[int] = 30          # Frames per second asked to ffmpeg
VIDEO_DITHER: Final[str] = "ed"     # 256 colours: "ed" = truer colours; "bayer" if the dots flicker too much
AUDIO_DELAY: Final[float] = 0.12    # The audio is heard this much after ffmpeg writes it (PulseAudio buffer + PipeWire): tune by ear
SEEK_STEP: Final[int] = 5           # Seconds for every ← →
VOLUME_STEP: Final[float] = 0.1     # 10% for every + -
MAX_VOLUME: Final[float] = 1.5      # 150%
AUDIO_OUTPUT: list[str] = ["-f", "pulse", "-buffer_duration", "100", "-name", "PyReddit", "default"]  # the tests use "null"
KITTY_MAX_HEIGHT: Final[int] = 720     # kitty: frames at most this tall, kitty enlarges them to the cells (more costs CPU, not quality)
KITTY_INLINE_HEIGHT: Final[int] = 360  # kitty without shared memory (SSH...): every frame goes through the terminal, so smaller
SHM_IN_FLIGHT: Final[int] = 8          # shared memory: frames kitty may still have to read (a few MB of RAM each)

# ffmpeg's rgb8: one byte per pixel, (msb) 3 bits red, 3 green, 2 blue (lsb)
COLORS: Final[list[Color]] = [Color.from_rgb((i >> 5) * 255 // 7, (i >> 2 & 7) * 255 // 7, (i & 3) * 255 // 3) for i in range(256)]
# (pixel above, pixel below) -> its cell, made once and reused: at most 65536. No new objects per frame means
# far fewer garbage collector runs (each one stopped the video)
_cells: dict[int, Segment] = {}

# A paused ffmpeg (SIGSTOP) never notices that PyReddit closed: kill them all on exit
_running: set[subprocess.Popen] = set()
atexit.register(lambda: [process.kill() for process in _running if process.poll() is None])


def frameStrips(frame: bytes, width: int, rows: int, left: int, pad: Style) -> list[Strip]:
    """
        Turns a frame into lines of '▄': the pixel above is the background, the one below the text.

        Args:
            @frame: bytes -> The frame from ffmpeg: width x rows*2 pixels, one byte each (rgb8)
            @width: int -> Frame width in pixels (= cells)
            @rows: int -> Frame height in cells (2 pixels each)
            @left: int -> Blank cells before the frame, to center it
            @pad: Style -> Style of the blank cells
        Return:
            list[Strip] -> One Strip per line of the frame
    """
    lines: list[Strip] = []
    for y in range(rows):
        above: bytes = frame[2 * y * width:(2 * y + 1) * width]
        below: bytes = frame[(2 * y + 1) * width:(2 * y + 2) * width]
        segments: list[Segment] = [Segment(" " * left, pad)]
        for a, b in zip(above, below):
            cell: Segment | None = _cells.get(a << 8 | b)
            if cell is None:
                cell = _cells[a << 8 | b] = Segment("▄", Style(color=COLORS[b], bgcolor=COLORS[a]))
            segments.append(cell)
        lines.append(Strip(segments, left + width))
    return lines


def probe(url: str) -> dict:
    """
        Reads streams, duration and start time of a video with ffprobe.

        Args:
            @url: str -> File path or URL (HLS too)
        Return:
            dict -> ffprobe's JSON: "streams" (index, codec_type, width, height) and "format" (duration, start_time)
        Raises:
            RuntimeError -> If ffprobe can't read it
    """
    result: subprocess.CompletedProcess = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=index,codec_type,width,height:format=duration,start_time", "-of", "json", url],
        capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError((result.stderr.strip().splitlines() or ["ffprobe failed"])[-1])
    return json.loads(result.stdout)


def _clock(seconds: float) -> str:
    """
        Formats seconds as minutes:seconds.

        Args:
            @seconds: float -> The time
        Return:
            str -> Like "1:05"
    """
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


class VideoPlayer(Widget):
    """
        A video in the terminal. ffmpeg reads it (streaming too), resizes it to the widget and turns it into 256 colours:
        Python only draws the frames. With kitty the real pixels instead: ffmpeg gives RGB frames and kitty draws them in
        the widget's cells (see _kittySender). The audio goes to PulseAudio from the same ffmpeg, and the frames follow its clock.
        With audio it opens paused on the first frame; without audio (the "GIFs" in mp4) it starts by itself and loops.
        The last line is the status bar: ❚❚ 0:12 / 0:41 · vol 100%
    """

    DEFAULT_CSS: Final[str] = """
    VideoPlayer {
        width: 100%;
        height: 1fr;
    }
    """

    def __init__(self: Self, url: str, id: str | None = None, muted: bool = False) -> None:
        """
            Initialise the video player.

            Args:
                @url: str -> File path or URL of the video (HLS too)
                @id: str | None -> The ID of the widget in the DOM
                @muted: bool -> Start without sound (NSFW posts)
        """
        super().__init__(id=id)
        self.url: str = url
        self.info: dict | None = None            # ffprobe: streams & duration
        self.hasAudio: bool = False
        self.duration: float = 0.0
        self.start: float = 0.0                  # the file's first time: with -copyts ffmpeg counts from here
        self.state: str = "loading"              # loading, stopped (a still frame), playing, paused, ended, error
        self.message: str = "Loading…"
        self.position: float = 0.0               # seconds
        self.volume: float = 1.0
        self.muted: bool = muted
        self.lines: list[Strip] = []             # the frame on screen
        self.process: subprocess.Popen | None = None
        self.generation: int = 0                 # frames of an old ffmpeg (before a seek / resize) are thrown away
        self.frames: deque = deque()             # from the reader thread: (generation, file time, position, frame, shape)
        self.clock: tuple[int, float, float] | None = None  # (generation, wall, t): second t of this ffmpeg is due at wall
        self.timer: Timer | None = None
        self.resizeTimer: Timer | None = None
        self.kittyId: int = 0                    # kitty: the image of the video, every frame replaces it
        self.shape: tuple | None = None          # kitty: the frame shape the cells in self.lines are for
        self.outgoing: deque = deque(maxlen=1)   # kitty: the frame for _kittySender, only the newest
        self.wake: threading.Event = threading.Event()  # kitty: tells _kittySender there is a frame
        self.sender: Worker | None = None

    def on_mount(self: Self) -> None:
        """
            Starts the frame timer (with kitty also the thread that sends the frames) and reads the video's info in a thread.
        """
        self.timer = self.set_interval(1 / VIDEO_FPS, self._tick)
        if CellImage.KITTY:
            self.kittyId = next(TGPImage._image_id_counter)  # shortcut: textual-image's private counter, as ImageViewer; own counter if it changes
            self.sender = self._kittySender()
        self._probe()

    def on_unmount(self: Self) -> None:
        """
            Closes ffmpeg when the widget goes away (post closed). With kitty the sender deletes the image, after its last frame.
        """
        self._stopProcess()
        if self.sender is not None:
            self.sender.cancel()
            self.wake.set()

    @work(thread=True, exit_on_error=False)
    def _probe(self: Self) -> None:
        """
            Thread: checks that ffmpeg exists and reads the video's info, then goes on with _ready (or _fail).
        """
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.app.call_from_thread(self._fail, "ffmpeg not found: install it to play videos")
            return
        try:
            info: dict = probe(self.url)
        except Exception as error:  # network, not a video...: a message instead of a crash
            self.app.call_from_thread(self._fail, f"Video unavailable: {error}")
            return
        self.app.call_from_thread(self._ready, info)

    def _fail(self: Self, message: str) -> None:
        """
            Shows an error in the status bar instead of the video.

            Args:
                @message: str -> What went wrong
        """
        self.state, self.message = "error", message
        self.refresh()

    def _ready(self: Self, info: dict) -> None:
        """
            The info arrived: with audio shows the first frame (paused), without audio starts playing.

            Args:
                @info: dict -> ffprobe's result (see probe)
        """
        if not self.is_attached:  # the post was closed while ffprobe was working
            return
        if not any(s["codec_type"] == "video" and s.get("width") for s in info["streams"]):
            return self._fail("Video unavailable: no video stream")
        self.info = info
        self.hasAudio = any(s["codec_type"] == "audio" for s in info["streams"])
        self.duration = float(info.get("format", {}).get("duration") or 0)
        self.start = float(info.get("format", {}).get("start_time") or 0)
        self.refresh_bindings()  # the volume keys exist only with audio
        self._start(play=not self.hasAudio)  # with audio: paused on the first frame, no sound by surprise

    def _geometry(self: Self) -> tuple[int, int, int, int, int, int]:
        """
            Decides what ffmpeg has to produce for the current widget size.

            Return:
                tuple[int, int, int, int, int, int] -> Stream index to use (the smallest quality that is enough), frame width and
                                                       height in pixels, the cells it covers (columns, rows) and blank cells on the left to center it
        """
        videos: list[dict] = [s for s in self.info["streams"] if s["codec_type"] == "video" and s.get("width")]
        cols, rows = self.size.width, self.size.height - 1  # the last line is the status bar
        cell: Size = CellImage.get_cell_size() if CellImage.KITTY else Size(1, 2)  # half cells: 2 pixels per cell, one above the other
        limit: float = (KITTY_MAX_HEIGHT if CellImage.KITTY_SHM else KITTY_INLINE_HEIGHT) if CellImage.KITTY else float("inf")
        most: float = CellImage.KITTY_MAX_CELLS if CellImage.KITTY else float("inf")  # kitty numbers at most 297 cells per side
        across, down = min(cols, most), min(rows, most)
        # The smallest quality still big enough (HLS has several): in a terminal 1080p is only wasted download
        stream: dict = min((s for s in videos if s["height"] >= min(down * cell.height, limit)), key=lambda s: s["height"],
                           default=max(videos, key=lambda s: s["height"]))
        scale: float = min(across * cell.width / stream["width"], down * cell.height / stream["height"])  # the video fitted in the cells
        width: int = max(1, int(stream["width"] * scale / cell.width))   # cells
        height: int = max(1, int(stream["height"] * scale / cell.height))
        pixels: tuple[int, int] = (width, height * 2)  # half cells: one pixel per cell across, two down
        if CellImage.KITTY:  # never more pixels than the video has, nor than the limit: kitty enlarges them
            factor: float = min(scale, 1, limit / stream["height"])
            pixels = (max(1, int(stream["width"] * factor)), max(1, int(stream["height"] * factor)))
        return stream["index"], *pixels, width, height, (cols - width) // 2

    def _start(self: Self, play: bool) -> None:
        """
            (Re)starts ffmpeg from self.position: to play, or only to show that frame (stopped).

            Args:
                @play: bool -> True to play (audio too), False for a single still frame
        """
        self._stopProcess()
        if self.info is None or self.size.width < 1 or self.size.height < 2:
            return  # not laid out yet: on_resize comes back here
        stream, width, height, cols, rows, left = self._geometry()
        # -threads 1: the multi-threaded h264 decoder holds back ~8 frames (0.26 s behind the audio); alone it's ahead and can wait
        # -copyts: the times of the file. Without it ffmpeg starts audio and video from 0 each on its own,
        # and when the video starts later than the audio (it happens on Reddit) every frame goes with the wrong audio
        # -stats_period: ffmpeg reads the commands on stdin (the volume) once per period: the default 0.5 s delayed the change
        command: list[str] = ["ffmpeg", "-v", "error", "-nostats", "-stats_period", "0.05", "-threads", "1", "-copyts"]
        if play:
            command += ["-re"] + ([] if self.hasAudio else ["-stream_loop", "-1"])  # -re: at the real speed
        if self.position > 0:  # even -ss 0 cuts the audio that comes before the first frame
            command += ["-ss", f"{self.position:.3f}"]
        times, timesEnd = os.pipe()  # ffmpeg writes there the time of every frame
        command += ["-i", self.url, "-map", f"0:{stream}",
                    "-vf", f"fps={VIDEO_FPS},scale={width}:{height}", "-sws_dither", VIDEO_DITHER,
                    "-pix_fmt", "rgb24" if CellImage.KITTY else "rgb8", "-f", "rawvideo", *([] if play else ["-frames:v", "1"]),
                    "-stats_mux_pre", f"pipe:{timesEnd}", "-stats_mux_pre_fmt", "{t}", "pipe:1"]
        clock, clockEnd = os.pipe()
        if play and self.hasAudio:  # ffmpeg writes in clock the time of every piece of audio it sends to the speakers
            command += ["-map", "0:a:0", "-af", f"volume={self._volume():.2f}",
                        "-stats_mux_pre", f"pipe:{clockEnd}", "-stats_mux_pre_fmt", "{t}", *AUDIO_OUTPUT]
        errors = tempfile.TemporaryFile()  # read only if ffmpeg fails: a pipe nobody reads could block it
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                                        pass_fds=(timesEnd, clockEnd))
        os.close(timesEnd)  # ffmpeg has its copies: when it ends, the readers read the end of the pipes
        os.close(clockEnd)
        _running.add(self.process)
        self.state = "playing" if play else "stopped"
        self._read(self.generation, self.process, errors, os.fdopen(times, "rb"), play, (width, height, cols, rows, left))
        self._audioClock(self.generation, clock)
        self.refresh()

    def _stopProcess(self: Self) -> None:
        """
            Kills the running ffmpeg and forgets its frames (the next generation starts clean).
        """
        self.generation += 1
        if self.process is not None and self.process.poll() is None:
            self.process.kill()  # SIGKILL works also on a paused (SIGSTOP) ffmpeg
        self.process = None
        self.frames.clear()

    @work(thread=True, exit_on_error=False)
    def _read(self: Self, generation: int, process: subprocess.Popen, errors, times, play: bool, shape: tuple[int, int, int, int, int]) -> None:
        """
            Thread: reads the frames from ffmpeg, each with its time in the file. Without audio it's also the clock.

            Args:
                @generation: int -> Which ffmpeg this is: frames of an old one are thrown away
                @process: subprocess.Popen -> The ffmpeg process
                @errors: file -> Where ffmpeg writes its errors (read when it ends)
                @times: file -> The pipe where ffmpeg writes the time of every frame
                @play: bool -> False if it's only the still frame
                @shape: tuple[int, int, int, int, int] -> Frame width and height in pixels, the cells it covers (columns, rows), blank cells on the left
        """
        width, height = shape[:2]
        size: int = width * height * (3 if CellImage.KITTY else 1)  # kitty: rgb24, 3 bytes per pixel
        anchor: float | None = None
        t: float = self.start + self.position
        while len(frame := process.stdout.read(size)) == size:
            if not play:  # only the still frame
                self.app.call_from_thread(self._still, generation, frame, shape)
                break
            try:
                t = float(times.readline())  # written before the frame: it's already there
            except ValueError:  # "N/A": one frame after the previous one
                t += 1 / VIDEO_FPS
            if not self.hasAudio:
                # Frame t is due at anchor + t. If it arrives late (network) the anchor moves on with it,
                # if it arrives early (ffmpeg's buffers) it waits: either way the frames keep their distance
                anchor = time.monotonic() - t if anchor is None else max(anchor, time.monotonic() - t)
                self.clock = (generation, anchor, 0.0)
            self.frames.append((generation, t, t - self.start, frame, shape))
        times.close()
        process.wait()
        _running.discard(process)
        errors.seek(0)
        message: str = (errors.read().decode(errors="replace").strip().splitlines() or [""])[-1]
        errors.close()
        self.app.call_from_thread(self._finished, generation, process.returncode, play, message)

    @work(thread=True, exit_on_error=False)
    def _audioClock(self: Self, generation: int, pipe: int) -> None:
        """
            Thread: with audio the clock is the audio itself. Second t of the file is heard AUDIO_DELAY after ffmpeg writes "t".

            Args:
                @generation: int -> Which ffmpeg this is
                @pipe: int -> The pipe where ffmpeg writes the time of every piece of audio it sends to the speakers
        """
        with os.fdopen(pipe, "rb") as lines:
            for line in lines:
                try:
                    self.clock = (generation, time.monotonic() + AUDIO_DELAY, float(line))
                except ValueError:  # "N/A": a piece without time
                    pass

    def _tick(self: Self) -> None:
        """
            Every 1/FPS: shows the newest frame that is due (the older ones are skipped, so it never falls behind).
        """
        # A terminal slower than the frames fills Textual's output queue (30 screens: up to 2 s behind the audio):
        # while the last frame hasn't been written yet, this one is skipped
        # shortcut: reads Textual's private writer queue; if a Textual update renames it, frames aren't skipped anymore
        writer = getattr(self.app._driver, "_writer_thread", None)
        if writer is not None and writer._queue.qsize():
            return
        if self.clock is None or self.clock[0] != self.generation:
            return  # this ffmpeg has no clock yet
        _, wall, ref = self.clock
        now: float = time.monotonic()
        shown: tuple | None = None
        # Frames of an old ffmpeg (seek, resize) go away, the others when they're due
        while self.frames and (self.frames[0][0] != self.generation or wall + self.frames[0][1] - ref <= now):
            item: tuple = self.frames.popleft()
            if item[0] == self.generation:
                shown = item
        if shown is not None:
            _, _, position, frame, shape = shown
            self.position = position % self.duration if self.duration else position  # loops go round
            self._show(frame, shape)

    def _still(self: Self, generation: int, frame: bytes, shape: tuple[int, int, int, int, int]) -> None:
        """
            Shows the still frame (paused, before playing or after a seek).

            Args:
                @generation: int -> Which ffmpeg made it: if it's an old one, nothing happens
                @frame: bytes -> The frame
                @shape: tuple[int, int, int, int, int] -> See _read
        """
        if generation == self.generation and self.is_attached:
            self._show(frame, shape)

    def _show(self: Self, frame: bytes, shape: tuple[int, int, int, int, int]) -> None:
        """
            Puts a frame on screen. Half cells: Textual draws it. kitty: _kittySender sends it, and the text only has
            the cells that point to the image (made again only when the size changes): Textual redraws just the status bar.

            Args:
                @frame: bytes -> The frame from ffmpeg (rgb8, with kitty rgb24)
                @shape: tuple[int, int, int, int, int] -> See _read
        """
        width, height, cols, rows, left = shape
        if not CellImage.KITTY:
            self.lines = frameStrips(frame, cols, rows, left, self.rich_style)
            self.refresh()
            return
        self.outgoing.append((frame, shape))  # replaces the one the sender didn't take in time
        self.wake.set()
        if shape == self.shape:
            self.refresh(Region(0, self.size.height - 1, self.size.width, 1))  # the pixels change in kitty, the time here
            return
        self.shape = shape
        console = self.app.console
        lines = console.render_lines(kittyCells(self.kittyId, cols, rows), console.options.update(width=cols, height=rows))
        self.lines = [Strip([Segment(" " * left, self.rich_style), *line], left + cols) for line in lines]
        self.refresh()

    @work(thread=True, exit_on_error=False, group="kitty")
    def _kittySender(self: Self) -> None:
        """
            Thread, kitty only: sends the frames _show leaves, always the newest (the ones it can't keep up with are skipped).
            On the same computer kitty reads each frame from shared memory, as a new image in the same cells: one message,
            no gap. Otherwise (SSH...) the frames go through the terminal, compressed and in pieces: the first one is a new
            image, the next ones only change its pixels, so kitty keeps showing the old ones until the new are all there
            (a new image would vanish from the first piece to the last: a flash at every frame). At the end it deletes the image.
        """
        worker: Worker = get_current_worker()
        sent: deque[SharedMemory] = deque()  # frames in shared memory, oldest first: kitty removes each one once read
        missed: int = 0                      # of those, how many in a row kitty never read
        inline: tuple | None = None          # the shape of the image kitty got through the terminal: the next frames only change it

        def forget() -> None:
            while sent:  # what kitty didn't read goes away (what it read is already gone)
                with suppress(FileNotFoundError):
                    sent.popleft().unlink()

        while not worker.is_cancelled:
            if not self.wake.wait(1):
                continue
            self.wake.clear()
            try:
                frame, shape = self.outgoing.popleft()
            except IndexError:  # already sent
                continue
            width, height, cols, rows, _ = shape
            keys: dict = dict(a="T", U=1, i=self.kittyId, p=1, c=cols, r=rows, f=24, s=width, v=height)  # image and its place
            memory: SharedMemory | None = None
            if CellImage.KITTY_SHM:
                try:
                    memory = SharedMemory(create=True, size=len(frame), track=False)  # track=False: kitty removes it, not Python
                except OSError:  # /dev/shm full or missing: through the terminal from now on
                    CellImage.KITTY_SHM = False
            if memory is None:
                if shape == inline:  # r=1: the frame to change (the only one), X=1: its pixels replaced, not blended
                    kittyData(zlib.compress(frame, 1), a="f", r=1, X=1, i=self.kittyId, f=24, s=width, v=height, o="z")
                else:  # first frame or new size: a new image (and its place)
                    kittyData(zlib.compress(frame, 1), o="z", **keys)
                    inline = shape
                continue
            memory.buf[:len(frame)] = frame
            memory.close()
            sent.append(memory)
            kittyCommand(t="s", payload=b64encode(f"/{memory.name}".encode()).decode(), **keys)
            if len(sent) > SHM_IN_FLIGHT:  # kitty had all the time to read the oldest one
                try:
                    sent.popleft().unlink()  # still there: kitty didn't read it
                    missed += 1
                except FileNotFoundError:  # read and removed by kitty
                    missed = 0
                if missed == SHM_IN_FLIGHT:  # kitty doesn't read them (tmux attached from another computer...): never fills the RAM
                    CellImage.KITTY_SHM = False
                    forget()
        forget()
        kittyCommand(a="d", d="I", i=self.kittyId)  # uppercase I: kitty also frees the data

    def _finished(self: Self, generation: int, code: int, play: bool, message: str) -> None:
        """
            ffmpeg ended: the video is over, or it failed (then the error is shown).

            Args:
                @generation: int -> Which ffmpeg ended: if we stopped it ourselves (seek, resize, close) nothing happens
                @code: int -> ffmpeg's exit code
                @play: bool -> False if it was only the still frame
                @message: str -> ffmpeg's last error line
        """
        if generation != self.generation or not play or not self.is_attached:
            return  # stopped by us (seek, resize, close) or just the still frame
        if code:
            self._fail(f"Video unavailable: {message or f'ffmpeg exited with {code}'}")
        else:
            self.state, self.position, self.process = "ended", self.duration, None
            self.refresh()

    def togglePause(self: Self) -> None:
        """
            Space: play / pause. Pausing stops ffmpeg itself (SIGSTOP): audio and video stop together.
        """
        if self.state == "playing":
            self.process.send_signal(signal.SIGSTOP)
            self.state = "paused"
        elif self.state == "paused":
            self.process.send_signal(signal.SIGCONT)
            self.state = "playing"
        elif self.state in ("stopped", "ended"):
            if self.state == "ended":
                self.position = 0
            self._start(play=True)
        self.refresh()

    def seek(self: Self, seconds: float) -> None:
        """
            ← →: a new ffmpeg from the new position (playing if it was playing, otherwise only that frame).

            Args:
                @seconds: float -> How much to move: negative goes back
        """
        if self.info is None or self.state in ("loading", "error"):
            return
        self.position = min(max(self.position + seconds, 0), max(self.duration - 0.5, 0))
        self._start(play=self.state == "playing")

    def _volume(self: Self) -> float:
        """
            The volume ffmpeg has to use.

            Return:
                float -> 0 if muted, otherwise the volume (1 = 100%)
        """
        return 0.0 if self.muted else self.volume

    def changeVolume(self: Self, step: int) -> None:
        """
            + -: changes the volume of VOLUME_STEP, between 0 and MAX_VOLUME.

            Args:
                @step: int -> +1 louder, -1 quieter
        """
        self.volume = round(min(max(self.volume + step * VOLUME_STEP, 0), MAX_VOLUME), 2)
        self._sendVolume()

    def toggleMute(self: Self) -> None:
        """
            m: mute / unmute (the volume is kept).
        """
        self.muted = not self.muted
        self._sendVolume()

    def _sendVolume(self: Self) -> None:
        # ffmpeg's 'c' command changes the volume filter while it plays: no restart, no gap in the video
        """
            Tells ffmpeg the new volume while it plays (no restart): the next start uses it anyway.
        """
        if self.process is not None and self.process.poll() is None and self.hasAudio and self.state in ("playing", "paused"):
            try:
                self.process.stdin.write(f"cvolume -1 volume {self._volume():.2f}\n".encode())
                self.process.stdin.flush()
            except OSError:  # ffmpeg ended in the meantime: the next start uses the new volume anyway
                pass
        self.refresh()

    def on_resize(self: Self, event: Resize) -> None:
        # Resizing the terminal sends many events: ffmpeg restarts once, when it's over
        """
            The widget changed size: restarts ffmpeg once the resizing is over (0.2 s without changes).

            Args:
                @event: Resize -> Textual's resize event
        """
        if self.resizeTimer is not None:
            self.resizeTimer.stop()
        self.resizeTimer = self.set_timer(0.2, self._resized)

    def _resized(self: Self) -> None:
        """
            Restarts ffmpeg with the new size, from the same position and in the same state.
        """
        if self.info is None or self.state == "error":
            return
        if self.state == "ended":
            self.position = max(self.duration - 0.5, 0)
        self._start(play=self.state == "playing" or (self.state == "loading" and not self.hasAudio))

    def _status(self: Self) -> str:
        """
            The text of the status bar.

            Return:
                str -> Like "❚❚ 0:12 / 0:41 · vol 100%", or the loading / error message"
        """
        if self.state in ("loading", "error"):
            return self.message
        icon: str = {"playing": "❚❚", "paused": "▶", "stopped": "▶", "ended": "■"}[self.state]  # what space does, like a player's button
        sound: str = (" · muted" if self.muted else f" · vol {self.volume:.0%}") if self.hasAudio else " · loop"
        hint: str = " · space: play" if self.state in ("stopped", "ended") else ""
        return f"{icon} {_clock(self.position)} / {_clock(self.duration)}{sound}{hint}"

    def render_line(self: Self, y: int) -> Strip:
        """
            Textual asks one line of the widget at a time: the frame (centered) and, at the bottom, the status bar.

            Args:
                @y: int -> The line to draw
            Return:
                Strip -> The line
        """
        width: int = self.size.width
        if y == self.size.height - 1:
            return Strip([Segment(f" {self._status()}", self.rich_style)]).crop_extend(0, width, self.rich_style)
        top: int = (self.size.height - 1 - len(self.lines)) // 2  # the frame in the middle
        if 0 <= y - top < len(self.lines):
            return self.lines[y - top].crop_extend(0, width, self.rich_style)
        return Strip.blank(width, self.rich_style)
