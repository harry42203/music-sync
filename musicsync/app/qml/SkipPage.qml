// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

// The skip list: artists → albums → tracks with tick boxes (ticked = left off
// the player). Select like Dolphin: click, Shift+click for everything in
// between, Ctrl+click to add or remove one; then skip or keep the selection.
Kirigami.Page {
    id: page

    property string playerId
    property bool loading: true
    property var selected: ({})          // row key -> true
    property string anchorKey: ""
    readonly property int selectedCount: Object.keys(selected).length
    readonly property var info: backend.skipInfo

    objectName: "SkipPage"
    title: "Skip List"
    titleDelegate: Component { ClosableTitle { target: page } }
    padding: 0

    Keys.onEscapePressed: applicationWindow().closePage(page)

    Component.onCompleted: backend.openSkipList(playerId)

    Connections {
        target: backend
        function onSkipLoading(busy) { page.loading = busy }
    }

    // ---- selection
    function keysSelected() { return Object.keys(selected) }
    function indexOfKey(key) { return backend.skipKeys().indexOf(key) }
    function selectOnly(key) { let s = {}; s[key] = true; selected = s; anchorKey = key }
    function toggle(key) {
        let s = Object.assign({}, selected)
        if (s[key]) delete s[key]; else s[key] = true
        selected = s
        anchorKey = key
    }
    function selectRange(toIndex, add) {
        const keys = backend.skipKeys()
        let from = keys.indexOf(anchorKey)
        if (from < 0) from = toIndex
        let s = add ? Object.assign({}, selected) : {}
        for (let i = Math.min(from, toIndex); i <= Math.max(from, toIndex); ++i)
            s[keys[i]] = true
        selected = s
    }
    function selectAll() {
        let s = {}
        for (const k of backend.skipKeys()) s[k] = true
        selected = s
    }
    function clicked(index, modifiers) {
        const key = backend.skipRow(index).key
        list.currentIndex = index
        if (modifiers & Qt.ShiftModifier)
            selectRange(index, modifiers & Qt.ControlModifier)
        else if (modifiers & Qt.ControlModifier)
            toggle(key)
        else
            selectOnly(key)
    }

    // ---- changes
    function skip(keys, everywhere) {
        if (keys.length) backend.skip(keys, everywhere)
    }
    function keep(keys) {
        if (!keys.length) return
        if (backend.keepNeedsEverywhere(keys)) {
            keepDialog.keys = keys
            keepDialog.open()
        } else {
            backend.keep(keys, false)
        }
    }
    // A tick box: acts on the whole selection if that row is part of it
    function tickClicked(row) {
        const keys = selected[row.key] && selectedCount > 1 ? keysSelected() : [row.key]
        if (row.skipState === "all") keep(keys); else skip(keys, false)
    }

    actions: [
        Kirigami.Action {
            text: "Skip"
            tooltip: "Leave the selection off this player"
            icon.name: "list-remove"
            enabled: page.selectedCount > 0
            onTriggered: page.skip(page.keysSelected(), false)
        },
        Kirigami.Action {
            text: "Skip on All Players"
            tooltip: "Leave the selection off every player"
            icon.name: "network-workgroup"
            enabled: page.selectedCount > 0
            onTriggered: page.skip(page.keysSelected(), true)
        },
        Kirigami.Action {
            text: "Keep"
            tooltip: "Put the selection back on this player"
            icon.name: "list-add"
            enabled: page.selectedCount > 0
            onTriggered: page.keep(page.keysSelected())
        },
        Kirigami.Action {
            text: "Suggestions"
            tooltip: "Duplicates, live versions, demos, remixes and more, to skip quickly"
            icon.name: "tools-wizard"
            enabled: !page.loading
            onTriggered: applicationWindow().openFrom(page, "SuggestionsPage", { playerId: page.playerId })
        },
        Kirigami.Action {
            text: "Select All"
            icon.name: "edit-select-all"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            onTriggered: page.selectAll()
        },
        Kirigami.Action {
            text: "Clear Selection"
            icon.name: "edit-select-none"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            onTriggered: page.selected = {}
        },
        Kirigami.Action {
            text: "Paste a Skip List…"
            icon.name: "edit-paste"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            onTriggered: pasteDialog.open()
        },
        Kirigami.Action {
            text: "Edit as Text…"
            icon.name: "document-edit"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            onTriggered: { editDialog.everywhere = false; editDialog.load(); editDialog.open() }
        },
        Kirigami.Action {
            text: "Edit All-Players List as Text…"
            icon.name: "document-edit"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            onTriggered: { editDialog.everywhere = true; editDialog.load(); editDialog.open() }
        }
    ]

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        QQC2.ToolBar {
            Layout.fillWidth: true
            position: QQC2.ToolBar.Header
            contentItem: RowLayout {
                Kirigami.SearchField {
                    Layout.fillWidth: true
                    placeholderText: "Find an artist…"
                    onTextChanged: backend.filterSkip(text)
                }
                QQC2.Label {
                    visible: page.info.on !== undefined
                    text: page.info.on !== undefined
                          ? "On the player: " + page.info.on.toLocaleString(Qt.locale(), "f", 0)
                            + (page.info.limit ? " of " + page.info.limit.toLocaleString(Qt.locale(), "f", 0) : "")
                            + " · skipping " + page.info.skipped.toLocaleString(Qt.locale(), "f", 0)
                            + (page.selectedCount ? " · " + page.selectedCount + " selected" : "")
                          : ""
                    color: page.info.limit && page.info.on > page.info.limit ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
                }
            }
        }

        QQC2.ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true

    ListView {
        id: list
        model: backend.skipRows
        currentIndex: -1
        keyNavigationEnabled: true
        focus: true
        reuseItems: true

        Kirigami.LoadingPlaceholder {
            anchors.centerIn: parent
            visible: page.loading
            text: "Reading the library…"
        }

        Keys.onPressed: (event) => {
            if (list.count === 0) return
            let i = Math.max(list.currentIndex, 0)
            const row = backend.skipRow(i)
            if (event.key === Qt.Key_Down || event.key === Qt.Key_Up) {
                i = Math.min(Math.max(i + (event.key === Qt.Key_Down ? 1 : -1), 0), list.count - 1)
                list.currentIndex = i
                if (event.modifiers & Qt.ShiftModifier) page.selectRange(i, false)
                else page.selectOnly(backend.skipRow(i).key)
                event.accepted = true
            } else if (event.key === Qt.Key_Right && row.expandable && !row.expanded) {
                backend.toggleExpanded(row.key); event.accepted = true
            } else if (event.key === Qt.Key_Left && row.expanded) {
                backend.toggleExpanded(row.key); event.accepted = true
            } else if (event.key === Qt.Key_A && (event.modifiers & Qt.ControlModifier)) {
                page.selectAll(); event.accepted = true
            } else if (event.key === Qt.Key_Space) {
                page.tickClicked(row); event.accepted = true
            }
        }

        delegate: Rectangle {
            id: rowItem
            required property int index
            required property string key
            required property int level
            required property string label
            required property string sub
            required property string skipState
            required property string everywhere
            required property bool expandable
            required property bool expanded
            readonly property bool isSelected: page.selected[key] === true

            width: ListView.view.width
            height: rowLayout.implicitHeight + Kirigami.Units.smallSpacing * 2
            color: isSelected ? Kirigami.Theme.highlightColor
                 : hover.hovered ? Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.15) : "transparent"

            HoverHandler { id: hover }

            MouseArea {
                anchors.fill: parent
                acceptedButtons: Qt.LeftButton
                onClicked: (mouse) => { list.forceActiveFocus(); page.clicked(rowItem.index, mouse.modifiers) }
                onDoubleClicked: if (rowItem.expandable) backend.toggleExpanded(rowItem.key)
            }

            RowLayout {
                id: rowLayout
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: Kirigami.Units.smallSpacing + rowItem.level * Kirigami.Units.gridUnit * 1.5
                anchors.rightMargin: Kirigami.Units.largeSpacing
                spacing: Kirigami.Units.smallSpacing

                QQC2.ToolButton {
                    icon.name: rowItem.expanded ? "go-down-symbolic" : "go-next-symbolic"
                    opacity: rowItem.expandable ? 1 : 0
                    enabled: rowItem.expandable
                    onClicked: backend.toggleExpanded(rowItem.key)
                    Layout.preferredWidth: Kirigami.Units.iconSizes.smallMedium + Kirigami.Units.smallSpacing * 2
                }
                QQC2.CheckBox {
                    tristate: true
                    checkState: rowItem.skipState === "all" ? Qt.Checked
                              : rowItem.skipState === "some" ? Qt.PartiallyChecked : Qt.Unchecked
                    nextCheckState: function() { return checkState }   // (the list decides, after the change)
                    onClicked: page.tickClicked({ key: rowItem.key, skipState: rowItem.skipState })
                    QQC2.ToolTip.text: rowItem.skipState === "all" ? "Skipped: click to keep it" : "Click to skip it"
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.delay: Kirigami.Units.toolTipDelay
                }
                QQC2.Label {
                    text: rowItem.label
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                    color: rowItem.isSelected ? Kirigami.Theme.highlightedTextColor : Kirigami.Theme.textColor
                    opacity: rowItem.skipState === "all" ? 0.6 : 1
                    font.strikeout: rowItem.skipState === "all"
                }
                Kirigami.Icon {
                    visible: rowItem.everywhere !== "none"
                    source: "network-workgroup"
                    Layout.preferredWidth: Kirigami.Units.iconSizes.small
                    Layout.preferredHeight: Kirigami.Units.iconSizes.small
                    HoverHandler { id: allHover }
                    QQC2.ToolTip.text: rowItem.everywhere === "all" ? "Skipped on all players" : "Some of it is skipped on all players"
                    QQC2.ToolTip.visible: allHover.hovered
                }
                QQC2.Label {
                    text: rowItem.sub
                    visible: text !== ""
                    font: Kirigami.Theme.smallFont
                    color: rowItem.isSelected ? Kirigami.Theme.highlightedTextColor : Kirigami.Theme.disabledTextColor
                }
            }
        }
    }

        }
    }

    Kirigami.PromptDialog {
        id: keepDialog
        property var keys: []
        title: "Keep on every player?"
        subtitle: "Some of this is skipped on all players. Keeping it takes it off the all-players list, so it comes back on every player at their next sync."
        standardButtons: Kirigami.Dialog.Cancel
        customFooterActions: [
            Kirigami.Action {
                text: "Keep on Every Player"
                icon.name: "list-add"
                onTriggered: { backend.keep(keepDialog.keys, true); keepDialog.close() }
            }
        ]
    }

    Kirigami.Dialog {
        id: pasteDialog
        title: "Paste a Skip List"
        preferredWidth: Kirigami.Units.gridUnit * 34
        padding: Kirigami.Units.largeSpacing
        standardButtons: Kirigami.Dialog.Cancel
        customFooterActions: [
            Kirigami.Action {
                text: replaceBox.checked ? "Replace" : "Add"
                icon.name: "edit-paste"
                enabled: pasteArea.text.trim() !== ""
                onTriggered: {
                    const n = backend.pasteSkip(pasteArea.text, allBox.checked, replaceBox.checked)
                    applicationWindow().showPassiveNotification(n + " new pattern(s) added")
                    pasteArea.text = ""
                    pasteDialog.close()
                }
            }
        ]
        ColumnLayout {
            spacing: Kirigami.Units.largeSpacing
            QQC2.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: "Paste a skip list (one pattern per line, like nano-sync's skip list files). Comment lines starting with # are ignored."
            }
            QQC2.ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: Kirigami.Units.gridUnit * 14
                QQC2.TextArea {
                    id: pasteArea
                    font.family: "monospace"
                    placeholderText: "Artist/Album (2020)/*"
                }
            }
            QQC2.CheckBox { id: allBox; text: "Add to the all-players list (left off every player)" }
            QQC2.CheckBox { id: replaceBox; text: "Replace the list instead of adding to it" }
        }
    }

    Kirigami.Dialog {
        id: editDialog
        property bool everywhere: false
        function load() { editArea.text = backend.skipText(everywhere) }
        title: everywhere ? "All-Players Skip List" : "Skip List as Text"
        preferredWidth: Kirigami.Units.gridUnit * 38
        padding: Kirigami.Units.largeSpacing
        standardButtons: Kirigami.Dialog.Cancel
        customFooterActions: [
            Kirigami.Action {
                text: "Save"
                icon.name: "document-save"
                onTriggered: { backend.setSkipText(editArea.text, editDialog.everywhere); editDialog.close() }
            }
        ]
        QQC2.ScrollView {
            implicitHeight: Kirigami.Units.gridUnit * 20
            QQC2.TextArea {
                id: editArea
                font.family: "monospace"
                wrapMode: TextEdit.NoWrap
            }
        }
    }
}
