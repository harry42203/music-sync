// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

// Skip-list suggestions: duplicates, live versions, demos, remixes,
// instrumentals, interviews (ticked), and acoustic or unplugged versions
// (shown, not ticked). Tick what to leave off, then skip it here or on every
// player. "Not a problem" stops one being suggested again.
Kirigami.ScrollablePage {
    id: page

    property string playerId
    property var rows: []
    property var ticks: ({})        // kind + "|" + id -> true / false
    property bool loading: true
    property string note: ""

    objectName: "SuggestionsPage"
    title: "Suggestions"
    titleDelegate: Component { ClosableTitle { target: page } }

    Component.onCompleted: backend.loadSuggestions()

    Connections {
        target: backend
        function onSuggestionsReady(found, note) {
            let t = {}
            for (const r of found)
                if (r.type === "item") {
                    const id = r.kind + "|" + r.id
                    t[id] = page.ticks[id] !== undefined ? page.ticks[id] : r.ticked
                }
            page.ticks = t
            page.rows = found
            page.note = note
            page.loading = false
        }
    }

    function tickedKeys() {
        let keys = []
        for (const r of rows)
            if (r.type === "item" && ticks[r.kind + "|" + r.id]) keys.push(...r.keys)
        return keys
    }
    function setSection(kind, on) {
        let t = Object.assign({}, ticks)
        for (const r of rows)
            if (r.type === "item" && r.kind === kind && !r.keep) t[r.kind + "|" + r.id] = on
        ticks = t
    }
    readonly property int tickedCount: tickedKeys().length

    actions: [
        Kirigami.Action {
            text: "Skip"
            tooltip: "Leave the ticked tracks off this player"
            icon.name: "list-remove"
            enabled: page.tickedCount > 0
            onTriggered: { page.loading = true; backend.skipSuggested(page.tickedKeys(), false) }
        },
        Kirigami.Action {
            text: "Skip on All Players"
            tooltip: "Leave the ticked tracks off every player"
            icon.name: "network-workgroup"
            enabled: page.tickedCount > 0
            onTriggered: { page.loading = true; backend.skipSuggested(page.tickedKeys(), true) }
        }
    ]

    header: Kirigami.InlineMessage {
        visible: page.note !== ""
        type: Kirigami.MessageType.Information
        text: page.note
        position: Kirigami.InlineMessage.Position.Header
    }

    ListView {
        id: list
        model: page.rows
        reuseItems: true

        Kirigami.LoadingPlaceholder {
            anchors.centerIn: parent
            visible: page.loading && page.rows.length === 0
            text: "Looking through the library…"
        }
        Kirigami.PlaceholderMessage {
            anchors.centerIn: parent
            width: parent.width - Kirigami.Units.gridUnit * 4
            visible: !page.loading && page.rows.length === 0
            icon.name: "checkmark"
            text: "Nothing to suggest"
            explanation: "No duplicates, live versions, demos, remixes, instrumentals or interviews that aren't already skipped."
        }

        delegate: Loader {
            id: row
            required property var modelData
            width: ListView.view.width
            sourceComponent: modelData.type === "section" ? sectionRow : itemRow
        }

        Component {
            id: sectionRow
            ColumnLayout {
                id: sec
                readonly property var m: parent ? parent.modelData : ({})
                spacing: 0
                Kirigami.ListSectionHeader {
                    Layout.fillWidth: true
                    text: (sec.m.title || "") + " · " + (sec.m.count || 0)
                    QQC2.ToolButton {
                        text: "Tick All"
                        onClicked: page.setSection(sec.m.kind, true)
                    }
                    QQC2.ToolButton {
                        text: "Untick All"
                        onClicked: page.setSection(sec.m.kind, false)
                    }
                }
                QQC2.Label {
                    Layout.fillWidth: true
                    Layout.leftMargin: Kirigami.Units.largeSpacing
                    Layout.rightMargin: Kirigami.Units.largeSpacing
                    Layout.bottomMargin: Kirigami.Units.smallSpacing
                    wrapMode: Text.Wrap
                    font: Kirigami.Theme.smallFont
                    opacity: 0.7
                    text: sec.m.about || ""
                }
            }
        }

        Component {
            id: itemRow
            QQC2.ItemDelegate {
                id: d
                readonly property var r: parent ? parent.modelData : ({})
                readonly property string tickId: r.kind + "|" + r.id
                topInset: r.newGroup ? Kirigami.Units.smallSpacing : 0
                onClicked: {
                    let t = Object.assign({}, page.ticks)
                    t[tickId] = !t[tickId]
                    page.ticks = t
                }
                contentItem: RowLayout {
                    spacing: Kirigami.Units.largeSpacing
                    QQC2.CheckBox {
                        checked: !!page.ticks[d.tickId]
                        onToggled: {
                            let t = Object.assign({}, page.ticks)
                            t[d.tickId] = checked
                            page.ticks = t
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0
                        QQC2.Label {
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            text: d.r.label || ""
                            font.weight: d.r.keep ? Font.DemiBold : Font.Normal
                        }
                        QQC2.Label {
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            font: Kirigami.Theme.smallFont
                            opacity: 0.7
                            text: d.r.sub || ""
                        }
                    }
                    QQC2.ToolButton {
                        visible: !d.r.keep
                        icon.name: "dialog-cancel"
                        display: QQC2.AbstractButton.IconOnly
                        text: "Not a problem"
                        QQC2.ToolTip.visible: hovered
                        QQC2.ToolTip.text: "Not a problem: don't suggest this again"
                        onClicked: { page.loading = true; backend.dismissSuggestion(d.r.kind, d.r.id) }
                    }
                }
            }
        }
    }
}
