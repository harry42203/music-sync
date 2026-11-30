// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import org.kde.notification

// Plasma notifications (knotifications). Loaded separately, so the app still
// opens if the module is missing.
Item {
    Component {
        id: one
        Notification {
            componentName: "plasma_workspace"
            eventId: "notification"
            iconName: "com.ballycon.MusicSync"
        }
    }

    function send(title, text) {
        const n = one.createObject(this, { title: title, text: text })
        n.sendEvent()
    }
}
