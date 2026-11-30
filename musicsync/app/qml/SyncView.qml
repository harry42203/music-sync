// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

// The live sync screen: everything nano-sync's dashboard showed.
ColumnLayout {
    id: view

    property var sync: null
    property string playerId
    // (Python's None arrives as undefined: everything here is null instead, so
    // "!== null" checks and the bindings that read these behave)
    readonly property var prog: sync && sync.progress ? sync.progress : null
    readonly property var plan: sync && sync.plan ? sync.plan : null
    readonly property var summary: sync && sync.summary ? sync.summary : null
    readonly property var podcast: sync && sync.podcast ? sync.podcast : null
    readonly property string phase: sync ? sync.phase : ""
    readonly property bool live: ["starting", "scanning", "asking", "syncing", "podcasts", "stopping", "finishing"].indexOf(phase) >= 0
    property bool confirmStop: false

    spacing: 0

    function pct(a, b) { return b > 0 ? Math.floor(a * 100 / b) : 0 }
    function phaseText() {
        switch (phase) {
        case "starting": return "Starting…"
        case "scanning": return "Scanning the library" + (sync.scanned ? " · " + sync.scanned.toLocaleString(Qt.locale(), "f", 0) + " tracks" : "") + "…"
        case "asking": return "It won't all fit"
        case "syncing": return sync.mode === "rebuild" ? "Rebuilding" : "Syncing"
        case "podcasts": return "Podcasts"
        case "stopping": return "Stopping safely"
        case "finishing": return "Finishing"
        case "finished": return "Finished"
        case "stopped": return "Stopped"
        case "failed": return "Couldn't sync"
        }
        return phase
    }
    function n(x) { return (x || 0).toLocaleString(Qt.locale(), "f", 0) }

    FormCard.FormHeader {
        title: view.phaseText()
    }

    FormCard.FormCard {
        // ---- error before it could start
        FormCard.FormTextDelegate {
            visible: view.sync !== null && view.sync.error !== null && view.sync.error !== undefined
            icon.name: "dialog-error"
            text: "Couldn't sync"
            description: view.sync && view.sync.error ? view.sync.error : ""
        }

        // ---- the music won't all fit: what to do (the sync waits)
        FormCard.AbstractFormDelegate {
            visible: view.phase === "asking" && !!view.sync.wontfit
            background: null
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                QQC2.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: view.sync && view.sync.wontfit ? view.sync.wontfit.text : ""
                }
                QQC2.CheckBox {
                    id: rememberFit
                    Layout.fillWidth: true
                    text: "Remember this choice (later syncs, plug-in ones too, do the same without asking)"
                }
                RowLayout {
                    QQC2.Button {
                        text: "Sync What Fits"
                        icon.name: "media-playback-start"
                        onClicked: backend.answerWontFit(view.playerId, true, rememberFit.checked)
                    }
                    QQC2.Button {
                        text: "Don't Sync"
                        icon.name: "dialog-cancel"
                        onClicked: backend.answerWontFit(view.playerId, false, rememberFit.checked)
                    }
                }
            }
        }

        // ---- progress
        FormCard.AbstractFormDelegate {
            visible: view.prog !== null
            background: null
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing

                RowLayout {
                    Layout.fillWidth: true
                    QQC2.Label {
                        text: view.prog ? view.pct(view.prog.done, view.prog.total) + "%" : ""
                        font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.6
                        font.weight: Font.Light
                    }
                    Item { Layout.fillWidth: true }
                    QQC2.Label {
                        opacity: 0.7
                        text: view.prog ? backend.duration(view.prog.elapsed)
                                          + (view.prog.eta ? " elapsed · about " + backend.duration(view.prog.eta) + " left · done around "
                                                             + backend.doneAround(view.prog.eta) : "")
                                        : ""
                    }
                }
                QQC2.ProgressBar {
                    Layout.fillWidth: true
                    from: 0
                    to: view.prog ? Math.max(view.prog.total, 1) : 1
                    value: view.prog ? view.prog.done : 0
                }

                GridLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: Kirigami.Units.smallSpacing
                    columns: view.width > Kirigami.Units.gridUnit * 30 ? 4 : 2
                    columnSpacing: Kirigami.Units.largeSpacing * 2
                    rowSpacing: Kirigami.Units.smallSpacing

                    Repeater {
                        model: view.prog ? [
                            ["Tracks", view.n(view.prog.written) + " of " + view.n(view.prog.tracks_total)],
                            ["Covers and lyrics", view.n(view.prog.extras) + " of " + view.n(view.prog.extras_total)],
                            ["Artists", view.n(view.prog.artists_done) + " of " + view.n(view.prog.artists_total)],
                            ["Failed", view.n(view.prog.failed)],
                            ["Written", backend.size(view.prog.bytes)],
                            ["Already up to date", view.n(view.prog.uptodate)],
                            ["Left off (skip list)", view.n(view.prog.skipped)],
                            ["Removed", view.n(view.prog.removed)]
                        ] : []
                        delegate: ColumnLayout {
                            required property var modelData
                            spacing: 0
                            visible: !(modelData[0] === "Covers and lyrics" && view.prog.extras_total === 0)
                            QQC2.Label { text: modelData[0]; font: Kirigami.Theme.smallFont; opacity: 0.7 }
                            QQC2.Label {
                                text: modelData[1]
                                color: modelData[0] === "Failed" && view.prog.failed > 0 ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
                            }
                        }
                    }
                }
            }
        }

        // ---- now writing, and converting ahead
        FormCard.FormDelegateSeparator { visible: nowItem.visible }
        FormCard.FormTextDelegate {
            id: nowItem
            visible: view.prog !== null && !!view.prog.now && view.phase === "syncing"
            icon.name: "document-save"
            text: view.prog && view.prog.now ? view.prog.now.file : ""
            description: view.prog && view.prog.now
                         ? view.prog.now.artist + (view.prog.now.album ? " · " + view.prog.now.album : "")
                           + " · " + view.prog.now.n + " of " + view.prog.now.of
                         : ""
        }
        FormCard.FormDelegateSeparator { visible: aheadItem.visible }
        FormCard.AbstractFormDelegate {
            id: aheadItem
            visible: view.prog !== null && view.prog.converting.length > 0 && view.phase === "syncing"
            background: null
            contentItem: ColumnLayout {
                spacing: 2
                QQC2.Label {
                    text: "Converting · " + (view.prog ? view.prog.threads + " of " + view.prog.jobs + " at once · "
                                                       + view.prog.ready + " ready to write" : "")
                    font: Kirigami.Theme.smallFont
                    opacity: 0.7
                }
                Repeater {
                    model: view.prog ? view.prog.converting : []
                    delegate: RowLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        QQC2.Label { text: modelData.action; Layout.preferredWidth: Kirigami.Units.gridUnit * 4; opacity: 0.7 }
                        QQC2.Label { text: modelData.file; elide: Text.ElideRight; Layout.fillWidth: true }
                    }
                }
                QQC2.Label {
                    visible: view.prog && view.prog.converting_more > 0
                    text: view.prog ? "+" + view.prog.converting_more + " more" : ""
                    opacity: 0.7
                }
            }
        }

        // ---- podcasts (after the music)
        FormCard.FormDelegateSeparator { visible: podItem.visible }
        FormCard.AbstractFormDelegate {
            id: podItem
            visible: view.phase === "podcasts" && view.podcast !== null
            background: null
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                QQC2.Label {
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                    text: view.podcast ? view.podcast.episode : ""
                }
                QQC2.ProgressBar {
                    Layout.fillWidth: true
                    from: 0
                    to: view.podcast && view.podcast.size ? view.podcast.size : 1
                    value: view.podcast ? view.podcast.got : 0
                    indeterminate: !view.podcast || !view.podcast.size
                }
                QQC2.Label {
                    font: Kirigami.Theme.smallFont
                    opacity: 0.7
                    text: view.podcast
                          ? "Episode " + view.podcast.n + " of " + view.podcast.of + " · downloading "
                            + backend.size(view.podcast.got) + (view.podcast.size ? " of " + backend.size(view.podcast.size) : "")
                            + " · deleted from this computer once it's on the player"
                          : ""
                }
            }
        }

        // ---- system
        FormCard.FormDelegateSeparator { visible: sysItem.visible }
        FormCard.FormTextDelegate {
            id: sysItem
            visible: view.prog !== null && view.live
            icon.name: "speedometer"
            text: "System"
            description: {
                if (!view.prog) return ""
                let bits = []
                if (view.prog.cpu != null) bits.push("CPU " + Math.round(view.prog.cpu) + "%")
                if (view.prog.write_speed != null) bits.push("writing " + backend.size(view.prog.write_speed) + "/s")
                if (view.prog.pending != null) bits.push(backend.size(view.prog.pending) + " waiting in memory")
                bits.push(backend.size(view.prog.space_free) + " free on the player")
                return bits.join(" · ")
            }
        }

        // ---- finishing
        FormCard.FormDelegateSeparator { visible: finishItem.visible }
        FormCard.AbstractFormDelegate {
            id: finishItem
            visible: view.phase === "finishing"
            background: null
            contentItem: RowLayout {
                spacing: Kirigami.Units.largeSpacing
                QQC2.BusyIndicator { running: finishItem.visible }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    QQC2.Label {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        text: view.sync && view.sync.stage ? view.sync.stage : "Finishing"
                    }
                    QQC2.Label {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        font: Kirigami.Theme.smallFont
                        opacity: 0.7
                        text: "Don't unplug it yet." + (view.prog && view.prog.pending
                                ? " " + backend.size(view.prog.pending) + " still to reach the player." : "")
                    }
                }
            }
        }

        // ---- summary
        FormCard.AbstractFormDelegate {
            visible: view.summary !== null
            background: null
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                Kirigami.Heading {
                    level: 3
                    text: view.summary
                          ? (view.summary.phase === "stopped" ? "Stopped" : "Synced") + " "
                            + view.n(view.summary.written) + " of " + view.n(view.summary.tracks_total) + " track(s)"
                            + (view.summary.extras_total ? ", " + view.n(view.summary.extras) + " covers and lyrics" : "")
                          : ""
                }
                QQC2.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: {
                        const s = view.summary
                        if (!s) return ""
                        let bits = [backend.size(s.bytes) + " in " + backend.duration(s.elapsed),
                                    view.n(s.on_player) + " tracks on the player",
                                    backend.size(s.space_free) + " free"]
                        if (s.removed) bits.push(view.n(s.removed) + " removed")
                        if (s.renamed) bits.push(view.n(s.renamed) + " renamed")
                        if (s.playlists !== null && s.playlists !== undefined) bits.push(s.playlists + " playlist(s)")
                        if (s.podcasts && (s.podcasts.written || s.podcasts.removed)) {
                            let pod = []
                            if (s.podcasts.written) pod.push(view.n(s.podcasts.written) + " new")
                            if (s.podcasts.removed) pod.push(view.n(s.podcasts.removed) + " removed")
                            bits.push("podcast episodes: " + pod.join(", "))
                        }
                        return bits.join(" · ")
                    }
                }
                Kirigami.InlineMessage {
                    Layout.fillWidth: true
                    visible: view.summary !== null && !!view.summary.halted
                    type: Kirigami.MessageType.Warning
                    text: view.summary && view.summary.halted ? view.summary.halted : ""
                }
                Kirigami.InlineMessage {
                    Layout.fillWidth: true
                    visible: view.summary !== null && !!view.summary.hint
                    type: Kirigami.MessageType.Information
                    text: view.summary && view.summary.hint ? view.summary.hint : ""
                }
                Repeater {
                    model: view.summary ? view.summary.failed.concat(view.summary.podcasts ? view.summary.podcasts.failed : []) : []
                    delegate: QQC2.Label {
                        required property var modelData
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        color: Kirigami.Theme.negativeTextColor
                        text: "✗ " + modelData.file + ": " + modelData.error
                    }
                }
                QQC2.Label {
                    visible: view.phase === "finished" || view.phase === "stopped"
                    text: "Safe to unplug."
                    color: Kirigami.Theme.positiveTextColor
                }
            }
        }

        // ---- log (notes, warnings, failures)
        FormCard.FormDelegateSeparator { visible: logItem.visible }
        FormCard.AbstractFormDelegate {
            id: logItem
            visible: view.sync !== null && view.sync.log.length > 0
            background: null
            contentItem: ColumnLayout {
                spacing: 2
                QQC2.Label { text: "Log"; font: Kirigami.Theme.smallFont; opacity: 0.7 }
                Repeater {
                    model: view.sync ? view.sync.log.slice(-12) : []
                    delegate: QQC2.Label {
                        required property var modelData
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        font: Kirigami.Theme.smallFont
                        text: modelData.text
                        color: modelData.kind === "fail" ? Kirigami.Theme.negativeTextColor
                             : modelData.kind === "warn" ? Kirigami.Theme.neutralTextColor
                             : modelData.kind === "done" ? Kirigami.Theme.positiveTextColor
                             : Kirigami.Theme.textColor
                    }
                }
            }
        }

        // ---- buttons
        FormCard.FormDelegateSeparator {}
        FormCard.AbstractFormDelegate {
            background: null
            contentItem: RowLayout {
                Item { Layout.fillWidth: true }
                QQC2.Button {
                    visible: view.live && view.phase !== "finishing" && view.phase !== "stopping" && !view.confirmStop
                    text: "Stop"
                    icon.name: "media-playback-stop"
                    onClicked: view.confirmStop = true
                }
                QQC2.Label {
                    visible: view.confirmStop && view.live
                    text: "Stop now? What's written is kept."
                }
                QQC2.Button {
                    visible: view.confirmStop && view.live
                    text: "Stop Safely"
                    icon.name: "media-playback-stop"
                    onClicked: { backend.stop(view.playerId); view.confirmStop = false }
                }
                QQC2.Button {
                    visible: view.confirmStop && view.live
                    text: "Keep Going"
                    onClicked: view.confirmStop = false
                }
                QQC2.Button {
                    visible: !view.live
                    text: "Eject"
                    icon.name: "media-eject"
                    onClicked: backend.eject(view.playerId)
                }
                QQC2.Button {
                    visible: !view.live
                    text: "Done"
                    icon.name: "dialog-ok"
                    onClicked: backend.dismiss(view.playerId)
                }
            }
        }
    }
}
