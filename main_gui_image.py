from PySide6.QtWidgets import QApplication, QWidget, QPushButton
from PySide6.QtGui import QPainter, QPixmap, QFont, QColor
from PySide6.QtCore import Qt, QTimer, QRect, QSettings
from PIL import Image, UnidentifiedImageError
import subprocess
import sys
import os
import threading
import json
from datetime import datetime, timedelta, timezone

from get_mobi_events import fetch_pump_events, fetch_last_upload
from input_helpers import prompt_date_range

PARSED_PATH = "parsed_events.json"
RAW_BIN_PATH = "pump_data.bin"

class DashboardApp(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Glucose Dashboard")
        self.resize(1280, 400)
        self.settings = QSettings("Hopes", "GlucoseDashboard")
        self.restoreGeometry(self.settings.value("geometry", b""))
        self.original_image = None
        self.bg_pixmap = None
        self.max_event_timestamp = None

        try:
            if os.path.exists("background.png"):
                self.original_image = Image.open("background.png")
        except (FileNotFoundError, UnidentifiedImageError):
            self.original_image = None

        self.init_buttons()

        # UI refresh loop
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(self.update)
        self.update_timer.start(100)

        # Kick off metadata fetch for bottom-right label
        QTimer.singleShot(0, self.load_metadata_async)

        # auto-sync last 7 days on app launch
        QTimer.singleShot(0, lambda: self.auto_sync_last_days(days=7))

        self.show()

    def init_buttons(self):
        self.get_events_button = QPushButton("Get Events", self)
        self.parse_button = QPushButton("Parse", self)

        self.get_events_button.clicked.connect(self.handle_get_events)
        self.parse_button.clicked.connect(self.handle_parse)

        self.get_events_button.setGeometry(1000, 10, 90, 30)
        self.parse_button.setGeometry(1200, 10, 60, 30)

    def load_metadata_async(self):
        def worker():
            data = fetch_last_upload()
            if isinstance(data, dict):
                self.max_event_timestamp = data.get("maxDateWithEvents")
            QTimer.singleShot(0, self.update)
        threading.Thread(target=worker, daemon=True).start()

    #  Auto-sync last N days on launch 
    def auto_sync_last_days(self, days=7):
        def worker():
            try:
                # Compute [start, end] as date strings Tandem expects (YYYY-MM-DD)
                end_dt = datetime.now(timezone.utc).date()
                start_dt = end_dt - timedelta(days=days)
                min_date = start_dt.strftime("%Y-%m-%d")
                max_date = end_dt.strftime("%Y-%m-%d")

                # If parsed already covers [start,end], skip
                if self.parsed_has_full_coverage(PARSED_PATH, start_dt, end_dt):
                    print(f"Parsed data already covers {min_date} .. {max_date}; skipping auto-fetch/parse.")
                    return

                print(f"Auto-fetching last {days} days: {min_date} .. {max_date}")
                ok = fetch_pump_events(min_date, max_date, RAW_BIN_PATH)
                if not ok:
                    print("Auto-fetch failed; leaving existing parsed data untouched.")
                    return

                # Parse to JSON
                print("Auto-parsing freshly downloaded binary events...")
                subprocess.run(
                    [sys.executable, "decode_mobi_events.py", RAW_BIN_PATH, PARSED_PATH],
                    check=False
                )

                # After parse, refresh the “Last Pump Upload” label if possible
                data = fetch_last_upload()
                if isinstance(data, dict):
                    self.max_event_timestamp = data.get("maxDateWithEvents")

                QTimer.singleShot(0, self.update)

            except Exception as e:
                print(f"Auto-sync error: {e}")

        threading.Thread(target=worker, daemon=True).start()

    def parsed_has_full_coverage(self, path, start_dt, end_dt):
        """
        Returns True if 'path' exists and its events' timestamps cover the inclusive range
        [start_dt, end_dt] (dates in local terms).
        """
        try:
            if not os.path.isfile(path):
                return False

            with open(path, "r", encoding="utf-8") as f:
                events = json.load(f)
            if not isinstance(events, list) or not events:
                return False

            # Gather min/max dates from timestamps present
            def to_local_date(ts_str):
                # decoder writes ISO timestamps in UTC; parse then convert to local date for coverage check
                dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                # convert to local date for comparison—coverage is by calendar day window
                return dt.astimezone().date()

            dates = []
            for ev in events:
                ts = ev.get("timestamp")
                if not ts:
                    continue
                try:
                    dates.append(to_local_date(ts))
                except Exception:
                    continue

            if not dates:
                return False

            parsed_min = min(dates)
            parsed_max = max(dates)

            # We consider it covered if:
            #  - parsed_min <= start_dt
            #  - parsed_max >= end_dt
            return parsed_min <= start_dt and parsed_max >= end_dt

        except Exception:
            return False
    # -------------------------------------------------

    def handle_get_events(self):
        # Manual pull via console prompt
        min_date, max_date = prompt_date_range()
        fetch_pump_events(min_date, max_date, RAW_BIN_PATH)

    def handle_parse(self):
        subprocess.run([sys.executable, "decode_mobi_events.py", RAW_BIN_PATH, PARSED_PATH])

    def format_local_timestamp(self, ts):
        try:
            dt = datetime.fromisoformat(ts)
            return dt.strftime("%m-%d-%Y %I:%M %p")
        except Exception:
            return ts or "Unavailable"

    def draw_right_aligned_text(self, painter, text, y, padding, height, font, right_offset=0):
        painter.setFont(font)
        metrics = painter.fontMetrics()
        text_width = metrics.horizontalAdvance(text) + 10
        w = painter.device().width()
        painter.drawText(QRect(w - text_width - padding - right_offset, y, text_width, height),
                         Qt.AlignRight | Qt.AlignVCenter, text)
        return text_width

    def draw_left_text_and_advance(self, painter, text, x, y, height, font, padding=20):
        painter.setFont(font)
        metrics = painter.fontMetrics()
        text_width = metrics.horizontalAdvance(text) + padding
        painter.drawText(QRect(x, y, text_width, height),
                         Qt.AlignLeft | Qt.AlignVCenter, text)
        return x + text_width

    def draw_left_aligned_text(self, painter, text, x, y, width, height, font):
        painter.setFont(font)
        painter.drawText(QRect(x, y, width, height),
                         Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, text)

    def draw_insulin_two_line(self, painter, line1, line2, center_x, y, height, font):
        painter.setFont(font)
        metrics = painter.fontMetrics()
        w1 = metrics.horizontalAdvance(line1)
        w2 = metrics.horizontalAdvance(line2)

        x_top = center_x - max(w1, w2) // 2
        x_bottom = center_x - w2 // 2
        half_height = height // 2

        painter.drawText(QRect(x_top, y, w1 + 10, half_height),
                         Qt.AlignLeft | Qt.AlignVCenter, line1)
        painter.drawText(QRect(x_bottom, y + half_height, w2 + 10, half_height),
                         Qt.AlignLeft | Qt.AlignVCenter, line2)

    def draw_centered_singleline(self, painter, text, center_x, y, height, font):
        painter.setFont(font)
        metrics = painter.fontMetrics()
        text_width = metrics.horizontalAdvance(text)
        painter.drawText(QRect(center_x - text_width // 2, y, text_width + 10, height),
                         Qt.AlignLeft | Qt.AlignVCenter, text)

    def resizeEvent(self, event):
        if self.original_image:
            w, h = self.width(), self.height()
            resized = self.original_image.resize((w, h))
            self.bg_pixmap = QPixmap.fromImage(resized.toqimage()) if hasattr(resized, "toqimage") else QPixmap(resized.filename)
        else:
            self.bg_pixmap = None
        self.update()

    def closeEvent(self, event):
        self.settings.setValue("geometry", self.saveGeometry())
        super().closeEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        w, h = self.width(), self.height()

        if self.bg_pixmap:
            painter.drawPixmap(0, 0, self.bg_pixmap)
        else:
            painter.fillRect(0, 0, w, h, QColor("#333333"))

        top_height = 50
        bottom_height = 50
        MIN_SIDEBAR_WIDTH = 200
        sidebar_width = max(int(w * 0.15), MIN_SIDEBAR_WIDTH)
        padding = 20

        painter.fillRect(0, 0, w, top_height, QColor("#2a2a2a"))
        painter.fillRect(0, h - bottom_height, w, bottom_height, QColor("#2a2a2a"))
        painter.fillRect(0, top_height, sidebar_width, h - top_height - bottom_height, QColor("#37474F"))

        painter.setPen(Qt.white)

        y_top = 0
        font14 = QFont("Helvetica", 14)
        font18 = QFont("Helvetica", 18)

        sidebar_center = sidebar_width // 2
        self.draw_centered_singleline(painter, "IOB: 1.2U", sidebar_center, y_top, top_height, font14)

        x = sidebar_width + 20
        x = self.draw_left_text_and_advance(painter, "Daily Carbs: 142g", x, y_top, top_height, font14)
        x = self.draw_left_text_and_advance(painter, "Average BG: 142 mg/dL", x, y_top, top_height, font14)
        self.draw_left_text_and_advance(painter, "↗", x, y_top, top_height, font18)

        self.draw_left_aligned_text(painter, "BG: 142 mg/dL", padding, top_height + 40,
                                    sidebar_width - 2 * padding, 30, QFont("Helvetica", 16))
        self.draw_left_aligned_text(painter, "Trend: ↗", padding, top_height + 80,
                                    sidebar_width - 2 * padding, 40, QFont("Helvetica", 20))
        self.draw_left_aligned_text(painter, "Last Charged:\n5/4/25 10:22 PM", padding,
                                    h - bottom_height - 110, sidebar_width - 2 * padding, 40, QFont("Helvetica", 12))
        self.draw_left_aligned_text(painter, "Last Site Change:\n5/3/25 08:00 AM", padding,
                                    h - bottom_height - 60, sidebar_width - 2 * padding, 40, QFont("Helvetica", 12))

        y_bottom = h - bottom_height
        font_bottom = QFont("Helvetica", 14)
        graph_start_x = sidebar_width + 20

        x = graph_start_x
        x = self.draw_left_text_and_advance(painter, "Last Bolus: 1.15U @ 3:45 PM", x, y_bottom, bottom_height, font_bottom)
        self.draw_left_text_and_advance(painter, "Carbs: 32g", x, y_bottom, bottom_height, font_bottom)

        self.draw_insulin_two_line(painter, "Insulin Remaining:", "105U", sidebar_width // 2, y_bottom, bottom_height, font_bottom)

        font_small = QFont("Helvetica", 12)
        label_text = "Last Pump Upload: "
        label_text += self.format_local_timestamp(self.max_event_timestamp) if self.max_event_timestamp else "Fetching..."
        battery_text = "Battery: 90%"

        upload_width = self.draw_right_aligned_text(painter, label_text, y_bottom, padding, bottom_height, font_small)
        self.draw_right_aligned_text(painter, battery_text, y_bottom, padding, bottom_height, font_small, right_offset=upload_width + 20)

        painter.setFont(QFont("Helvetica", 16))
        graph_x = sidebar_width + (w - sidebar_width) // 2
        graph_y = top_height + (h - top_height - bottom_height) // 2
        painter.drawText(QRect(graph_x - 100, graph_y - 20, 200, 40),
                         Qt.AlignCenter | Qt.TextWordWrap, "Dexcom Graph Placeholder")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = DashboardApp()
    sys.exit(app.exec())
