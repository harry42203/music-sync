// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

// A page's title with a ‹ on its left that closes it (and anything opened from it).
RowLayout {
    property var target: null   // the page this is the title of
    spacing: Kirigami.Units.smallSpacing

    QQC2.ToolButton {
        visible: target !== null && target.Kirigami.ColumnView.index > 0
        icon.name: "go-previous"
        display: QQC2.AbstractButton.IconOnly
        text: "Close"
        onClicked: applicationWindow().closePage(target)
        QQC2.ToolTip.text: "Close " + (target ? target.title : "")
        QQC2.ToolTip.visible: hovered
        QQC2.ToolTip.delay: Kirigami.Units.toolTipDelay
    }
    Kirigami.Heading {
        level: 1
        text: target ? target.title : ""
        elide: Text.ElideRight
        Layout.fillWidth: true
    }
}
