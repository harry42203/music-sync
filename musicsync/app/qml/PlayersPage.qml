// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page
    objectName: "PlayersPage"
    title: "Players"

    actions: [
        Kirigami.Action {
            text: "Add Player"
            icon.name: "list-add"
            onTriggered: applicationWindow().openFrom(page, "AddPlayerPage")
        },
        Kirigami.Action {
            text: "Settings"
            icon.name: "configure"
            displayHint: Kirigami.DisplayHint.IconOnly
            onTriggered: applicationWindow().openFrom(page, "SettingsPage")
        }
    ]

    ListView {
        id: list
        model: backend.players
        currentIndex: -1

        Kirigami.PlaceholderMessage {
            anchors.centerIn: parent
            width: parent.width - Kirigami.Units.gridUnit * 4
            visible: list.count === 0
            icon.name: "multimedia-player"
            text: "No players yet"
            explanation: backend.settings.source ? "Plug in a music player or SD card, then add it."
                                                 : "First choose where your music comes from, then add a player."
            helpfulAction: backend.settings.source
                ? addAction : settingsAction
            Kirigami.Action { id: addAction; text: "Add Player"; icon.name: "list-add"; onTriggered: applicationWindow().openFrom(page, "AddPlayerPage") }
            Kirigami.Action { id: settingsAction; text: "Choose Music Source"; icon.name: "folder-music"; onTriggered: applicationWindow().openFrom(page, "SettingsPage", {}, false) }
        }

        delegate: QQC2.ItemDelegate {
            id: row
            required property var modelData
            readonly property var sync: backend.syncs[modelData.id]
            readonly property bool running: modelData.busy
            readonly property var prog: sync ? sync.progress : null

            width: ListView.view.width
            highlighted: applicationWindow().selectedPlayer === modelData.id
            onClicked: applicationWindow().openFrom(page, "PlayerPage", { playerId: modelData.id })

            contentItem: RowLayout {
                spacing: Kirigami.Units.largeSpacing

                Kirigami.Icon {
                    source: modelData.ipod ? "multimedia-player-apple-ipod" : "multimedia-player"
                    fallback: "audio-x-generic"
                    Layout.preferredWidth: Kirigami.Units.iconSizes.medium
                    Layout.preferredHeight: Kirigami.Units.iconSizes.medium
                    opacity: modelData.connected ? 1 : 0.4
                }

                ColumnLayout {
                    spacing: 0
                    Layout.fillWidth: true

                    QQC2.Label {
                        text: modelData.name
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }
                    QQC2.Label {
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        font: Kirigami.Theme.smallFont
                        opacity: 0.7
                        text: {
                            if (row.running && row.sync) {
                                const ph = row.sync.phase
                                if (ph === "scanning") return "Scanning the library…"
                                if (ph === "finishing") return "Finishing…"
                                if (ph === "stopping") return "Stopping safely…"
                                if (row.sync.mode === "preview") return "Preparing a preview…"
                                if (ph === "asking") return "It won't all fit: open it to choose"
                                if (row.prog) return "Syncing · " + row.prog.done + " of " + row.prog.total
                                    + (row.prog.eta ? " · done around " + backend.doneAround(row.prog.eta) : "")
                                return "Syncing…"
                            }
                            const fresh = modelData.newTracks ? modelData.newTracks + " new track(s) · " : ""
                            if (!modelData.connected) return fresh + "Not plugged in · last sync " + modelData.lastSync
                            if (!modelData.mounted) return fresh + "Plugged in · last sync " + modelData.lastSync
                            return fresh + modelData.freeText + " free · last sync " + modelData.lastSync
                        }
                    }
                    QQC2.ProgressBar {
                        Layout.fillWidth: true
                        visible: row.running && row.prog !== null && row.sync.phase !== "finishing"
                        from: 0
                        to: row.prog ? Math.max(row.prog.total, 1) : 1
                        value: row.prog ? row.prog.done : 0
                    }
                    QQC2.ProgressBar {
                        Layout.fillWidth: true
                        visible: row.running && (row.prog === null || row.sync.phase === "finishing")
                        indeterminate: true
                    }
                }
            }
        }
    }
}
