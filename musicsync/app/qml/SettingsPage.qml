// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtCore
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

// This computer's settings (music-sync.cfg) and the Jellyfin connection.
FormCard.FormCardPage {
    id: page
    objectName: "SettingsPage"
    title: "Settings"
    titleDelegate: Component { ClosableTitle { target: page } }

    readonly property var s: backend.settings
    property string source: s.source || "nas"

    function saveSource() {
        backend.saveSettings({
            source: page.source, local_path: folderField.text,
            nas_host: hostField.text, nas_share: shareField.text,
            nas_user: userField.text, nas_folder: nasFolderField.text
        })
        if (nasPassword.text !== "") {
            backend.setNasPassword(nasPassword.text)
            nasPassword.text = ""
        }
        applicationWindow().showPassiveNotification("Saved")
    }

    Connections {
        target: backend
        function onJellyfinTested(ok, text) {
            jfResult.type = ok ? Kirigami.MessageType.Positive : Kirigami.MessageType.Error
            jfResult.text = text
            jfResult.visible = true
        }
        function onHarmonieTested(ok, text) {
            hmResult.type = ok ? Kirigami.MessageType.Positive : Kirigami.MessageType.Error
            hmResult.text = text
            hmResult.visible = true
        }
        function onNasTested(ok, text) {
            nasResult.type = ok ? Kirigami.MessageType.Positive : Kirigami.MessageType.Error
            nasResult.text = text
            nasResult.visible = true
        }
    }

    // ---- music source
    FormCard.FormHeader { title: "Music source" }
    FormCard.FormCard {
        FormCard.FormRadioDelegate {
            text: "A NAS share"
            description: "Read directly over the network (read only)"
            checked: page.source === "nas"
            onToggled: if (checked) page.source = "nas"
        }
        FormCard.FormRadioDelegate {
            text: "A folder"
            description: "On this computer, or a share your system already connects"
            checked: page.source === "local"
            onToggled: if (checked) page.source = "local"
        }
        FormCard.FormDelegateSeparator {}

        // a folder
        FormCard.FormTextFieldDelegate {
            id: folderField
            visible: page.source === "local"
            label: "Music folder"
            text: page.s.local_path || ""
        }
        FormCard.FormButtonDelegate {
            visible: page.source === "local"
            icon.name: "folder-open"
            text: "Choose Folder…"
            onClicked: folderDialog.open()
        }

        // a NAS share
        FormCard.FormTextFieldDelegate {
            id: hostField
            visible: page.source === "nas"
            label: "NAS address"
            placeholderText: "e.g. 192.168.1.10 or nas.local"
            text: page.s.nas_host || ""
        }
        FormCard.FormTextFieldDelegate {
            id: shareField
            visible: page.source === "nas"
            label: "Share"
            placeholderText: "e.g. Music"
            text: page.s.nas_share || ""
        }
        FormCard.FormTextFieldDelegate {
            id: nasFolderField
            visible: page.source === "nas"
            label: "Folder in the share (optional)"
            placeholderText: "(the whole share)"
            text: page.s.nas_folder || ""
        }
        FormCard.FormTextFieldDelegate {
            id: userField
            visible: page.source === "nas"
            label: "User"
            placeholderText: "(leave empty for guest access)"
            text: page.s.nas_user || ""
        }
        FormCard.FormTextFieldDelegate {
            id: nasPassword
            visible: page.source === "nas"
            label: "Password"
            echoMode: TextInput.Password
            placeholderText: page.s.nas_has_password ? "(saved: leave empty to keep it)" : ""
        }
        FormCard.FormButtonDelegate {
            visible: page.source === "nas"
            icon.name: "network-connect"
            text: "Test"
            enabled: hostField.text !== "" && shareField.text !== ""
            onClicked: {
                nasResult.visible = false
                backend.testNas(hostField.text, shareField.text, nasFolderField.text, userField.text, nasPassword.text)
            }
        }
        Kirigami.InlineMessage {
            id: nasResult
            Layout.fillWidth: true
            visible: false
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            icon.name: "document-save"
            text: "Save Music Source"
            onClicked: page.saveSource()
        }
    }

    // ---- Jellyfin
    FormCard.FormHeader { title: "Jellyfin (optional)" }
    FormCard.FormCard {
        FormCard.FormTextFieldDelegate {
            id: jfLocal
            label: "Local address (on your home network)"
            placeholderText: "http://192.168.1.10:8096"
            text: page.s.jf_local || ""
        }
        FormCard.FormTextFieldDelegate {
            id: jfRemote
            label: "Remote address (from anywhere)"
            placeholderText: "https://jellyfin.example.com"
            text: page.s.jf_remote || ""
        }
        FormCard.FormTextDelegate {
            text: "Addresses"
            description: "Either one is enough. With both, each sync uses whichever answers, local first."
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextFieldDelegate {
            id: jfUser
            label: "User"
            text: page.s.jf_user || ""
        }
        FormCard.FormTextFieldDelegate {
            id: jfKey
            label: "API key"
            echoMode: TextInput.Password
            placeholderText: page.s.jf_has_key ? "(saved: leave empty to keep it)" : "Jellyfin: Dashboard → API Keys"
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            icon.name: "network-connect"
            text: "Test"
            enabled: (jfLocal.text !== "" || jfRemote.text !== "") && jfUser.text !== ""
            onClicked: { jfResult.visible = false; backend.testJellyfin(jfLocal.text, jfRemote.text, jfUser.text, jfKey.text) }
        }
        FormCard.FormButtonDelegate {
            icon.name: "document-save"
            text: "Save Jellyfin"
            enabled: (jfLocal.text !== "" || jfRemote.text !== "") && jfUser.text !== "" && (jfKey.text !== "" || page.s.jf_has_key)
            onClicked: {
                backend.saveJellyfin(jfLocal.text, jfRemote.text, jfUser.text, jfKey.text)
                jfKey.text = ""
                applicationWindow().showPassiveNotification("Jellyfin saved")
            }
        }
        FormCard.FormButtonDelegate {
            visible: page.s.jf_has_key
            icon.name: "edit-delete-remove"
            text: "Forget Jellyfin"
            onClicked: backend.forgetJellyfin()
        }
        Kirigami.InlineMessage {
            id: jfResult
            Layout.fillWidth: true
            visible: false
        }
    }

    // ---- harmonie
    FormCard.FormHeader { title: "harmonie (optional)" }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            text: "Instant Mix and the mixes"
            description: "harmonie analyses how your music sounds. With it, each sync to an iPod running RockWheel writes Instant Mix, and asks harmonie to analyse music added since."
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextFieldDelegate {
            id: hmLocal
            label: "Local address (on your home network)"
            placeholderText: "http://192.168.1.10:30020"
            text: page.s.hm_local || ""
        }
        FormCard.FormTextFieldDelegate {
            id: hmRemote
            label: "Remote address (from anywhere)"
            placeholderText: "https://harmonie.example.com"
            text: page.s.hm_remote || ""
        }
        FormCard.FormTextFieldDelegate {
            id: hmKey
            label: "API key, if harmonie has one"
            echoMode: TextInput.Password
            placeholderText: page.s.hm_has_key ? "(saved: leave empty to keep it)" : "harmonie's HARMONIE_API_KEY"
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            icon.name: "network-connect"
            text: "Test"
            enabled: hmLocal.text !== "" || hmRemote.text !== ""
            onClicked: { hmResult.visible = false; backend.testHarmonie(hmLocal.text, hmRemote.text, hmKey.text) }
        }
        FormCard.FormButtonDelegate {
            icon.name: "document-save"
            text: "Save harmonie"
            enabled: hmLocal.text !== "" || hmRemote.text !== ""
            onClicked: {
                backend.saveHarmonie(hmLocal.text, hmRemote.text, hmKey.text)
                hmKey.text = ""
                applicationWindow().showPassiveNotification("harmonie saved")
            }
        }
        FormCard.FormButtonDelegate {
            visible: page.s.hm_local !== "" || page.s.hm_remote !== ""
            icon.name: "edit-delete-remove"
            text: "Forget harmonie"
            onClicked: backend.forgetHarmonie()
        }
        Kirigami.InlineMessage {
            id: hmResult
            Layout.fillWidth: true
            visible: false
        }
    }

    // ---- syncing
    FormCard.FormHeader { title: "Syncing" }
    FormCard.FormCard {
        FormCard.FormSwitchDelegate {
            text: "Start Music Sync when I log in"
            description: "It starts in the tray, ready to sync players as they're plugged in"
            checked: !!page.s.start_at_login
            onToggled: backend.setStartAtLogin(checked)
        }
        FormCard.FormDelegateSeparator { visible: !page.s.start_at_login }
        FormCard.FormSwitchDelegate {
            // (only without start at login; turning start at login on turns this back on)
            visible: !page.s.start_at_login
            text: "Close to tray"
            description: checked ? "Closing the window keeps Music Sync running in the tray"
                                 : "Closing the window quits Music Sync (running syncs are stopped safely first)"
            checked: page.s.close_to_tray !== false
            onToggled: backend.saveSettings({ close_to_tray: checked })
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSwitchDelegate {
            text: "Sync players when they're plugged in"
            description: "Each player's own setting says whether to sync, ask or do nothing. Music Sync keeps running in the tray for this."
            checked: !!page.s.auto_sync
            onToggled: backend.saveSettings({ auto_sync: checked })
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormComboBoxDelegate {
            readonly property var choices: [
                { text: "Never", value: 0 }, { text: "Every hour", value: 1 },
                { text: "Every day", value: 24 }, { text: "Every week", value: 168 }
            ]
            text: "Check for new music"
            model: choices
            textRole: "text"
            valueRole: "value"
            currentIndex: {
                const v = page.s.new_music_hours === undefined ? 24 : page.s.new_music_hours
                for (let i = 0; i < choices.length; ++i)
                    if (choices[i].value === v) return i
                return 2
            }
            onActivated: backend.saveSettings({ new_music_hours: choices[currentIndex].value })
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSpinBoxDelegate {
            label: "Conversions at once (0 = one per CPU thread, " + page.s.cpus + " here)"
            from: 0
            to: 64
            value: page.s.jobs || 0
            onValueChanged: if (value !== (page.s.jobs || 0)) backend.saveSettings({ jobs: value })
        }
    }

    // ---- moving settings to another install (another computer, or the Flatpak)
    FormCard.FormHeader { title: "Move settings" }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            text: "Settings file"
            description: "The music source, Jellyfin, the NAS password, the skip list for all players and each player's last sync, in one file to import into Music Sync elsewhere. Players keep their own profiles and skip lists on the player."
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            icon.name: "document-export"
            text: "Export Settings…"
            onClicked: { moveResult.visible = false; exportDialog.open() }
        }
        FormCard.FormButtonDelegate {
            icon.name: "document-import"
            text: "Import Settings…"
            onClicked: { moveResult.visible = false; importDialog.open() }
        }
        Kirigami.InlineMessage {
            id: moveResult
            Layout.fillWidth: true
            visible: false
        }
    }

    Connections {
        target: backend
        function onSettingsMoved(ok, text) {
            moveResult.type = ok ? Kirigami.MessageType.Positive : Kirigami.MessageType.Error
            moveResult.text = ok && text.startsWith("Saved")
                ? text + ". It holds your Jellyfin API key and NAS password: keep it private."
                : text
            moveResult.visible = true
        }
    }

    FileDialog {
        id: exportDialog
        title: "Export Music Sync Settings"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "musicsync-settings"
        nameFilters: ["Music Sync settings (*.musicsync-settings)"]
        currentFolder: StandardPaths.writableLocation(StandardPaths.HomeLocation)
        selectedFile: StandardPaths.writableLocation(StandardPaths.HomeLocation) + "/music-sync.musicsync-settings"
        onAccepted: backend.exportSettings(selectedFile.toString())
    }

    FileDialog {
        id: importDialog
        title: "Import Music Sync Settings"
        fileMode: FileDialog.OpenFile
        nameFilters: ["Music Sync settings (*.musicsync-settings)", "All files (*)"]
        onAccepted: {
            const what = backend.inspectSettings(selectedFile.toString())
            if (what !== "") {
                confirmImport.file = selectedFile.toString()
                confirmImport.subtitle = "This replaces this computer's Music Sync settings with: " + what + "."
                confirmImport.open()
            }
        }
    }

    Kirigami.PromptDialog {
        id: confirmImport
        property string file: ""
        title: "Import Settings?"
        standardButtons: Kirigami.Dialog.Cancel
        customFooterActions: [
            Kirigami.Action {
                text: "Import"
                icon.name: "document-import"
                onTriggered: { backend.importSettings(confirmImport.file); confirmImport.close() }
            }
        ]
    }

    // ---- which version this is
    QQC2.Label {
        Layout.alignment: Qt.AlignHCenter
        Layout.topMargin: Kirigami.Units.largeSpacing * 2
        Layout.bottomMargin: Kirigami.Units.largeSpacing
        text: "Music Sync " + backend.appVersion
        font: Kirigami.Theme.smallFont
        opacity: 0.7
    }

    FolderDialog {
        id: folderDialog
        title: "Choose the Music Folder"
        onAccepted: folderField.text = decodeURIComponent(selectedFolder.toString().replace(/^file:\/\//, ""))
    }
}
