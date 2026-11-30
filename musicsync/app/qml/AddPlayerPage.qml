// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page
    objectName: "AddPlayerPage"
    title: "Add a Player"
    titleDelegate: Component { ClosableTitle { target: page } }

    property var drives: backend.freeDrives()
    property string device: ""
    property string preset: "custom"
    readonly property var presets: backend.presets()

    Connections {
        target: backend
        function onDrivesChanged() { page.drives = backend.freeDrives() }
    }

    FormCard.FormHeader { title: "1. Choose the drive" }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            visible: page.drives.length === 0
            icon.name: "drive-removable-media"
            text: "No new drives plugged in"
            description: "Plug in the player (or its SD card) and it appears here."
        }
        Repeater {
            model: page.drives
            delegate: FormCard.FormRadioDelegate {
                required property var modelData
                text: modelData.title + "  ·  " + modelData.size
                description: modelData.device + " · " + modelData.fstype + (modelData.mounted ? "" : " · not mounted yet")
                             + (modelData.ipodHint ? " · looks like an iPod" : "")
                checked: page.device === modelData.device
                onToggled: if (checked) {
                    page.device = modelData.device
                    if (modelData.ipodHint && page.preset === "custom") page.preset = "ipod"
                    if (nameField.text === "") nameField.text = modelData.label
                }
            }
        }
    }

    FormCard.FormHeader { title: "2. Start from" }
    FormCard.FormCard {
        Repeater {
            model: page.presets
            delegate: FormCard.FormRadioDelegate {
                required property var modelData
                text: modelData.name
                checked: page.preset === modelData.key
                onToggled: if (checked) page.preset = modelData.key
            }
        }
    }

    FormCard.FormHeader { title: "3. Name it" }
    FormCard.FormCard {
        FormCard.FormTextFieldDelegate {
            id: nameField
            label: "Name"
            placeholderText: "e.g. Echo Nano"
        }
    }

    FormCard.FormCard {
        Layout.topMargin: Kirigami.Units.largeSpacing * 2
        FormCard.FormButtonDelegate {
            icon.name: "go-next"
            text: "Next: check its settings"
            enabled: page.device !== "" && nameField.text.trim() !== ""
            onClicked: applicationWindow().openFrom(page, "ProfilePage", {
                device: page.device,
                prof: backend.newProfile(page.device, page.preset, nameField.text.trim())
            }, false)
        }
    }
}
