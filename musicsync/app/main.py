# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Starts the Music Sync app: a Kirigami window (and tray icon) on top of the
back end. One copy runs at a time: starting it again shows the window."""

import os
import signal
import sys

from PySide6.QtCore import QCoreApplication, QUrl
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication

from ..paths import APP_ID, instance_socket
from .backend import Backend

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    QCoreApplication.setOrganizationName("music-sync")
    QCoreApplication.setApplicationName("Music Sync")
    QGuiApplication.setDesktopFileName(APP_ID)   # (ties the window and its notifications to the launcher entry)
    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        QQuickStyle.setStyle("org.kde.desktop")   # Breeze (qqc2-desktop-style)
    # A QApplication (not just QGuiApplication): KDE's Breeze style for Qt
    # Quick and the tray icon's menu are drawn with Qt Widgets.
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon.fromTheme(APP_ID, QIcon.fromTheme("folder-music")))
    app.setQuitOnLastWindowClosed(False)   # it keeps running in the tray

    # One copy at a time: a second start just shows the first one's window
    name = instance_socket()
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write(b"show\n")
        sock.waitForBytesWritten(300)
        return 0
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.listen(name)

    backend = Backend()

    def other_instance():
        conn = server.nextPendingConnection()
        if conn:
            conn.readyRead.connect(backend.showWindow.emit)
    server.newConnection.connect(other_instance)

    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("startHidden", "--hidden" in sys.argv)
    engine.load(QUrl.fromLocalFile(os.path.join(HERE, "qml", "Main.qml")))
    if not engine.rootObjects():
        print("Music Sync couldn't open its window (see the messages above). Are kirigami, "
              "kirigami-addons and qqc2-desktop-style installed?", file=sys.stderr)
        return 1
    app.aboutToQuit.connect(backend.quitting)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
