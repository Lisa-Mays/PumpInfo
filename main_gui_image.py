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
        self.get_ul_date_button = QPushButton("Get UL Date", self)
        self.parse_button = QPushButton("Parse", self)

        self.get_events_button.clicked.connect(self.handle_get_events)
        self.get_ul_date_button.clicked.connect(self.handle_get_ul_date)
        self.parse_button.clicked.connect(self.handle_parse)

        self.get_events_button.setGeometry(1000, 10, 90, 30)
        self.get_ul_date_button.setGeometry(1100, 10, 90, 30)
        self.parse_button.setGeometry(1200, 10, 60, 30)

    def load_metadata_async(self):
        def worker():
            data = fetch_last_upload()
            if isinstance(data, dict):
                self.max_event_timestamp = data.get("maxDateWithEvents")
            QTimer.singleShot(0, self.update)  # Trigger a repaint on the main thread

        threading.Thread(target=worker, daemon=True).start()

    def handle_get_events(self):
        min_date, max_date = prompt_date_range()
        fetch_pump_events(min_date, max_date, "pump_data.bin")

    def handle_get_ul_date(self):
        data = fetch_last_upload()
        print("==== RAW FETCH RESULT ====")
        print(data)

        self.max_event_timestamp = None

        if isinstance(data, dict):
            self.max_event_timestamp = data.get("maxDateWithEvents")

        self.update()

    def handle_parse(self):
        subprocess.run([sys.executable, "decode_mobi_events.py", "pump_data.bin", "parsed_events.json"])

    def format_local_timestamp(self, ts):
        try:
            dt = datetime.fromisoformat(ts)
            return dt.strftime("%m-%d-%Y %I:%M %p")
        except Exception:
            return ts or "Unavailable"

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
        painter.setFont(QFont("Helvetica", 14))
        painter.drawText(QRect(padding, 0, 120, top_height), Qt.AlignVCenter | Qt.AlignLeft, "IOB: 1.2U")
        painter.drawText(QRect(padding + 140, 0, 120, top_height), Qt.AlignVCenter | Qt.AlignLeft, "Carbs: 42g")
        painter.drawText(QRect(padding + 280, 0, 160, top_height), Qt.AlignVCenter | Qt.AlignLeft, "BG: 142 mg/dL")

        painter.setFont(QFont("Helvetica", 18))
        painter.drawText(QRect(padding + 460, 0, 40, top_height), Qt.AlignVCenter | Qt.AlignLeft, "↗")

        painter.setFont(QFont("Helvetica", 16))
        painter.drawText(QRect(padding, top_height + 40, sidebar_width - 2 * padding, 30),
                         Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, "BG: 142 mg/dL")

        painter.setFont(QFont("Helvetica", 20))
        painter.drawText(QRect(padding, top_height + 80, sidebar_width - 2 * padding, 40),
                         Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, "Trend: ↗")

        painter.setFont(QFont("Helvetica", 12))
        painter.drawText(QRect(padding, h - bottom_height - 110, sidebar_width - 2 * padding, 40),
                         Qt.AlignLeft | Qt.TextWordWrap, "Last Charged:\n5/4/25 10:22 PM")

        painter.drawText(QRect(padding, h - bottom_height - 60, sidebar_width - 2 * padding, 40),
                         Qt.AlignLeft | Qt.TextWordWrap, "Last Site Change:\n5/3/25 08:00 AM")

        painter.setFont(QFont("Helvetica", 14))
        painter.drawText(QRect(padding, h - bottom_height, 280, bottom_height),
                         Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, "Last Bolus: 1.15U @ 3:45 PM")

        painter.drawText(QRect(padding + 300, h - bottom_height, 300, bottom_height),
                         Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, "Insulin Remaining: 105U")

        painter.setFont(QFont("Helvetica", 12))
        label_text = "Last Pump Upload: "
        if self.max_event_timestamp:
            label_text += self.format_local_timestamp(self.max_event_timestamp)
        else:
            label_text += "Fetching..."
        text_width = 280
        painter.drawText(QRect(w - text_width - padding, h - bottom_height, text_width, bottom_height),
                 Qt.AlignRight | Qt.AlignVCenter | Qt.TextWordWrap, label_text)

        painter.setFont(QFont("Helvetica", 16))
        graph_x = sidebar_width + (w - sidebar_width) // 2
        graph_y = top_height + (h - top_height - bottom_height) // 2
        painter.drawText(QRect(graph_x - 100, graph_y - 20, 200, 40),
                         Qt.AlignCenter | Qt.TextWordWrap, "Dexcom Graph Here")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = DashboardApp()
    sys.exit(app.exec())
