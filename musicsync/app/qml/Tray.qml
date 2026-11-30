// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import Qt.labs.platform as Platform

// The tray icon: Music Sync keeps running here, and syncs players as they're plugged in.
Platform.SystemTrayIcon {
    id: trayIcon
    visible: true
    icon.name: backend.syncing ? "view-refresh" : "com.ballycon.MusicSync"
    tooltip: "Music Sync"

    onActivated: (reason) => {
        if (reason === Platform.SystemTrayIcon.Context)
            return
        if (appWindow.visible && appWindow.active)
            appWindow.hide()
        else
            appWindow.bringToFront()
    }

    menu: Platform.Menu {
        Platform.MenuItem {
            text: "Show Music Sync"
            icon.name: "folder-music"
            onTriggered: appWindow.bringToFront()
        }
        Platform.MenuSeparator {}
        Platform.MenuItem {
            text: "Sync when plugged in"
            checkable: true
            checked: backend.settings.auto_sync
            onTriggered: backend.saveSettings({ auto_sync: checked })
        }
        Platform.MenuSeparator {}
        Platform.MenuItem {
            text: "Quit"
            icon.name: "application-exit"
            onTriggered: {
                if (backend.syncing) {
                    appWindow.bringToFront()
                    quitDialog.open()
                } else {
                    Qt.quit()
                }
            }
        }
    }
}
