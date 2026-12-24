import os, re, sys
from PySide6.QtCore import Qt, QUrl, QTimer, QSettings, QSizeF, QEvent
from PySide6.QtGui import QShortcut, QKeySequence, QColor, QPainter
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QMediaMetaData
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import *

EXTS = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv", ".m4v", ".mpg", ".mpeg", ".ts", ".3gp", ".mp3")
SPEEDS = ["0.25", "0.5", "0.75", "1.0", "1.25", "1.5", "1.75", "2.0", "2.5", "3.0"]

def register():
    """Add the built .exe to the Windows 'Open with' list (current user only)."""
    import winreg, ctypes
    def put(key, name, value):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Software\\Classes\\" + key) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
    command = f'"{sys.executable}" "%1"'
    app = r"Applications\MyPlayer.exe"
    put(app, "FriendlyAppName", "MyPlayer")
    put(app + r"\shell\open\command", "", command)
    put(r"MyPlayer.video\shell\open\command", "", command)
    for ext in EXTS:
        put(app + r"\SupportedTypes", ext, "")
        put(ext + r"\OpenWithProgids", "MyPlayer.video", "")
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)

def clock(ms):
    m, s = divmod(ms // 1000, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m:02}:{s:02}"

class SeekBar(QSlider):
    def mousePressEvent(self, e):  # click anywhere to jump there
        v = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(e.position().x()), self.width())
        self.setValue(v)
        self.sliderMoved.emit(v)
        super().mousePressEvent(e)

