"""PySide6 window shell: two tabs, one per stage. No behaviour yet."""
import sys


def main():
    from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QTabWidget
    app = QApplication(sys.argv)
    win = QMainWindow()
    win.setWindowTitle("Oil Analysis Importer")
    tabs = QTabWidget()
    tabs.addTab(QLabel("Stage 1: Organize (not implemented)"), "Organize")
    tabs.addTab(QLabel("Stage 2: Scan, review, merge (not implemented)"), "Review")
    win.setCentralWidget(tabs)
    win.resize(900, 600)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
