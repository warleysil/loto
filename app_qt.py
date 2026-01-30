import os
import socket
import threading
import webbrowser

from http.server import ThreadingHTTPServer

from PySide6.QtCore import QUrl, Qt
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QPushButton,
    QStatusBar,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

import app_web

try:
    from PySide6.QtWebEngineWidgets import QWebEngineView
except Exception:
    QWebEngineView = None


def _find_free_port(start: int) -> int:
    port = start
    while port < start + 100:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                port += 1
    raise RuntimeError("Sem portas livres a partir de %s" % start)


class WebServerThread(threading.Thread):
    def __init__(self, host: str, port: int):
        super().__init__(daemon=True)
        self.host = host
        self.port = port
        self.httpd = ThreadingHTTPServer((host, port), app_web.WMPOPHandler)

    def run(self):
        self.httpd.serve_forever()

    def stop(self):
        try:
            self.httpd.shutdown()
        except Exception:
            pass


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WMPOP Lotofacil")
        self.resize(1200, 800)
        self.setStatusBar(QStatusBar())

        # Database init
        app_web.criar_banco(app_web.DB_PATH)

        start_port = int(os.environ.get("WMPOP_PORT", "8000"))
        self.port = _find_free_port(start_port)
        self.host_bind = "0.0.0.0"
        self.host_view = "127.0.0.1"
        self.base_url = f"http://{self.host_view}:{self.port}"

        self.server_thread = WebServerThread(self.host_bind, self.port)
        self.server_thread.start()

        toolbar = QToolBar("Acoes", self)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        btn_open = QPushButton("Abrir no navegador")
        btn_open.clicked.connect(self._open_external)
        toolbar.addWidget(btn_open)

        btn_reload = QPushButton("Recarregar")
        btn_reload.clicked.connect(self._reload)
        toolbar.addWidget(btn_reload)

        self.statusBar().showMessage(f"Servidor web local: {self.base_url}")

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)

        if QWebEngineView is not None:
            self.web_view = QWebEngineView()
            self.web_view.setUrl(QUrl(self.base_url))
            layout.addWidget(self.web_view)
        else:
            self.web_view = None
            info = QLabel(
                "PySide6.QtWebEngineWidgets nao encontrado.\n"
                "Clique em 'Abrir no navegador' para usar o app web."
            )
            info.setAlignment(Qt.AlignCenter)
            layout.addWidget(info)

        self.setCentralWidget(container)

    def _open_external(self):
        webbrowser.open(self.base_url)

    def _reload(self):
        if self.web_view is not None:
            self.web_view.reload()
        else:
            self._open_external()

    def closeEvent(self, event):
        if hasattr(self, "server_thread") and self.server_thread is not None:
            self.server_thread.stop()
        super().closeEvent(event)


def main():
    app = QApplication([])
    win = MainWindow()
    win.show()
    app.exec()


if __name__ == "__main__":
    main()