class Player(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(960, 600)
        self.setAcceptDrops(True)
        self.path, self.files, self.subs, self.resume, self.loop = None, [], [], 0, False
        self.store = QSettings("MyPlayer", "MyPlayer")

        self.scene = QGraphicsScene(self)
        self.video = QGraphicsVideoItem()
        self.scene.addItem(self.video)
        self.view = QGraphicsView(self.scene)
        self.view.setBackgroundBrush(QColor("black"))
        self.view.setFrameShape(QFrame.NoFrame)
        self.view.setRenderHint(QPainter.SmoothPixmapTransform)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view.setFocusPolicy(Qt.NoFocus)
        self.view.viewport().setMouseTracking(True)
        self.view.viewport().installEventFilter(self)
        self.caption = QLabel(self.view)  # external .srt text
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setWordWrap(True)
        self.caption.setStyleSheet("color:white; background:rgba(0,0,0,160); font-size:22px; padding:4px;")
        self.caption.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.caption.hide()

        self.audio = QAudioOutput(self)
        self.media = QMediaPlayer(self)
        self.media.setAudioOutput(self.audio)
        self.media.setVideoOutput(self.video)

        self.seek = SeekBar(Qt.Horizontal)
        self.seek.setFocusPolicy(Qt.NoFocus)
        self.seek.sliderMoved.connect(self.media.setPosition)
        self.time = QLabel("00:00 / 00:00")
        row = QHBoxLayout()
        def button(text, action, tip):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda: action())
            row.addWidget(b)
            return b
        button("Open", self.choose, "Open (O)")
        button("⏮", lambda: self.step(-1), "Previous (P)")
        self.play_btn = button("▶", self.toggle, "Play/Pause (Space)")
        button("⏭", lambda: self.step(1), "Next (N)")
        row.addWidget(self.time)
        row.addStretch()
        self.speed = QComboBox()
        self.speed.addItems([s + "x" for s in SPEEDS])
        self.speed.setCurrentText("1.0x")
        self.speed.setFocusPolicy(Qt.NoFocus)
        self.speed.currentTextChanged.connect(lambda t: self.media.setPlaybackRate(float(t[:-1])))
        row.addWidget(self.speed)
        button("Audio", self.audio_menu, "Audio track")
        button("Subtitles", self.sub_menu, "Subtitles")
        self.loop_btn = button("Loop: off", self.toggle_loop, "Loop (L)")
        button("📷", self.screenshot, "Screenshot (S)")
        button("⛶", self.fullscreen, "Fullscreen (F)")
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(100)
        self.volume.setFocusPolicy(Qt.NoFocus)
        self.volume.valueChanged.connect(lambda v: self.audio.setVolume(v / 100))
        self.volume.setValue(int(self.store.value("volume", 80)))
        row.addWidget(self.volume)

        self.bar = QWidget()
        col = QVBoxLayout(self.bar)
        col.addWidget(self.seek)
        col.addLayout(row)
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.bar)
        self.setCentralWidget(root)

        self.hide_timer = QTimer(self, singleShot=True, interval=2500)
        self.hide_timer.timeout.connect(lambda: self.isFullScreen() and self.bar.hide())
        self.media.positionChanged.connect(self.on_position)
        self.media.durationChanged.connect(lambda d: self.seek.setRange(0, d))
        self.media.mediaStatusChanged.connect(self.on_status)
        self.media.playbackStateChanged.connect(
            lambda s: self.play_btn.setText("⏸" if s == QMediaPlayer.PlayingState else "▶"))
        self.media.errorOccurred.connect(lambda _, msg: QMessageBox.warning(self, "Cannot play", msg))

        keys = {"Space": self.toggle, "Left": lambda: self.jump(-5), "Right": lambda: self.jump(5),
                "Up": lambda: self.volume.setValue(self.volume.value() + 5),
                "Down": lambda: self.volume.setValue(self.volume.value() - 5),
                "M": lambda: self.audio.setMuted(not self.audio.isMuted()),
                "[": lambda: self.change_speed(-1), "]": lambda: self.change_speed(1),
                "F": self.fullscreen, "Esc": self.leave_fullscreen, "O": self.choose,
                "N": lambda: self.step(1), "P": lambda: self.step(-1),
                "L": self.toggle_loop, "S": self.screenshot}
        for key, action in keys.items():
            QShortcut(QKeySequence(key), self, activated=action)

    def open(self, path):
        self.save_position()
        self.path = os.path.abspath(path)
        folder = os.path.dirname(self.path)
        self.files = sorted(os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(EXTS))
        self.resume = int(self.store.value("pos/" + self.key(), 0))
        self.subs = []
        srt = os.path.splitext(self.path)[0] + ".srt"
        if os.path.exists(srt):
            self.load_srt(srt)
        self.setWindowTitle(os.path.basename(path) + " - MyPlayer")
        self.media.setSource(QUrl.fromLocalFile(self.path))
        self.media.play()

    def key(self):
        return self.path.replace("\\", "|").replace("/", "|")

    def save_position(self):
        if self.path:
            pos, total = self.media.position(), self.media.duration()
            self.store.setValue("pos/" + self.key(), pos if 10000 < pos < total - 10000 else 0)

    def on_status(self, status):
        if status in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia) and self.resume:
            self.media.setPosition(self.resume)
            self.resume = 0
        if status == QMediaPlayer.EndOfMedia and not self.loop:
            self.step(1)

    def on_position(self, pos):
        if not self.seek.isSliderDown():
            self.seek.setValue(pos)
        self.time.setText(f"{clock(pos)} / {clock(self.media.duration())}")
        text = next((t for a, b, t in self.subs if a <= pos <= b), "")
        self.caption.setText(text)
        self.caption.setVisible(bool(text))
        self.place_caption()

    def load_srt(self, path):
        raw = open(path, "rb").read()
        try:
            data = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            data = raw.decode("cp1252", "replace")
        ms = lambda g: ((int(g[0]) * 60 + int(g[1])) * 60 + int(g[2])) * 1000 + int(g[3])
        self.subs = []
        for block in re.split(r"\n\s*\n", data.replace("\r", "")):
            lines = block.split("\n")
            for i, line in enumerate(lines):
                if "-->" in line:
                    t = re.findall(r"(\d+):(\d+):(\d+)[,.](\d+)", line)
                    if len(t) == 2:
                        text = re.sub(r"<[^>]+>", "", "\n".join(lines[i + 1:]))
                        self.subs.append((ms(t[0]), ms(t[1]), text))
                    break

    def audio_menu(self):
        self.track_menu(self.media.audioTracks(), self.media.activeAudioTrack(), self.media.setActiveAudioTrack)

    def sub_menu(self):
        menu = QMenu(self)
        menu.addAction("Load .srt file...", self.choose_srt)
        menu.addAction("Off", lambda: (self.subs.clear(), self.caption.hide(), self.media.setActiveSubtitleTrack(-1)))
        for i, track in enumerate(self.media.subtitleTracks()):
            name = track.stringValue(QMediaMetaData.Language) or f"Track {i + 1}"
            menu.addAction(name, lambda i=i: (self.subs.clear(), self.media.setActiveSubtitleTrack(i)))
        menu.exec(self.cursor().pos())

    def track_menu(self, tracks, active, select):
        menu = QMenu(self)
        for i, track in enumerate(tracks):
            name = track.stringValue(QMediaMetaData.Language) or f"Track {i + 1}"
            action = menu.addAction(name, lambda i=i: select(i))
            action.setCheckable(True)
            action.setChecked(i == active)
        menu.exec(self.cursor().pos())

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open video")
        if path:
            self.open(path)

    def choose_srt(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open subtitles", "", "Subtitles (*.srt)")
        if path:
            self.media.setActiveSubtitleTrack(-1)
            self.load_srt(path)

    def toggle(self):
        playing = self.media.playbackState() == QMediaPlayer.PlayingState
        self.media.pause() if playing else self.media.play()

    def jump(self, seconds):
        self.media.setPosition(max(0, min(self.media.duration(), self.media.position() + seconds * 1000)))

    def step(self, direction):
        if self.path in self.files:
            i = self.files.index(self.path) + direction
            if 0 <= i < len(self.files):
                self.open(self.files[i])

    def change_speed(self, direction):
        i = self.speed.currentIndex() + direction
        self.speed.setCurrentIndex(max(0, min(len(SPEEDS) - 1, i)))

    def toggle_loop(self):
        self.loop = not self.loop
        self.media.setLoops(QMediaPlayer.Infinite if self.loop else 1)
        self.loop_btn.setText("Loop: on" if self.loop else "Loop: off")

    def screenshot(self):
        image = self.video.videoSink().videoFrame().toImage()
        if not image.isNull():
            name = f"{os.path.splitext(self.path)[0]}_{self.media.position()}.png"
            image.save(name)

    def fullscreen(self):
        if self.isFullScreen():
            self.leave_fullscreen()
        else:
            self.showFullScreen()
            self.hide_timer.start()

    def leave_fullscreen(self):
        self.showNormal()
        self.bar.show()

    def place_caption(self):
        w, h = self.view.width(), self.view.height()
        height = self.caption.heightForWidth(int(w * 0.8))
        self.caption.setGeometry(int(w * 0.1), h - height - 30, int(w * 0.8), height)

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Resize:
            self.video.setSize(QSizeF(e.size()))
            self.scene.setSceneRect(0, 0, e.size().width(), e.size().height())
        elif e.type() == QEvent.MouseButtonDblClick:
            self.fullscreen()
        elif e.type() == QEvent.MouseMove and self.isFullScreen():
            self.bar.show()
            self.hide_timer.start()
        return super().eventFilter(obj, e)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.open(e.mimeData().urls()[0].toLocalFile())

    def closeEvent(self, e):
        self.save_position()
        self.store.setValue("volume", self.volume.value())

if __name__ == "__main__":
    app = QApplication(sys.argv)
    if "--register" in sys.argv:
        if getattr(sys, "frozen", False):
            register()
            QMessageBox.information(None, "MyPlayer", "MyPlayer is now in the 'Open with' list.")
        else:
            QMessageBox.warning(None, "MyPlayer", "Build the .exe first (run build.bat).")
        sys.exit()
    window = Player()
    window.show()
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        window.open(sys.argv[1])  # path sent by 'Open with'
    sys.exit(app.exec())