// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ApplicationWindow {
    id: appWindow

    title: "Music Sync"
    width: Kirigami.Units.gridUnit * 64
    height: Kirigami.Units.gridUnit * 42
    minimumWidth: Kirigami.Units.gridUnit * 24
    minimumHeight: Kirigami.Units.gridUnit * 22
    visible: !startHidden
    // (new music is checked every 10 minutes while the window is on screen,
    // otherwise as often as the setting says)
    onVisibleChanged: backend.setWindowShown(visible)

    pageStack.initialPage: Qt.resolvedUrl("PlayersPage.qml")
    pageStack.defaultColumnWidth: Kirigami.Units.gridUnit * 20
    pageStack.globalToolBar.style: Kirigami.ApplicationHeaderStyle.ToolBar
    pageStack.globalToolBar.showNavigationButtons: Kirigami.ApplicationHeaderStyle.NoNavigationButtons

    property string selectedPlayer: ""
    property bool trayAvailable: tray.status === Loader.Ready && tray.item && tray.item.available

    function playerById(pid) {
        const list = backend.players
        for (let i = 0; i < list.length; ++i) {
            if (list[i].id === pid)
                return list[i]
        }
        return null
    }

    // The overview sits next to the players list when nothing else is open
    // and the window is wide enough for two columns
    readonly property bool roomForOverview: width >= Kirigami.Units.gridUnit * 40
    onRoomForOverviewChanged: showOverview()

    function showOverview() {
        const top = pageStack.depth > 1 ? pageStack.get(pageStack.depth - 1) : null
        if (!roomForOverview && top && top.objectName === "OverviewPage")
            pageStack.pop()
        else if (roomForOverview && pageStack.depth === 1)
            pageStack.push(Qt.resolvedUrl("OverviewPage.qml"))
    }

    Timer {
        // (once the window has its size)
        interval: 300
        running: true
        onTriggered: appWindow.showOverview()
    }

    // Close a page, and anything opened from it
    function closePage(p) {
        const i = p.Kirigami.ColumnView.index
        while (pageStack.depth > i)
            pageStack.pop()
        if (pageStack.depth < 2) {
            selectedPlayer = ""
            showOverview()
        }
    }

    // Open a page next to the one it's opened from (closing whatever was
    // there). Opening the same page again closes it, unless toggle is false.
    function openFrom(from, name, props, toggle) {
        props = props || {}
        const i = from.Kirigami.ColumnView.index
        const next = i + 1 < pageStack.depth ? pageStack.get(i + 1) : null
        const same = next !== null && next.objectName === name
                     && (props.playerId === undefined || next.playerId === props.playerId)
                     && (props.feed === undefined || next.feed === props.feed)
        while (pageStack.depth > i + 1)
            pageStack.pop()
        if (name === "PlayerPage")
            selectedPlayer = (same && toggle !== false) ? "" : props.playerId
        if (same && toggle !== false) {
            showOverview()
            return
        }
        pageStack.push(Qt.resolvedUrl(name + ".qml"), props)
    }

    function openPlayer(pid) {
        openFrom(pageStack.get(0), "PlayerPage", { playerId: pid }, false)
    }

    function bringToFront() {
        appWindow.show()
        appWindow.raise()
        appWindow.requestActivate()
    }

    // Closing the window keeps Music Sync running in the tray (it syncs players
    // as they're plugged in). Only when it doesn't start at login can
    // "Close to tray" be turned off, and then closing quits it.
    onClosing: (close) => {
        if (trayAvailable && (backend.settings.start_at_login || backend.settings.close_to_tray !== false)) {
            close.accepted = false
            appWindow.hide()
        } else if (backend.syncing) {
            close.accepted = false
            quitDialog.open()
        } else {
            Qt.quit()
        }
    }

    Loader {
        id: tray
        source: Qt.resolvedUrl("Tray.qml")
        onStatusChanged: if (status === Loader.Error) console.warn("No tray icon: Qt.labs.platform isn't available")
    }

    Loader {
        id: notifier
        source: Qt.resolvedUrl("Notifier.qml")
    }

    Connections {
        target: backend
        function onMessage(kind, text) { appWindow.showPassiveNotification(text, kind === "error" ? "long" : "short") }
        function onNotifyRequested(title, text) {
            if (notifier.item)
                notifier.item.send(title, text)
            else if (!appWindow.visible || !appWindow.active)
                appWindow.showPassiveNotification(title + ": " + text)
        }
        function onShowWindow() { appWindow.bringToFront() }
        function onEjected(pid, ok, text) { appWindow.showPassiveNotification(text, ok ? "short" : "long") }
        function onAskToSync(pid, name) {
            askBanner.playerId = pid
            askBanner.text = name + " was plugged in. Sync it now?"
            askBanner.visible = true
        }
    }

    header: Kirigami.InlineMessage {
        id: askBanner
        property string playerId: ""
        type: Kirigami.MessageType.Information
        visible: false
        showCloseButton: true
        actions: [
            Kirigami.Action {
                text: "Sync"
                icon.name: "view-refresh"
                onTriggered: {
                    backend.start(askBanner.playerId, "sync")
                    appWindow.openPlayer(askBanner.playerId)
                    askBanner.visible = false
                }
            }
        ]
    }

    Kirigami.PromptDialog {
        id: quitDialog
        title: "Quit while syncing?"
        subtitle: "The syncs running now are stopped safely first: what's written is kept, and the databases and playlists are still saved."
        standardButtons: Kirigami.Dialog.Cancel
        customFooterActions: [
            Kirigami.Action {
                text: "Stop and quit"
                icon.name: "application-exit"
                onTriggered: Qt.quit()
            }
        ]
    }
}
