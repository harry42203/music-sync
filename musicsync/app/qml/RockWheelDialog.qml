// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
// Installing, updating, finishing or uninstalling RockWheel on an iPod Video:
// what it will do, then the steps as they go, then how it went.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Dialog {
    id: dialog

    property string playerId
    property string action: "install"     // "install" or "uninstall"
    property string url: ""                // one's own build (a rockbox.zip), or ""
    property string tag: ""                // a release's tag, or "" for the latest
    property string heading: ""            // "Update to RockWheel 2.2.1", say
    property string intro: ""              // what it will do
    property bool needsPassword: false     // a first install or an uninstall opens the disk
    property bool canStop: false

    // "confirm", "running", "done"
    property string stage: "confirm"
    property bool ok: false
    property string outcome: ""
    property string step: ""
    property bool asked: false             // the system's password dialog is up (or was)
    property real stepDone: 0
    property real stepTotal: 0

    function begin(props) {
        for (const k in props) dialog[k] = props[k]
        stage = "confirm"; ok = false; outcome = ""; step = ""; asked = false; stepDone = 0; stepTotal = 0
        games.currentIndex = 0
        deleteFiles.checked = false
        open()
    }

    title: heading
    preferredWidth: Kirigami.Units.gridUnit * 30
    padding: Kirigami.Units.largeSpacing
    closePolicy: stage === "running" ? QQC2.Popup.NoAutoClose : QQC2.Popup.CloseOnEscape
    showCloseButton: stage !== "running"
    standardButtons: Kirigami.Dialog.NoButton

    customFooterActions: [
        Kirigami.Action {
            visible: dialog.stage === "confirm"
            text: dialog.action === "uninstall" ? "Uninstall" : "Start"
            icon.name: dialog.action === "uninstall" ? "edit-delete-remove" : "run-install"
            onTriggered: {
                dialog.stage = "running"
                dialog.step = "Starting…"
                backend.rockwheelRun(dialog.playerId, dialog.action, dialog.url, dialog.tag,
                                     ["keep", "add", "remove"][games.currentIndex], deleteFiles.checked)
            }
        },
        Kirigami.Action {
            visible: dialog.stage === "running" && dialog.canStop
            text: "Stop"
            icon.name: "process-stop"
            onTriggered: backend.rockwheelStop(dialog.playerId)
        },
        Kirigami.Action {
            visible: dialog.stage !== "running"
            text: dialog.stage === "done" ? "Close" : "Cancel"
            icon.name: "dialog-close"
            onTriggered: dialog.close()
        }
    ]

    Connections {
        target: backend
        function onRockwheelProgress(pid, ev) {
            if (pid !== dialog.playerId) return
            if (ev.event === "password") {
                dialog.asked = true
            } else if (ev.event === "phase") {
                dialog.step = ev.text + "…"
                dialog.stepDone = 0
                dialog.stepTotal = 0
            } else if (ev.event === "progress") {
                dialog.step = ev.phase === "check" ? "Checking the copy…"
                            : ev.phase === "download" ? "Downloading " + ev.file + "…" : "Copying RockWheel…"
                dialog.stepDone = ev.done
                dialog.stepTotal = ev.total
            }
        }
        function onRockwheelDone(pid, ok, message) {
            if (pid !== dialog.playerId) return
            dialog.ok = ok
            dialog.outcome = message
            dialog.stage = "done"
        }
    }

    ColumnLayout {
        spacing: Kirigami.Units.largeSpacing

        // ---- before it starts
        QQC2.Label {
            visible: dialog.stage === "confirm"
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: dialog.intro
        }
        RowLayout {
            visible: dialog.stage === "confirm" && dialog.action === "install"
            spacing: Kirigami.Units.largeSpacing
            QQC2.Label { text: "Extra games:" }
            QQC2.ComboBox {
                id: games
                model: ["Keep as they are", "Put them on", "Take them off"]
                Accessible.name: "Extra games"
            }
        }
        QQC2.CheckBox {
            id: deleteFiles
            visible: dialog.stage === "confirm" && dialog.action === "uninstall"
            text: "Also delete the .rockbox folder (its settings, themes and library files)"
        }
        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: dialog.needsPassword && (dialog.stage === "confirm" || dialog.asked) && dialog.stage !== "done"
            type: Kirigami.MessageType.Information
            text: "Your system will ask for your password, to let Music Sync open the iPod's disk. A copy of the "
                  + "iPod's firmware area is kept on this computer first."
        }

        // ---- while it runs
        QQC2.Label {
            visible: dialog.stage === "running"
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: dialog.step
        }
        QQC2.ProgressBar {
            visible: dialog.stage === "running"
            Layout.fillWidth: true
            indeterminate: dialog.stepTotal <= 0
            from: 0
            to: Math.max(dialog.stepTotal, 1)
            value: dialog.stepDone
        }
        QQC2.Label {
            visible: dialog.stage === "running"
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            font: Kirigami.Theme.smallFont
            opacity: 0.8
            text: "Leave the iPod plugged in until this finishes. If it's cut off, Music Sync offers to finish it "
                  + "the next time the iPod is plugged in."
        }

        // ---- how it went
        Kirigami.InlineMessage {
            visible: dialog.stage === "done"
            Layout.fillWidth: true
            type: dialog.ok ? Kirigami.MessageType.Positive : Kirigami.MessageType.Error
            text: dialog.outcome
        }
    }
}
