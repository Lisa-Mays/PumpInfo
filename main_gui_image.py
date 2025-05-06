from PySide6.QtWidgets import QApplication, QWidget, QPushButton
from PySide6.QtGui import QPainter, QPixmap, QFont, QColor
from PySide6.QtCore import Qt, QTimer, QRect, QSettings
from PIL import Image, UnidentifiedImageError
import subprocess
import sys
import os
import threading
from datetime import datetime
from get_mobi_events import fetch_pump_events, fetch_last_upload
from input_helpers import prompt_date_range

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
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(self.update)
        self.update_timer.start(100)
        QTimer.singleShot(0, self.load_metadata_async)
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

    def handle_get_events(self):
        min_date, max_date = prompt_date_range()
        fetch_pump_events(min_date, max_date, "pump_data.bin")

    def handle_parse(self):
        subprocess.run([sys.executable, "decode_mobi_events.py", "pump_data.bin", "parsed_events.json"])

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

        # Top line left-aligned, bottom line centered under it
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

        # IOB: 1.2U centered in sidebar width
        sidebar_center = sidebar_width // 2
        self.draw_centered_singleline(painter, "IOB: 1.2U", sidebar_center, y_top, top_height, font14)

        # Daily Carbs, Average BG, Arrow
        x = sidebar_width + 20
        x = self.draw_left_text_and_advance(painter, "Daily Carbs: 142g", x, y_top, top_height, font14)
        x = self.draw_left_text_and_advance(painter, "Average BG: 142 mg/dL", x, y_top, top_height, font14)
        self.draw_left_text_and_advance(painter, "↗", x, y_top, top_height, font18)

        # Sidebar
        self.draw_left_aligned_text(painter, "BG: 142 mg/dL", padding, top_height + 40,
                                    sidebar_width - 2 * padding, 30, QFont("Helvetica", 16))
        self.draw_left_aligned_text(painter, "Trend: ↗", padding, top_height + 80,
                                    sidebar_width - 2 * padding, 40, QFont("Helvetica", 20))
        self.draw_left_aligned_text(painter, "Last Charged:\n5/4/25 10:22 PM", padding,
                                    h - bottom_height - 110, sidebar_width - 2 * padding, 40, QFont("Helvetica", 12))
        self.draw_left_aligned_text(painter, "Last Site Change:\n5/3/25 08:00 AM", padding,
                                    h - bottom_height - 60, sidebar_width - 2 * padding, 40, QFont("Helvetica", 12))

        # Bottom bar
        y_bottom = h - bottom_height
        font_bottom = QFont("Helvetica", 14)
        graph_start_x = sidebar_width + 20

        x = graph_start_x
        x = self.draw_left_text_and_advance(painter, "Last Bolus: 1.15U @ 3:45 PM", x, y_bottom, bottom_height, font_bottom)
        self.draw_left_text_and_advance(painter, "Carbs: 32g", x, y_bottom, bottom_height, font_bottom)

        # Insulin Remaining (split 2-line with center)
        self.draw_insulin_two_line(painter, "Insulin Remaining:", "105U", sidebar_width // 2, y_bottom, bottom_height, font_bottom)

        # Bottom right: Upload + Battery
        font_small = QFont("Helvetica", 12)
        label_text = "Last Pump Upload: "
        label_text += self.format_local_timestamp(self.max_event_timestamp) if self.max_event_timestamp else "Fetching..."
        battery_text = "Battery: 90%"

        upload_width = self.draw_right_aligned_text(painter, label_text, y_bottom, padding, bottom_height, font_small)
        self.draw_right_aligned_text(painter, battery_text, y_bottom, padding, bottom_height, font_small, right_offset=upload_width + 20)

        # Dexcom Graph Placeholder
        painter.setFont(QFont("Helvetica", 16))
        graph_x = sidebar_width + (w - sidebar_width) // 2
        graph_y = top_height + (h - top_height - bottom_height) // 2
        painter.drawText(QRect(graph_x - 100, graph_y - 20, 200, 40),
                         Qt.AlignCenter | Qt.TextWordWrap, "Dexcom Graph Placeholder")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = DashboardApp()
    sys.exit(app.exec())
