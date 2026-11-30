// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    property string playerId
    readonly property var player: applicationWindow().playerById(playerId)
    readonly property var sync: backend.syncs[playerId]
    readonly property bool running: player !== null && player.busy
    readonly property bool syncShown: sync !== undefined && sync !== null && sync.mode !== "preview"
    // Check iPod or a restore running (they and a sync don't run together)
    property bool checking: false
    property bool restoring: false
    readonly property bool ipodBusy: checking || restoring

    objectName: "PlayerPage"
    title: player ? player.name : "Player"
    titleDelegate: Component { ClosableTitle { target: page } }

    actions: [
        Kirigami.Action {
            text: "Sync"
            icon.name: "view-refresh"
            enabled: page.player !== null && page.player.connected && !page.running && !page.ipodBusy
            onTriggered: backend.start(page.playerId, "sync")
        },
        Kirigami.Action {
            text: "Preview"
            icon.name: "document-preview"
            enabled: page.player !== null && page.player.connected && !page.running && !page.ipodBusy
            onTriggered: {
                backend.start(page.playerId, "preview")
                applicationWindow().openFrom(page, "PreviewPage", { playerId: page.playerId }, false)
            }
        },
        Kirigami.Action {
            text: "Eject"
            icon.name: "media-eject"
            enabled: page.player !== null && page.player.mounted && !page.running && !page.ipodBusy
            onTriggered: backend.eject(page.playerId)
        }
    ]

    // ---- what's on it, as of its last sync (remembered on this computer, so
    // it shows when the player isn't plugged in too)
    readonly property var counts: player && player.counts ? player.counts : ({})
    readonly property bool hasCounts: counts.songs !== undefined
    function n(x) { return (x || 0).toLocaleString(Qt.locale(), "f", 0) }
    function formatsText() {
        const c = counts
        if (!c.songs) return ""
        if (c.mp3 === c.songs) return "All files MP3"
        if (c.lossless === c.songs) return "All files lossless"
        let bits = []
        if (c.mp3) bits.push(n(c.mp3) + " MP3")
        if (c.lossless) bits.push(n(c.lossless) + " lossless")
        if (c.other) bits.push(n(c.other) + " other (AAC, Ogg, Opus)")
        return bits.join(" · ")
    }

    FormCard.FormHeader {
        visible: page.hasCounts
        title: "On the player"
    }
    FormCard.FormCard {
        visible: page.hasCounts
        // Laid out like the iPod's own Music menu: one row each, the count on the right
        Repeater {
            model: [
                ["Tracks", page.counts.songs, "audio-x-generic"],
                ["Artists", page.counts.artists, "view-media-artist"],
                ["Albums", page.counts.albums, "media-album-cover"],
                ["Podcasts", page.counts.episodes, "audio-headphones",
                 page.counts.shows ? page.counts.shows + (page.counts.shows === 1 ? " show" : " shows") : ""]
            ]
            delegate: ColumnLayout {
                required property var modelData
                required property int index
                Layout.fillWidth: true
                spacing: 0
                FormCard.FormDelegateSeparator { visible: index > 0 }
                FormCard.FormTextDelegate {
                    Layout.fillWidth: true
                    icon.name: modelData[2]
                    text: modelData[0]
                    description: modelData[3] || ""
                    trailing: QQC2.Label {
                        text: page.n(modelData[1])
                        font.weight: Font.DemiBold
                    }
                }
            }
        }
        // Plays, on a player that counts them (Apple's firmware, Rockbox)
        FormCard.FormDelegateSeparator { visible: page.counts.listens !== undefined }
        FormCard.FormTextDelegate {
            visible: page.counts.listens !== undefined
            icon.name: "media-playback-start"
            text: "Listens"
            trailing: QQC2.Label {
                text: page.n(page.counts.listens)
                font.weight: Font.DemiBold
            }
        }
        FormCard.FormDelegateSeparator { visible: page.counts.listens_sent !== undefined }
        FormCard.FormTextDelegate {
            visible: page.counts.listens_sent !== undefined
            icon.name: "document-import"
            text: "Imported to Jellyfin at the last sync"
            trailing: QQC2.Label {
                text: page.n(page.counts.listens_sent)
                font.weight: Font.DemiBold
            }
        }
        FormCard.FormDelegateSeparator { visible: page.counts.mp3 !== undefined }
        FormCard.FormTextDelegate {
            visible: page.counts.mp3 !== undefined
            icon.name: "audio-x-generic"
            text: page.formatsText()
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextDelegate {
            icon.name: "view-history"
            text: "As of its last sync"
            description: page.player ? page.player.countsWhen : ""
        }
    }

    // The live sync screen, while syncing (and its summary afterwards)
    SyncView {
        Layout.fillWidth: true
        Layout.topMargin: Kirigami.Units.largeSpacing
        visible: page.syncShown
        sync: page.syncShown ? page.sync : null
        playerId: page.playerId
    }

    FormCard.FormHeader {
        title: "Player"
    }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            icon.name: page.player && page.player.ipod ? "multimedia-player-apple-ipod" : "multimedia-player"
            text: page.player ? (page.player.connected ? (page.player.drive || "Plugged in") : "Not plugged in") : ""
            description: page.player && page.player.connected
                         ? (page.player.mounted ? page.player.mountpoint : "Plugged in, not mounted yet (it's mounted when it syncs)")
                         : "Its settings are kept on the player: plug it in to sync it or change them."
        }
        FormCard.FormDelegateSeparator { visible: page.player && page.player.mounted }
        FormCard.AbstractFormDelegate {
            visible: page.player !== null && page.player.mounted
            background: null
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                QQC2.Label {
                    text: page.player ? (page.player.usedText + " used · " + page.player.freeText + " free of " + page.player.totalText) : ""
                }
                QQC2.ProgressBar {
                    Layout.fillWidth: true
                    from: 0
                    to: page.player ? Math.max(page.player.total, 1) : 1
                    value: page.player ? page.player.used : 0
                }
            }
        }
        FormCard.FormDelegateSeparator { visible: newItem.visible }
        FormCard.FormTextDelegate {
            id: newItem
            visible: page.player !== null && page.player.newTracks > 0
            icon.name: "emblem-music-symbolic"
            text: "New music"
            description: page.player ? page.player.newSummary + " added since its last sync" : ""
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextDelegate {
            icon.name: "view-history"
            text: "Last sync"
            description: page.player ? page.player.lastSync : ""
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextDelegate {
            icon.name: backend.settings.source === "nas" ? "folder-network" : "folder-music"
            text: "Music from"
            description: backend.settings.source_text
        }
        FormCard.FormDelegateSeparator { visible: page.player && page.player.rockbox }
        FormCard.FormTextDelegate {
            visible: page.player !== null && page.player.rockbox
            icon.name: "dialog-information"
            text: page.player && page.player.rockwheel ? "RockWheel " + page.player.rockwheel + " is on this player"
                                                       : "Rockbox is on this player"
            description: page.player && page.player.rockwheel
                         ? "It plays from Apple's database: its plays and ratings come back with Apple's at each sync, and it updates its library by itself."
                         : "Its plays and favourites are collected at each sync. After a sync, update Rockbox's database (or turn on Auto Update)."
        }
    }

    FormCard.FormHeader {
        title: "Music on it"
    }
    FormCard.FormCard {
        FormCard.FormButtonDelegate {
            icon.name: "view-list-tree"
            text: "Skip list"
            description: "Choose what's left off this player (or every player)"
            enabled: page.player !== null && page.player.connected
            onClicked: applicationWindow().openFrom(page, "SkipPage", { playerId: page.playerId })
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            icon.name: "audio-headphones"
            text: "Podcasts"
            description: page.player && page.player.podcasts
                         ? page.player.podcasts + (page.player.podcasts === 1 ? " show" : " shows") + " · new episodes go on after the music"
                         : "Shows to keep up to date on this player"
            enabled: page.player !== null && page.player.connected
            onClicked: applicationWindow().openFrom(page, "PodcastsPage", { playerId: page.playerId })
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            icon.name: "configure"
            text: "Player settings"
            description: "File names, format, art, playlists, limits…"
            enabled: page.player !== null && page.player.connected
            onClicked: applicationWindow().openFrom(page, "ProfilePage", { playerId: page.playerId, prof: backend.profileFor(page.playerId) })
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            icon.name: "edit-redo"
            text: "Rebuild"
            description: "Write everything on the player again"
            enabled: page.player !== null && page.player.connected && !page.running
            onClicked: rebuildDialog.open()
        }
        FormCard.FormDelegateSeparator { visible: page.player !== null && page.player.ipod }
        FormCard.FormButtonDelegate {
            visible: page.player !== null && page.player.ipod
            icon.name: "view-preview"
            text: "Redo Cover Art"
            description: "Make every track's picture in the iPod's menus again, for pictures showing the wrong album"
            enabled: page.player !== null && page.player.connected && !page.running && !page.ipodBusy
            onClicked: artDialog.open()
        }
        FormCard.FormDelegateSeparator { visible: page.player !== null && page.player.ipod }
        FormCard.FormButtonDelegate {
            visible: page.player !== null && page.player.ipod
            icon.name: "checkmark"
            text: "Check iPod"
            description: page.checking ? "Checking…" : "Look for problems with its database, music files and cover art (changes nothing; about a minute)"
            enabled: page.player !== null && page.player.connected && !page.running && !page.ipodBusy
            onClicked: {
                checkDialog.report = null
                checkDialog.picturesRead = 0
                checkDialog.picturesTotal = 0
                page.checking = true
                checkDialog.open()
                backend.checkIpod(page.playerId)
            }
        }
        FormCard.FormDelegateSeparator { visible: page.player !== null && page.player.ipod }
        FormCard.FormButtonDelegate {
            visible: page.player !== null && page.player.ipod
            icon.name: "document-revert"
            text: "Restore a Back-up"
            description: page.restoring ? "Restoring…" : "Its database is backed up on this computer at each sync: put an earlier copy back if the iPod's menus go wrong"
            enabled: page.player !== null && page.player.connected && !page.running && !page.ipodBusy
            onClicked: {
                restoreDialog.backups = backend.ipodBackups(page.playerId)
                restoreDialog.chosen = ""
                restoreDialog.open()
            }
        }
        FormCard.FormDelegateSeparator { visible: page.player && !page.player.connected }
        FormCard.FormButtonDelegate {
            visible: page.player !== null && !page.player.connected
            icon.name: "edit-delete-remove"
            text: "Forget this player"
            description: "Removes it from this computer's list (nothing on the player changes)"
            onClicked: {
                backend.forget(page.playerId)
                applicationWindow().closePage(page)
            }
        }
    }

    Kirigami.PromptDialog {
        id: artDialog
        title: "Redo the cover art?"
        subtitle: "This syncs the iPod and makes every track's picture again from your library. The music stays as it is. It takes a few minutes."
        standardButtons: Kirigami.Dialog.Cancel
        customFooterActions: [
            Kirigami.Action {
                text: "Redo Cover Art"
                icon.name: "view-preview"
                onTriggered: {
                    backend.start(page.playerId, "art")
                    artDialog.close()
                }
            }
        ]
    }

    Connections {
        target: backend
        function onIpodCheckProgress(pid, done, total) {
            if (pid === page.playerId) {
                checkDialog.picturesRead = done
                checkDialog.picturesTotal = total
            }
        }
        function onIpodChecked(pid, result) {
            if (pid === page.playerId) {
                page.checking = false
                checkDialog.report = result
            }
        }
        function onIpodRestored(pid, ok, message) {
            if (pid === page.playerId) {
                page.restoring = false
                restoredMessage.type = ok ? Kirigami.MessageType.Positive : Kirigami.MessageType.Error
                restoredMessage.text = message
                restoredMessage.ok = ok
                restoredMessage.visible = true
            }
        }
    }

    Kirigami.InlineMessage {
        id: restoredMessage
        property bool ok: false
        Layout.fillWidth: true
        Layout.maximumWidth: Kirigami.Units.gridUnit * 30
        Layout.alignment: Qt.AlignHCenter
        Layout.topMargin: Kirigami.Units.largeSpacing
        visible: false
        showCloseButton: true
        actions: [
            Kirigami.Action {
                visible: restoredMessage.ok
                text: "Sync Now"
                icon.name: "view-refresh"
                enabled: page.player !== null && page.player.connected && !page.running && !page.ipodBusy
                onTriggered: {
                    restoredMessage.visible = false
                    backend.start(page.playerId, "sync")
                }
            }
        ]
    }

    Kirigami.Dialog {
        id: checkDialog
        // (not "result" or "done": a Dialog has those already)
        property var report: null
        property int picturesRead: 0
        property int picturesTotal: 0
        readonly property var problems: report ? report.rows.filter(r => r.problem) : []
        title: "Check iPod"
        preferredWidth: Kirigami.Units.gridUnit * 36
        padding: Kirigami.Units.largeSpacing
        standardButtons: Kirigami.Dialog.Close
        ColumnLayout {
            spacing: Kirigami.Units.largeSpacing
            // While it runs
            RowLayout {
                visible: checkDialog.report === null
                spacing: Kirigami.Units.largeSpacing
                QQC2.BusyIndicator { running: checkDialog.report === null }
                QQC2.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: checkDialog.picturesTotal > 0
                          ? "Reading the cover art: " + page.n(checkDialog.picturesRead) + " of " + page.n(checkDialog.picturesTotal) + " tracks…"
                          : "Checking the database and the music files…"
                }
            }
            // The result
            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: checkDialog.report !== null
                type: checkDialog.report && checkDialog.report.error ? Kirigami.MessageType.Error
                      : checkDialog.problems.length ? Kirigami.MessageType.Warning : Kirigami.MessageType.Positive
                text: !checkDialog.report ? ""
                      : checkDialog.report.error ? checkDialog.report.error
                      : checkDialog.problems.length
                        ? (checkDialog.problems.length === 1 ? "1 problem found. " : checkDialog.problems.length + " problems found. ")
                          + checkDialog.report.advice.join(" ")
                        : "No problems found. Nothing was changed."
            }
            QQC2.ScrollView {
                id: checkScroll
                visible: checkDialog.report !== null && checkDialog.report.rows.length > 0
                Layout.fillWidth: true
                Layout.preferredHeight: Kirigami.Units.gridUnit * 22
                ColumnLayout {
                    width: checkScroll.availableWidth
                    spacing: Kirigami.Units.smallSpacing
                    Repeater {
                        model: checkDialog.report ? checkDialog.report.rows : []
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: Kirigami.Units.largeSpacing
                            Kirigami.Icon {
                                Layout.alignment: Qt.AlignTop
                                implicitWidth: Kirigami.Units.iconSizes.small
                                implicitHeight: Kirigami.Units.iconSizes.small
                                source: modelData.problem ? "data-warning" : "checkmark"
                                opacity: modelData.problem ? 1 : 0.5
                            }
                            QQC2.Label {
                                Layout.alignment: Qt.AlignTop
                                Layout.preferredWidth: Kirigami.Units.gridUnit * 11
                                wrapMode: Text.Wrap
                                text: modelData.label
                                font.weight: Font.DemiBold
                            }
                            QQC2.Label {
                                Layout.fillWidth: true
                                wrapMode: Text.Wrap
                                text: modelData.value
                            }
                        }
                    }
                }
            }
        }
    }

    Kirigami.Dialog {
        id: restoreDialog
        property var backups: []
        property string chosen: ""
        title: "Restore a Back-up"
        preferredWidth: Kirigami.Units.gridUnit * 32
        padding: Kirigami.Units.largeSpacing
        standardButtons: Kirigami.Dialog.Cancel
        customFooterActions: [
            Kirigami.Action {
                text: "Restore"
                icon.name: "document-revert"
                enabled: restoreDialog.chosen !== ""
                onTriggered: {
                    page.restoring = true
                    restoredMessage.visible = false
                    backend.restoreIpod(page.playerId, restoreDialog.chosen)
                    restoreDialog.close()
                }
            }
        ]
        ColumnLayout {
            spacing: Kirigami.Units.largeSpacing
            QQC2.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: restoreDialog.backups.length
                      ? "Puts the iPod's database back as it was at the start of that sync. Plays, ratings and the On-The-Go playlist made on the iPod since its last sync are lost. Then sync it: that puts back the music added since, takes off what's gone, and makes the cover art again. The music files themselves aren't touched."
                      : "There are no back-ups yet. One is made on this computer at the start of each sync."
            }
            Repeater {
                model: restoreDialog.backups
                delegate: FormCard.FormRadioDelegate {
                    required property var modelData
                    Layout.fillWidth: true
                    text: modelData.when
                    description: modelData.detail
                    checked: restoreDialog.chosen === modelData.name
                    onToggled: if (checked) restoreDialog.chosen = modelData.name
                }
            }
        }
    }

    Kirigami.PromptDialog {
        id: rebuildDialog
        title: "Rebuild the player?"
        subtitle: "Every track is converted and written again. This takes a long time, and is only needed if something on the player looks wrong."
        standardButtons: Kirigami.Dialog.Cancel
        customFooterActions: [
            Kirigami.Action {
                text: "Rebuild"
                icon.name: "edit-redo"
                onTriggered: {
                    backend.start(page.playerId, "rebuild")
                    rebuildDialog.close()
                }
            }
        ]
    }
}
