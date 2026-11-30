// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

// What's shown next to the players list when nothing is open: players,
// the music library and Jellyfin at a glance.
FormCard.FormCardPage {
    id: page
    objectName: "OverviewPage"
    title: "Overview"

    readonly property var o: backend.overview
    readonly property var players: backend.players
    readonly property int known: players.filter(p => p.known).length
    readonly property int connected: players.filter(p => p.connected).length
    readonly property int syncing: players.filter(p => p.busy).length

    function n(x) { return (x || 0).toLocaleString(Qt.locale(), "f", 0) }
    function ago(t) {
        if (!t) return ""
        const d = new Date(t * 1000)
        return "counted " + d.toLocaleTimeString(Qt.locale(), Locale.ShortFormat)
    }

    actions: [
        Kirigami.Action {
            text: "Refresh"
            icon.name: "view-refresh"
            enabled: !page.o.busy
            onTriggered: backend.refreshOverview()
        }
    ]

    // ---- players
    FormCard.FormHeader { title: "Players" }
    FormCard.FormCard {
        GridLayout {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing
            columns: 3
            rowSpacing: Kirigami.Units.largeSpacing
            columnSpacing: Kirigami.Units.largeSpacing * 2

            Repeater {
                model: [
                    ["Synced on this computer", page.known],
                    ["Plugged in now", page.connected],
                    ["Syncing", page.syncing]
                ]
                delegate: ColumnLayout {
                    required property var modelData
                    spacing: 0
                    QQC2.Label {
                        text: modelData[1]
                        font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.6
                        font.weight: Font.Light
                    }
                    QQC2.Label { text: modelData[0]; opacity: 0.7 }
                }
            }
        }
        Repeater {
            model: page.players.filter(p => p.known)
            delegate: FormCard.FormTextDelegate {
                required property var modelData
                icon.name: modelData.ipod ? "multimedia-player-apple-ipod" : "multimedia-player"
                text: modelData.name + (modelData.connected ? " · plugged in" : "")
                description: (modelData.newTracks ? "New: " + modelData.newSummary + " · " : "")
                             + "Last sync " + modelData.lastSync
            }
        }
    }

    // ---- the library
    FormCard.FormHeader { title: "Music library" }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            icon.name: page.o.nas ? "folder-network" : "folder-music"
            text: page.o.nas ? "NAS share" : "Music folder"
            description: backend.settings.source_text
        }
        FormCard.FormDelegateSeparator {}
        GridLayout {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing
            columns: page.width > Kirigami.Units.gridUnit * 28 ? 4 : 2
            rowSpacing: Kirigami.Units.largeSpacing
            columnSpacing: Kirigami.Units.largeSpacing * 2

            Repeater {
                model: [
                    ["Tracks", page.n(page.o.tracks)],
                    ["Artists", page.n(page.o.artists)],
                    ["Albums", page.n(page.o.albums)],
                    ["Size", page.o.sizeText || "–"]
                ]
                delegate: ColumnLayout {
                    required property var modelData
                    spacing: 0
                    QQC2.Label {
                        text: modelData[1]
                        font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.6
                        font.weight: Font.Light
                    }
                    QQC2.Label { text: modelData[0]; opacity: 0.7 }
                }
            }
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextDelegate {
            text: page.o.busy ? "Counting…" : (page.o.libraryError ? "Couldn't read the library" : "Lossless")
            description: page.o.libraryError
                         ? page.o.libraryError
                         : (page.o.tracks ? page.n(page.o.lossless) + " of " + page.n(page.o.tracks)
                                            + " tracks are lossless · " + page.ago(page.o.time) : "")
        }
    }

    // ---- Jellyfin
    FormCard.FormHeader { title: "Jellyfin" }
    FormCard.FormCard {
        FormCard.FormButtonDelegate {
            visible: !page.o.jellyfin
            icon.name: "configure"
            text: "Not set up"
            description: "Set it up to copy playlists and favourites, and sync plays"
            onClicked: applicationWindow().openFrom(applicationWindow().pageStack.get(0), "SettingsPage", {}, false)
        }
        FormCard.FormTextDelegate {
            visible: !!page.o.jellyfin && !!page.o.jfError
            icon.name: "dialog-warning"
            text: "Couldn't reach Jellyfin"
            description: page.o.jfError || ""
        }
        GridLayout {
            visible: !!page.o.jellyfin && !page.o.jfError
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing
            columns: page.width > Kirigami.Units.gridUnit * 28 ? 3 : 2
            rowSpacing: Kirigami.Units.largeSpacing
            columnSpacing: Kirigami.Units.largeSpacing * 2

            Repeater {
                model: [
                    ["Favourites", page.n(page.o.favourites)],
                    ["Playlists", page.n(page.o.playlists)],
                    ["Tracks in Jellyfin", page.n(page.o.jfTracks)]
                ]
                delegate: ColumnLayout {
                    required property var modelData
                    spacing: 0
                    QQC2.Label {
                        text: modelData[1]
                        font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.6
                        font.weight: Font.Light
                    }
                    QQC2.Label { text: modelData[0]; opacity: 0.7 }
                }
            }
        }
        FormCard.FormDelegateSeparator { visible: !!page.o.jellyfin && !page.o.jfError }
        FormCard.FormTextDelegate {
            visible: !!page.o.jellyfin && !page.o.jfError
            icon.name: "network-server"
            text: page.o.jfUser || ""
            description: page.o.jfWhere || ""
        }
    }
}
