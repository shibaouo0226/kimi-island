import ctypes
import math
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QRectF,
    QSettings,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtMultimedia import QSoundEffect
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

from .quota import QuotaError, read_quota


class _NativePoint(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class _NativeMSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", wintypes.DWORD),
        ("pt", _NativePoint),
    ]


class QuotaWorker(QThread):
    ready = Signal(dict)
    failed = Signal(str)

    def run(self):
        try:
            self.ready.emit(read_quota())
        except QuotaError as error:
            self.failed.emit(str(error))
        except Exception:
            self.failed.emit("额度读取失败，请稍后重试")


def _code_usage(quota):
    """Return the consumed Code ratio, preferring the five-hour window."""
    usages = quota.get("usages", []) if isinstance(quota, dict) else []
    by_id = {item.get("id"): item for item in usages if isinstance(item, dict)}
    usage = by_id.get("limit5h") or by_id.get("monthCode")
    if not usage:
        return None
    try:
        return max(0.0, min(1.0, 1.0 - float(usage["remaining"])))
    except (KeyError, TypeError, ValueError):
        return None


def _alert_band(usage):
    if usage is None or usage < 0.8:
        return 0
    return 2 if usage >= 1.0 else 1


def _threshold_color(usage, normal):
    if usage >= 1.0:
        return QColor("#ff3658")
    if usage >= 0.8:
        return QColor("#f4eb48")
    return QColor(normal)


