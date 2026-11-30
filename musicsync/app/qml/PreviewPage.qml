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
    readonly property var sync: backend.syncs[playerId]
    readonly property var pv: (sync && sync.mode === "preview" && sync.preview) ? sync.preview : null
    readonly property bool ready: !!pv
    readonly property bool failed: !!(sync && sync.mode === "preview" && sync.error)
    readonly property bool waiting: !ready && !failed
    property string showing: ""   // which full list is open
    readonly property var pod: pv && pv.podcasts ? pv.podcasts : null

    objectName: "PreviewPage"
    title: "Preview"
    titleDelegate: Component { ClosableTitle { target: page } }

    actions: [
        Kirigami.Action {
            text: "Sync Now"
            icon.name: "view-refresh"
            enabled: page.ready
            onTriggered: {
                backend.start(page.playerId, "sync")
                applicationWindow().closePage(page)
            }
        }
    ]

    function n(x) { return (x || 0).toLocaleString(Qt.locale(), "f", 0) }

    Kirigami.LoadingPlaceholder {
        Layout.alignment: Qt.AlignHCenter
        Layout.topMargin: Kirigami.Units.gridUnit * 8
        visible: page.waiting
        text: page.sync && page.sync.scanned ? "Scanning the library · " + page.n(page.sync.scanned) + " tracks" : "Scanning the library…"
    }

    Kirigami.InlineMessage {
        Layout.fillWidth: true
        Layout.margins: Kirigami.Units.largeSpacing
        visible: page.failed
        type: Kirigami.MessageType.Error
        text: page.sync && page.sync.error ? page.sync.error : ""
    }

    FormCard.FormHeader {
        visible: page.ready
        title: page.pv && page.pv.write.length === 0 && page.pv.remove.length === 0 && page.pv.renames.length === 0
               && !(page.pod && (page.pod.add.length || page.pod.remove.length))
               ? "Nothing new: everything's already on the player" : "What a sync would do (nothing has been changed)"
    }
    FormCard.FormCard {
        visible: page.ready
        FormCard.FormButtonDelegate {
            icon.name: "list-add"
            text: page.pv ? "Write " + page.n(page.pv.tracks) + " track(s) in " + page.n(page.pv.albums) + " album(s)"
                            + (page.pv.extras ? " and " + page.n(page.pv.extras) + " cover(s) and lyrics" : "") : ""
            enabled: page.pv && page.pv.write.length > 0
            onClicked: page.showing = page.showing === "write" ? "" : "write"
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            icon.name: "edit-rename"
            text: page.pv ? "Rename " + page.n(page.pv.renames.length) + " file(s) to their new names" : ""
            enabled: page.pv && page.pv.renames.length > 0
            onClicked: page.showing = page.showing === "renames" ? "" : "renames"
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            icon.name: "list-remove"
            text: page.pv ? "Remove " + page.n(page.pv.remove.length) + " file(s) or track(s) no longer wanted" : ""
            enabled: page.pv && page.pv.remove.length > 0
            onClicked: page.showing = page.showing === "remove" ? "" : "remove"
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextDelegate {
            icon.name: "dialog-ok-apply"
            text: page.pv ? "Keep " + page.n(page.pv.uptodate) + " track(s) already on the player" : ""
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextDelegate {
            icon.name: "view-hidden"
            text: page.pv ? "Leave off " + page.n(page.pv.skipped) + " track(s) on the skip list"
                            + (page.pv.not_listed ? " and " + page.n(page.pv.not_listed) + " not in a playlist" : "") : ""
        }
        FormCard.FormDelegateSeparator { visible: page.ready && page.pv.playlists.length > 0 }
        FormCard.FormButtonDelegate {
            visible: page.ready && page.pv.playlists.length > 0
            icon.name: "view-media-playlist"
            text: page.pv ? page.pv.playlists.length + " playlist(s)" : ""
            onClicked: page.showing = page.showing === "playlists" ? "" : "playlists"
        }
        FormCard.FormDelegateSeparator { visible: page.pod !== null }
        FormCard.FormButtonDelegate {
            visible: page.pod !== null
            icon.name: "download"
            text: page.pod ? "Download " + page.n(page.pod.add.length) + " podcast episode(s)" : ""
            description: "After the music; each is deleted from this computer once it's on the player"
            enabled: page.pod !== null && page.pod.add.length > 0
            onClicked: page.showing = page.showing === "podAdd" ? "" : "podAdd"
        }
        FormCard.FormDelegateSeparator { visible: page.pod !== null && page.pod.remove.length > 0 }
        FormCard.FormButtonDelegate {
            visible: page.pod !== null && page.pod.remove.length > 0
            icon.name: "list-remove"
            text: page.pod ? "Remove " + page.n(page.pod.remove.length) + " episode(s): played, not started in 30 days, or replaced by newer ones" : ""
            onClicked: page.showing = page.showing === "podRemove" ? "" : "podRemove"
        }
    }

    FormCard.FormHeader {
        visible: page.ready && page.pv.notes.length > 0
        title: "Notes"
    }
    FormCard.FormCard {
        visible: page.ready && page.pv.notes.length > 0
        Repeater {
            model: page.pv ? page.pv.notes : []
            delegate: FormCard.FormTextDelegate {
                required property var modelData
                icon.name: modelData.kind === "warn" ? "dialog-warning" : "dialog-information"
                text: modelData.text
            }
        }
    }

    FormCard.FormHeader {
        visible: page.showing !== ""
        title: ({write: "To write", renames: "To rename", remove: "To remove", playlists: "Playlists",
                 podAdd: "Podcast episodes to download", podRemove: "Podcast episodes to remove"})[page.showing] || ""
    }
    FormCard.FormCard {
        visible: page.showing !== ""
        Repeater {
            model: {
                if (!page.pv) return []
                if (page.showing === "write") return page.pv.write.slice(0, 2000).map(w => w.file + "   " + w.action)
                if (page.showing === "renames") return page.pv.renames.slice(0, 2000).map(r => r.from + "  →  " + r.to)
                if (page.showing === "remove") return page.pv.remove.slice(0, 2000)
                if (page.showing === "playlists") return page.pv.playlists.map(p => p.name + "  (" + p.tracks + " tracks)")
                if (page.showing === "podAdd" && page.pod) return page.pod.add.map(e => e.show + ": " + e.title)
                if (page.showing === "podRemove" && page.pod)
                    return page.pod.remove.map(e => e.show + ": " + e.title + (e.played ? "  (played)" : ""))
                return []
            }
            delegate: QQC2.Label {
                required property var modelData
                Layout.fillWidth: true
                Layout.leftMargin: Kirigami.Units.largeSpacing
                Layout.rightMargin: Kirigami.Units.largeSpacing
                elide: Text.ElideMiddle
                text: modelData
            }
        }
    }
}