class KimiIsland(QWidget):
    COMPACT_WIDTH = 460
    COMPACT_HEIGHT = 76
    EXPANDED_WIDTH = 660
    EXPANDED_HEIGHT = 270
    NATIVE_EXPANDED_WIDTH = 672
    NATIVE_EXPANDED_HEIGHT = 282

    def __init__(self):
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Kimi Island")
        self.setMouseTracking(True)
        self.setAccessibleName("Kimi Code 额度灵动岛")
        self.setToolTip("停留 1.5 秒或点击展开额度；右键打开菜单")

        self.reveal_progress = 0.0
        self.expand_progress = 0.0
        self.eye_progress = 0.0
        self.content_progress = 0.0
        self.alert_progress = 0.0
        self.alert_kind = None
        self.alert_stage = "idle"
        self.alert_started = 0.0
        self.alert_hide_after = False
        self.alert_band = 0
        self.sequence = 0
        self.expanded = False
        self.eye_x = 0.0
        self.eye_y = 0.0
        self.target_eye_x = 0.0
        self.target_eye_y = 0.0
        self.last_eye_tick = time.monotonic()
        self.fonts = {}
        self.content_cache = QPixmap()
        self.content_cache_dirty = True
        self.content_cache_dpr = 0.0
        self.click_sound = QSoundEffect(self)
        click_sound_path = Path(__file__).resolve().parent.parent / "assets" / "ios-keyboard-click.wav"
        self.click_sound.setSource(QUrl.fromLocalFile(str(click_sound_path)))
        self.click_sound.setVolume(0.55)

        self.quota = None
        self.quota_error = None
        self.loading = False
        self.last_updated = None
        self.worker = None

        self.expand_timer = QTimer(self)
        self.expand_timer.setSingleShot(True)
        self.expand_timer.setInterval(1500)
        self.expand_timer.timeout.connect(self.expand)
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.setInterval(3000)
        self.hide_timer.timeout.connect(self._hide_if_pointer_left)
        self._native_left_down = False
        self.outside_click_timer = QTimer(self)
        self.outside_click_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.outside_click_timer.setInterval(15)
        self.outside_click_timer.timeout.connect(self._check_outside_click)

        self.settings = QSettings("KimiIsland", "KimiIsland")
        saved_frame_rate = int(self.settings.value("frame_rate", 120))
        self.frame_rate = saved_frame_rate if saved_frame_rate in (60, 120, 240) else 120
        self.animations = {}
        self.frame_timer = QTimer(self)
        self.frame_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.frame_timer.setInterval(round(1000 / self.frame_rate))
        self.frame_timer.timeout.connect(self._tick)
        self.frame_timer.start()
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(120000)
        self.refresh_timer.timeout.connect(self.refresh)
        self.refresh_timer.start()

        self._build_menu()
        self._build_tray()
        self._prewarm_fonts()
        self._update_geometry()
        QTimer.singleShot(150, self.refresh)

    def _font(self, family, size, weight=QFont.Weight.Normal, spacing=0.0):
        key = (family, size, weight, spacing)
        if key not in self.fonts:
            font = QFont(family, size, weight)
            if spacing:
                font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
            self.fonts[key] = font
        return self.fonts[key]

    def _prewarm_fonts(self):
        image = QImage(1600, 80, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        fonts = (
            self._font("Segoe UI", 10, QFont.Weight.Bold, 1.8),
            self._font("Microsoft YaHei UI", 15, QFont.Weight.DemiBold),
            self._font("Microsoft YaHei UI", 10),
            self._font("Microsoft YaHei UI", 11),
            self._font("Microsoft YaHei UI", 9),
            self._font("Segoe UI", 21, QFont.Weight.DemiBold),
        )
        sample = "KIMI CODE 5 小时已使用本周本月总额度 Extra Usage 0123456789% ¥ 分钟后重置"
        for font in fonts:
            painter.setFont(font)
            painter.drawText(QPointF(4, 44), sample)
        painter.end()

    def _build_menu(self):
        self.menu = QMenu(self)
        self.menu.setStyleSheet(
            "QMenu { background:#111318; color:#f4f5f7; border:1px solid #30333b;"
            "padding:6px; font-family:'Microsoft YaHei UI'; font-size:12px; }"
            "QMenu::item { padding:7px 24px; border-radius:6px; }"
            "QMenu::item:selected { background:#292c34; }"
        )
        self.refresh_action = QAction("刷新额度", self)
        self.refresh_action.triggered.connect(self.refresh)
        self.menu.addAction(self.refresh_action)
        frame_rate_menu = self.menu.addMenu("动画帧率")
        frame_rate_group = QActionGroup(self)
        frame_rate_group.setExclusive(True)
        for frame_rate in (60, 120, 240):
            action = frame_rate_menu.addAction(f"{frame_rate} Hz")
            action.setCheckable(True)
            action.setChecked(frame_rate == self.frame_rate)
            action.setActionGroup(frame_rate_group)
            action.triggered.connect(lambda checked=False, value=frame_rate: self.set_frame_rate(value))
        self.menu.addSeparator()
        self.quit_action = QAction("退出 Kimi Island", self)
        self.quit_action.triggered.connect(QApplication.quit)
        self.menu.addAction(self.quit_action)

    def _build_tray(self):
        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#0b0d11"))
        painter.drawRoundedRect(QRectF(3, 9, 58, 46), 21, 21)
        painter.setBrush(QColor("#f7f8fa"))
        painter.drawRoundedRect(QRectF(21, 23, 7, 18), 3.5, 3.5)
        painter.drawRoundedRect(QRectF(36, 23, 7, 18), 3.5, 3.5)
        painter.end()
        self.tray = QSystemTrayIcon(QIcon(pixmap), self)
        self.tray.setToolTip("Kimi Island")
        tray_menu = QMenu()
        show_action = tray_menu.addAction("查看 Kimi 额度")
        show_action.triggered.connect(self.expand)
        refresh_action = tray_menu.addAction("刷新额度")
        refresh_action.triggered.connect(self.refresh)
        tray_menu.addSeparator()
        quit_action = tray_menu.addAction("退出")
        quit_action.triggered.connect(QApplication.quit)
        self.tray.setContextMenu(tray_menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.expand()

    def _target_screen(self):
        return QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()

    def _visual_size(self):
        width = round(
            self.COMPACT_WIDTH
            + (self.EXPANDED_WIDTH - self.COMPACT_WIDTH) * self.expand_progress
        )
        height = round(
            self.COMPACT_HEIGHT
            + (self.EXPANDED_HEIGHT - self.COMPACT_HEIGHT) * self.expand_progress
        )
        return width, height

    def _body_rect(self):
        width, height = self._visual_size()
        x = (self.width() - width) / 2
        return QRectF(x + 7, 6, width - 14, height - 14)

    def _update_geometry(self):
        screen = self._target_screen()
        if not screen:
            return
        area = screen.geometry()
        width = self.NATIVE_EXPANDED_WIDTH
        height = self.NATIVE_EXPANDED_HEIGHT
        x = area.x() + round((area.width() - width) / 2)
        visible_y = area.y()
        hidden_y = area.y() - self.COMPACT_HEIGHT + 18
        y = round(hidden_y + (visible_y - hidden_y) * self.reveal_progress)
        self.setGeometry(x, y, width, height)

    def _animate(self, target, end, duration, easing):
        start = float(getattr(self, f"{target}_progress"))
        self.animations[target] = (
            start,
            float(end),
            duration / 1000.0,
            QEasingCurve(easing),
            time.monotonic(),
        )

    def _advance_animations(self):
        now = time.monotonic()
        for target, animation in list(self.animations.items()):
            start, end, duration, easing, started = animation
            linear = min(1.0, (now - started) / duration)
            value = start + (end - start) * easing.valueForProgress(linear)
            getattr(self, f"_set_{target}_progress")(value)
            if linear >= 1.0:
                del self.animations[target]

    def _tick(self):
        self._advance_animations()
        self._advance_alert()
        self._update_eyes()

    def _set_reveal_progress(self, value):
        self.reveal_progress = float(value)
        self._update_geometry()

    def _set_expand_progress(self, value):
        self.expand_progress = float(value)
        self.update()

    def _set_eye_progress(self, value):
        self.eye_progress = float(value)
        self.update()

    def _set_content_progress(self, value):
        self.content_progress = float(value)
        self.update()

    def _set_alert_progress(self, value):
        self.alert_progress = float(value)
        self.update()

    def set_frame_rate(self, value):
        if value not in (60, 120, 240):
            return
        self.frame_rate = value
        self.frame_timer.setInterval(round(1000 / value))
        self.settings.setValue("frame_rate", value)
        self.settings.sync()

    def _start_alert(self, kind):
        self.expand_timer.stop()
        self.hide_timer.stop()
        self.animations.pop("alert", None)
        self.alert_kind = kind
        self.alert_stage = "active"
        self.alert_started = time.monotonic()
        self.alert_hide_after = False
        self.alert_progress = 0.0
        self.reveal()
        self._animate("alert", 1.0, 260, QEasingCurve.Type.OutCubic)
        self.update()

    def _retire_alert(self, hide_after):
        if self.alert_stage != "active":
            return
        self.alert_stage = "retiring"
        self.alert_hide_after = hide_after
        self._animate("alert", 0.0, 240, QEasingCurve.Type.InCubic)

    def _advance_alert(self):
        if self.alert_kind is None:
            return
        elapsed = time.monotonic() - self.alert_started
        if self.alert_stage == "active":
            if self.alert_kind == "full" and elapsed >= 1.5:
                self._retire_alert(hide_after=False)
                self.expand(from_alert=True)
            elif self.alert_kind == "warning" and elapsed >= 2.15:
                self._retire_alert(hide_after=True)
        elif not self.animations.get("alert") and self.alert_progress <= 0.001:
            hide_after = self.alert_hide_after
            self.alert_kind = None
            self.alert_stage = "idle"
            self.alert_hide_after = False
            if hide_after and not self.expanded:
                local = QPointF(self.mapFromGlobal(QCursor.pos()))
                if not self._body_path().contains(local):
                    self._animate("reveal", 0.0, 220, QEasingCurve.Type.InCubic)
        self.update()

    def _cancel_alert(self):
        self.animations.pop("alert", None)
        self.alert_kind = None
        self.alert_stage = "idle"
        self.alert_hide_after = False
        self.alert_progress = 0.0
        self.update()

    def reveal(self):
        self.hide_timer.stop()
        self.show()
        self._animate("reveal", 1.0, 260, QEasingCurve.Type.OutCubic)

    def expand(self, from_alert=False):
        self.expand_timer.stop()
        self.hide_timer.stop()
        if not from_alert:
            self._cancel_alert()
        if self.expanded and self.expand_progress >= 1.0:
            self.refresh()
            return
        self.sequence += 1
        sequence = self.sequence
        self.expanded = True
        self._native_left_down = bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
        self.outside_click_timer.start()
        self._set_eye_progress(0.0)
        self._set_content_progress(0.0)
        self.reveal()
        self._animate("expand", 1.0, 180, QEasingCurve.Type.OutCubic)
        QTimer.singleShot(230, lambda: self._show_content(sequence))
        self.refresh()
        self.refresh_timer.start()

    def _show_content(self, sequence):
        if sequence != self.sequence or not self.expanded:
            return
        self._animate("eye", 1.0, 140, QEasingCurve.Type.OutCubic)
        self._animate("content", 1.0, 140, QEasingCurve.Type.OutCubic)

    def _conceal(self):
        self.expand_timer.stop()
        self.hide_timer.stop()
        self.outside_click_timer.stop()
        self._cancel_alert()
        if not self.expanded and self.expand_progress <= 0.0:
            self._animate("reveal", 0.0, 220, QEasingCurve.Type.InCubic)
            return
        self.sequence += 1
        sequence = self.sequence
        self.expanded = False
        self._animate("content", 0.0, 100, QEasingCurve.Type.InCubic)
        QTimer.singleShot(110, lambda: self._breath_before_close(sequence))

    def _breath_before_close(self, sequence):
        if sequence != self.sequence or self.expanded:
            return
        self._animate("expand", 1.02, 70, QEasingCurve.Type.OutQuad)
        QTimer.singleShot(75, lambda: self._finish_conceal(sequence))

    def _finish_conceal(self, sequence):
        if sequence != self.sequence or self.expanded:
            return
        self._animate("expand", 0.0, 180, QEasingCurve.Type.InCubic)
        self._animate("eye", 0.0, 180, QEasingCurve.Type.InCubic)
        self._animate("reveal", 0.0, 220, QEasingCurve.Type.InCubic)

    def _hide_if_pointer_left(self):
        local = QPointF(self.mapFromGlobal(QCursor.pos()))
        if not self._body_path().contains(local):
            self._conceal()

    def _check_outside_click(self):
        down = bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
        pressed = down and not self._native_left_down
        self._native_left_down = down
        if pressed and self.expanded:
            local = QPointF(self.mapFromGlobal(QCursor.pos()))
            if not self._body_path().contains(local):
                self._conceal()

    def enterEvent(self, event):
        self.reveal()
        if not self.expanded and self.alert_kind != "full":
            self.expand_timer.start()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.expand_timer.stop()
        self.hide_timer.start()
        super().leaveEvent(event)

    def nativeEvent(self, eventType, message):
        if bytes(eventType) == b"windows_generic_MSG":
            msg = _NativeMSG.from_address(int(message))
            if msg.message == 0x0084:  # WM_NCHITTEST
                x = ctypes.c_short(msg.lParam & 0xFFFF).value
                y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                dpr = self.devicePixelRatioF()
                logical_global = QPoint(round(x / dpr), round(y / dpr))
                local = QPointF(self.mapFromGlobal(logical_global))
                if not self._body_path().contains(local):
                    return True, -1  # HTTRANSPARENT：透明区域穿透到下层窗口
                return True, 1  # HTCLIENT：胶囊主体接收客户区鼠标事件
        return False, 0

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.menu.exec(QCursor.pos())
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.click_sound.play()
        if self.expand_progress < 0.9:
            self.expand()
        elif self._refresh_rect().contains(event.position()):
            self.refresh()
        else:
            self._conceal()

    def mouseMoveEvent(self, event):
        if self.expand_progress > 0.9 and self._refresh_rect().contains(event.position()):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._conceal()
        elif event.key() == Qt.Key.Key_F5:
            self.refresh()
        else:
            super().keyPressEvent(event)

    def refresh(self):
        if self.worker is not None and self.worker.isRunning():
            return
        self.loading = True
        self.quota_error = None
        self.content_cache_dirty = True
        self.worker = QuotaWorker(self)
        self.worker.ready.connect(self._quota_ready)
        self.worker.failed.connect(self._quota_failed)
        self.worker.start()
        self.update()

    def _quota_ready(self, quota):
        previous_band = self.alert_band
        self.alert_band = _alert_band(_code_usage(quota))
        self.quota = quota
        self.quota_error = None
        self.loading = False
        self.last_updated = datetime.now()
        self.content_cache_dirty = True
        if self.alert_band == 0 and self.alert_kind is not None:
            if self.alert_stage == "active":
                self._retire_alert(hide_after=True)
            self.alert_hide_after = True
        elif self.alert_band > previous_band and not self.expanded:
            self._start_alert("full" if self.alert_band == 2 else "warning")
        self.update()

    def _quota_failed(self, message):
        self.quota_error = message
        self.loading = False
        self.content_cache_dirty = True
        self.update()

    def _update_eyes(self):
        now = time.monotonic()
        elapsed = min(0.05, now - self.last_eye_tick)
        self.last_eye_tick = now
        if self.alert_kind is not None and self.alert_progress > 0.0:
            # The whole eye group moves left; the pupils look right at the ring.
            self.target_eye_x = 5.5 * self.alert_progress
            self.target_eye_y = -0.35 * self.alert_progress
        else:
            eye_center = self._eye_center()
            center = QPointF(self.x() + eye_center.x(), self.y() + eye_center.y())
            cursor = QCursor.pos()
            dx = cursor.x() - center.x()
            dy = cursor.y() - center.y()
            self.target_eye_x = max(-1.0, min(1.0, dx / 100.0)) * 5.5
            self.target_eye_y = max(-1.0, min(1.0, dy / 80.0)) * 3.8
        blend = 1.0 - math.exp(-elapsed * 13.0)
        next_x = self.eye_x + (self.target_eye_x - self.eye_x) * blend
        next_y = self.eye_y + (self.target_eye_y - self.eye_y) * blend
        if abs(next_x - self.eye_x) + abs(next_y - self.eye_y) > 0.002:
            self.eye_x = next_x
            self.eye_y = next_y
            self.update()

    def _eye_center(self):
        progress = self.eye_progress
        width, height = self._visual_size()
        body_left = (self.width() - width) / 2
        x = body_left + width / 2 + (70 - width / 2) * progress
        y = height / 2 - 1 + 14 * progress
        alert_weight = self.alert_progress * (1.0 - progress)
        if alert_weight > 0.0:
            body = self._body_rect()
            alert_x = body.left() + 65
            alert_y = body.center().y() - 1
            x += (alert_x - x) * alert_weight
            y += (alert_y - y) * alert_weight
        return QPointF(x, y)

    def _refresh_rect(self):
        body = self._body_rect()
        return QRectF(body.right() - 40, 14, 29, 29)

    def _body_path(self):
        path = QPainterPath()
        path.addRoundedRect(self._body_rect(), 32, 32)
        return path

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._draw_body(painter)
        self._draw_alert_ring(painter)
        self._draw_eyes(painter)
        if self.content_progress > 0.0:
            self._paint_cached_content(painter)

    def _draw_body(self, painter):
        body = self._body_rect()
        painter.setPen(Qt.PenStyle.NoPen)
        for step in range(7, 0, -1):
            alpha = 3 + (7 - step)
            shadow = body.adjusted(-step * 0.35, -step * 0.15, step * 0.35, step * 0.8)
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(shadow, 32 + step * 0.3, 32 + step * 0.3)

        painter.setBrush(QColor("#000000"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(body, 32, 32)

    def _draw_alert_ring(self, painter):
        if self.alert_kind is None or self.alert_progress <= 0.001:
            return
        elapsed = max(0.0, time.monotonic() - self.alert_started)
        sweep = min(1.0, elapsed / (0.72 if self.alert_kind == "full" else 1.08))
        eased_sweep = 1.0 - (1.0 - sweep) ** 3
        fraction = (1.0 if self.alert_kind == "full" else 0.8) * eased_sweep
        if fraction <= 0.001:
            return

        body = self._body_rect()
        center = QPointF(body.right() - 49, body.center().y() - 1)
        fluorescent = self.alert_kind == "full"
        color = QColor("#ff3658") if fluorescent else QColor("#f4eb48")
        core = QColor("#ff7188") if fluorescent else QColor("#fff877")
        glow_start = 0.38 if fluorescent else 0.9
        glow = max(0.0, min(1.0, (elapsed - glow_start) / 0.34))
        pulse = 0.88 + 0.12 * math.sin(elapsed * 8.0)

        painter.save()
        painter.translate(center)
        scale = 0.72 + 0.28 * self.alert_progress
        painter.scale(scale, scale)
        painter.setOpacity(max(0.0, min(1.0, self.alert_progress)))
        ring = QRectF(-19, -19, 38, 38)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 22), 5.5,
                            Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawEllipse(ring)

        # Positive Qt arcs run counter-clockwise: 90 degrees is twelve o'clock.
        span = round(360 * 16 * fraction)
        for width, alpha in ((13, 10), (10, 18), (8, 30)):
            if glow <= 0.0:
                break
            glow_color = QColor(color)
            glow_color.setAlpha(round(alpha * glow * pulse))
            painter.setPen(QPen(glow_color, width, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap))
            painter.drawArc(ring, 90 * 16, span)
        painter.setPen(QPen(color, 5.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring, 90 * 16, span)
        if glow > 0.0:
            highlight = QColor(core)
            highlight.setAlpha(round(150 * glow))
            painter.setPen(QPen(highlight, 2.0, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap))
            painter.drawArc(ring, 90 * 16, span)
        painter.restore()

    def _draw_eyes(self, painter):
        center = self._eye_center()
        charging = self.alert_kind == "full" and self.alert_stage == "active" and not self.expanded
        charge = 0.0
        jitter_x = 0.0
        jitter_y = 0.0
        if charging:
            elapsed = max(0.0, time.monotonic() - self.alert_started)
            charge = min(1.0, elapsed / 1.5)
            strength = charge ** 1.5
            jitter_x = (math.sin(elapsed * 79.0) * 0.75 + math.sin(elapsed * 127.0) * 0.25) * strength
            jitter_y = math.cos(elapsed * 103.0) * 0.48 * strength
        eased_charge = charge * charge * (3.0 - 2.0 * charge)
        eye_height = 30.0 - 8.0 * eased_charge
        eye_width = 14.0 + 0.8 * eased_charge
        gaze_lean = -14.0 * self.alert_progress * (1.0 - self.eye_progress)
        for side in (-1, 1):
            painter.save()
            painter.translate(
                center.x() + side * 25 + self.eye_x + jitter_x,
                center.y() + self.eye_y + jitter_y,
            )
            painter.rotate(self.eye_x * 0.65 + jitter_x * 0.8 + gaze_lean)
            gradient = QLinearGradient(0, -eye_height / 2, 0, eye_height / 2)
            gradient.setColorAt(0.0, QColor("#ffffff"))
            gradient.setColorAt(1.0, QColor("#e5e9f0"))
            painter.setBrush(gradient)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(
                QRectF(-eye_width / 2, -eye_height / 2, eye_width, eye_height), 7, 7
            )
            painter.restore()

    def _paint_cached_content(self, painter):
        dpr = self.devicePixelRatioF()
        if self.content_cache_dirty or self.content_cache_dpr != dpr:
            previous_progress = self.expand_progress
            cache = QPixmap(round(self.width() * dpr), round(self.height() * dpr))
            cache.setDevicePixelRatio(dpr)
            cache.fill(Qt.GlobalColor.transparent)
            cache_painter = QPainter(cache)
            try:
                cache_painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                self.expand_progress = 1.0
                self._draw_content(cache_painter)
            finally:
                cache_painter.end()
                self.expand_progress = previous_progress
            self.content_cache = cache
            self.content_cache_dpr = dpr
            self.content_cache_dirty = False

        painter.save()
        painter.setClipPath(self._body_path())
        painter.setOpacity(max(0.0, min(1.0, self.content_progress)))
        painter.drawPixmap(0, 0, self.content_cache)
        painter.restore()

    def _draw_content(self, painter):
        body = self._body_rect()
        left = body.left() + 119
        right = body.right() - 21

        painter.setFont(self._font("Segoe UI", 10, QFont.Weight.Bold, 1.8))
        painter.setPen(QColor("#9da2ad"))
        painter.drawText(QRectF(left, 17, 240, 24), "KIMI CODE")
        self._draw_refresh_icon(painter)

        if self.loading and self.quota is None:
            self._draw_message(painter, "正在读取 Kimi 额度…", "通过本机 Kimi Code 实时查询")
        elif self.quota_error and self.quota is None:
            self._draw_message(painter, "暂时无法读取额度", self.quota_error)
        elif self.quota is not None:
            by_id = {item["id"]: item for item in self.quota.get("usages", [])}
            month_total = by_id.get("monthTotal")
            month_code = by_id.get("monthCode")
            short_term = by_id.get("limit5h")
            if month_total and short_term:
                self._draw_quota_overview(
                    painter, month_total, month_code, short_term, left, right
                )
            else:
                rows = self._visible_usages()
                if rows:
                    for index, usage in enumerate(rows[:2]):
                        self._draw_usage_row(painter, usage, left, right, 52 + index * 76)
                else:
                    self._draw_message(painter, "账户暂无可显示的额度", "可在 Kimi Code 中使用 /usage 查看")
            self._draw_footer(painter, left, right)

    def _draw_quota_overview(self, painter, month_total, month_code, short_term, left, right):
        total_used = max(0.0, min(1.0, 1.0 - month_total["remaining"]))
        code_used = max(0.0, min(1.0, 1.0 - month_code["remaining"])) if month_code else 0.0
        code_used = min(code_used, total_used)
        kimi_used = max(0.0, total_used - code_used)

        painter.setFont(self._font("Microsoft YaHei UI", 11))
        painter.setPen(QColor("#c2c6cf"))
        painter.drawText(QRectF(left, 50, 240, 26), "本月总使用量")
        painter.setFont(self._font("Segoe UI", 21, QFont.Weight.DemiBold))
        painter.setPen(QColor("#f7f8fa"))
        painter.drawText(
            QRectF(right - 116, 47, 116, 34),
            int(Qt.AlignmentFlag.AlignRight),
            f"{round(total_used * 100)}%",
        )

        bar = QRectF(left, 84, right - left, 8)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#2a2d34"))
        painter.drawRoundedRect(bar, 4, 4)
        kimi_width = bar.width() * kimi_used
        code_width = bar.width() * code_used
        if kimi_width > 0.0:
            kimi_bar = QRectF(bar.left(), bar.top(), max(0.0, kimi_width - 1.0), bar.height())
            painter.setBrush(QColor("#c9cdd5"))
            painter.drawRoundedRect(kimi_bar, 4, 4)
        if code_width > 0.0:
            code_x = bar.left() + kimi_width + (1.0 if kimi_width > 0.0 else 0.0)
            code_bar = QRectF(code_x, bar.top(), max(0.0, code_width - 1.0), bar.height())
            painter.setBrush(_threshold_color(code_used, "#2f8cff"))
            painter.drawRoundedRect(code_bar, 4, 4)

        painter.setFont(self._font("Microsoft YaHei UI", 9))
        self._draw_legend(painter, left, 103, "#c9cdd5", f"Kimi {round(kimi_used * 100)}%")
        code_color = _threshold_color(code_used, "#2f8cff")
        self._draw_legend(painter, left + 108, 103, code_color, f"Code {round(code_used * 100)}%")
        painter.setPen(QColor("#777e8a"))
        painter.drawText(
            QRectF(right - 230, 102, 230, 20),
            int(Qt.AlignmentFlag.AlignRight),
            self._reset_date_text(month_total.get("resetAt")),
        )

        painter.setPen(QPen(QColor(255, 255, 255, 16), 1))
        painter.drawLine(QPointF(left, 133), QPointF(right, 133))
        painter.setFont(self._font("Microsoft YaHei UI", 11))
        painter.setPen(QColor("#c2c6cf"))
        painter.drawText(QRectF(left, 143, 220, 24), "5 小时用量")
        short_used = max(0.0, min(1.0, 1.0 - short_term["remaining"]))
        painter.setFont(self._font("Segoe UI", 12, QFont.Weight.DemiBold))
        painter.setPen(QColor("#f7f8fa"))
        painter.drawText(QRectF(left, 169, 180, 24), f"Code  {round(short_used * 100)}%")
        painter.setFont(self._font("Microsoft YaHei UI", 9))
        painter.setPen(QColor("#777e8a"))
        painter.drawText(
            QRectF(right - 230, 172, 230, 20),
            int(Qt.AlignmentFlag.AlignRight),
            self._reset_date_text(short_term.get("resetAt")),
        )
        short_bar = QRectF(left, 199, right - left, 6)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#2a2d34"))
        painter.drawRoundedRect(short_bar, 3, 3)
        short_bar.setWidth(short_bar.width() * short_used)
        painter.setBrush(_threshold_color(short_used, "#2f8cff"))
        painter.drawRoundedRect(short_bar, 3, 3)

    def _draw_legend(self, painter, x, y, color, text):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(QRectF(x, y + 5, 8, 8), 2, 2)
        painter.setPen(QColor("#969ca8"))
        painter.drawText(QRectF(x + 14, y, 92, 20), text)

    def _reset_date_text(self, value):
        if not value:
            return ""
        try:
            reset = datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone()
            return f"{reset:%m-%d %H:%M} 后重置"
        except (ValueError, TypeError):
            return ""

    def _draw_refresh_icon(self, painter):
        rect = self._refresh_rect()
        painter.save()
        painter.setPen(QPen(QColor("#aeb3bd"), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        center = rect.center()
        painter.drawArc(QRectF(center.x() - 7, center.y() - 7, 14, 14), 35 * 16, 285 * 16)
        painter.setBrush(QColor("#aeb3bd"))
        painter.setPen(Qt.PenStyle.NoPen)
        arrow = QPainterPath()
        arrow.moveTo(center.x() + 5.5, center.y() - 8.5)
        arrow.lineTo(center.x() + 9.5, center.y() - 8.0)
        arrow.lineTo(center.x() + 7.8, center.y() - 4.2)
        arrow.closeSubpath()
        painter.drawPath(arrow)
        painter.restore()

    def _draw_message(self, painter, title, detail):
        body = self._body_rect()
        left = body.left() + 119
        width = body.width() - 144
        painter.setFont(self._font("Microsoft YaHei UI", 15, QFont.Weight.DemiBold))
        painter.setPen(QColor("#f2f3f5"))
        painter.drawText(QRectF(left, 88, width, 34), title)
        painter.setFont(self._font("Microsoft YaHei UI", 10))
        painter.setPen(QColor("#969ca8"))
        detail_rect = QRectF(left, 130, width, 65)
        painter.drawText(detail_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap), detail)

    def _visible_usages(self):
        usages = self.quota.get("usages", []) if self.quota else []
        by_id = {item["id"]: item for item in usages}
        selected = []
        first = by_id.get("limit5h")
        if first:
            selected.append(first)
        second = by_id.get("limit7d") or by_id.get("monthCode") or by_id.get("monthTotal")
        if second and second not in selected:
            selected.append(second)
        if not selected:
            selected = usages[:2]
        return selected

    def _draw_usage_row(self, painter, usage, left, right, top):
        painter.setFont(self._font("Microsoft YaHei UI", 11))
        painter.setPen(QColor("#c2c6cf"))
        painter.drawText(QRectF(left, top, 180, 24), usage["label"])
        reset = self._reset_text(usage.get("resetAt"))
        if reset:
            painter.setFont(self._font("Microsoft YaHei UI", 9))
            painter.setPen(QColor("#777e8a"))
            painter.drawText(QRectF(left + 190, top + 3, right - left - 320, 20), reset)

        painter.setFont(self._font("Segoe UI", 21, QFont.Weight.DemiBold))
        painter.setPen(QColor("#f7f8fa"))
        used = 1.0 - usage["remaining"]
        percent = round(used * 100)
        painter.drawText(
            QRectF(right - 116, top - 3, 116, 34),
            int(Qt.AlignmentFlag.AlignRight),
            f"{percent}%",
        )
        bar = QRectF(left, top + 40, right - left, 5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#2a2d34"))
        painter.drawRoundedRect(bar, 2.5, 2.5)
        consumed = QRectF(bar)
        consumed.setWidth(bar.width() * used)
        fill = QLinearGradient(consumed.topLeft(), consumed.topRight())
        if used >= 0.8:
            color = _threshold_color(used, "#c9cdd5")
            fill.setColorAt(0.0, color)
            fill.setColorAt(1.0, color.lighter(112))
        else:
            fill.setColorAt(0.0, QColor("#c9cdd5"))
            fill.setColorAt(1.0, QColor("#ffffff"))
        painter.setBrush(fill)
        painter.drawRoundedRect(consumed, 2.5, 2.5)

    def _reset_text(self, value):
        if not value:
            return ""
        try:
            reset = datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone()
            seconds = (reset - datetime.now().astimezone()).total_seconds()
            if seconds <= 0:
                return "等待额度刷新"
            minutes = math.ceil(seconds / 60)
            if minutes < 60:
                return f"{minutes} 分钟后重置"
            hours, remainder = divmod(minutes, 60)
            if hours < 24:
                return f"{hours} 小时 {remainder} 分后重置"
            days, hours = divmod(hours, 24)
            return f"{days} 天 {hours} 小时后重置"
        except (ValueError, TypeError):
            return ""

    def _draw_footer(self, painter, left, right):
        y = self._body_rect().bottom() - 31
        painter.setPen(QPen(QColor(255, 255, 255, 16), 1))
        painter.drawLine(QPointF(left, y), QPointF(right, y))
        painter.setFont(self._font("Microsoft YaHei UI", 9))
        painter.setPen(QColor("#888f9b"))
        extra = self.quota.get("extraUsage") if self.quota else None
        if isinstance(extra, dict) and extra.get("balanceCents") is not None:
            balance = float(extra["balanceCents"]) / 100
            currency = "¥" if extra.get("currency", "CNY") == "CNY" else f"{extra.get('currency')} "
            painter.drawText(QRectF(left, y + 8, 260, 22), f"Extra Usage  {currency}{balance:.2f}")
            if extra.get("monthlyUsedCents") is not None:
                monthly = float(extra["monthlyUsedCents"]) / 100
                painter.drawText(
                    QRectF(right - 230, y + 8, 230, 22),
                    int(Qt.AlignmentFlag.AlignRight),
                    f"本月已用 {currency}{monthly:.2f}",
                )
        else:
            painter.drawText(QRectF(left, y + 8, 250, 22), "数据来自本机 Kimi Code")
            if self.last_updated:
                painter.drawText(
                    QRectF(right - 220, y + 8, 220, 22),
                    int(Qt.AlignmentFlag.AlignRight),
                    f"更新于 {self.last_updated:%H:%M:%S}",
                )
