// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

// A player's settings (its profile, kept on the player itself).
FormCard.FormCardPage {
    id: page

    property string playerId: ""     // empty when adding a new player
    property string device: ""       // the drive, when adding
    property var prof: ({})
    property var p: ({})
    property bool isIpod: false
    property string scope: "all"
    property bool showAll: playerId === ""   // a new player shows everything

    objectName: "ProfilePage"
    title: playerId ? "Player Settings" : "New Player"
    titleDelegate: Component { ClosableTitle { target: page } }

    Component.onCompleted: {
        p = JSON.parse(JSON.stringify(prof))
        isIpod = !!p.ipod
        scope = p.scope || "all"
    }

    function idx(model, value) {
        for (let i = 0; i < model.length; ++i)
            if (model[i].value === value) return i
        return 0
    }
    function save() {
        p.ipod = isIpod
        const err = playerId ? backend.saveProfile(playerId, p) : backend.createPlayer(device, p)
        if (err) {
            errorMessage.text = err
            errorMessage.visible = true
            return
        }
        applicationWindow().showPassiveNotification(playerId ? "Saved on the player" : "Player added")
        if (playerId) applicationWindow().closePage(page)
        else applicationWindow().closePage(applicationWindow().pageStack.get(1))
    }

    readonly property var nameModes: [
        { text: "With track numbers (07 - Song.mp3)", value: "numbered" },
        { text: "Title only (Song.mp3)", value: "title" }
    ]
    readonly property var qualities: [
        { text: "V0 (best VBR, ~245 kbps)", value: "V0" }, { text: "V2 (~190 kbps)", value: "V2" },
        { text: "V4 (~165 kbps)", value: "V4" }, { text: "320 kbps", value: "320" },
        { text: "256 kbps", value: "256" }, { text: "192 kbps", value: "192" }
    ]
    readonly property var artModes: [
        { text: "None", value: "none" }, { text: "Inside each file", value: "embedded" },
        { text: "cover.jpg in each album folder", value: "cover" }, { text: "Both", value: "both" }
    ]
    readonly property var scopes: [
        { text: "Everything (minus the skip list)", value: "all" },
        { text: "Only Jellyfin playlists and favourites", value: "playlists" }
    ]
    readonly property var fullModes: [
        { text: "Ask me", value: "ask" },
        { text: "Sync what fits", value: "fit" },
        { text: "Don't sync (I'll use the skip list)", value: "stop" }
    ]
    readonly property var plugModes: [
        { text: "Sync it", value: "sync" }, { text: "Ask first", value: "ask" }, { text: "Nothing", value: "nothing" }
    ]
    readonly property var exts: [
        { text: ".m3u8 (UTF-8, most players)", value: ".m3u8" }, { text: ".m3u", value: ".m3u" }
    ]

    actions: [
        Kirigami.Action {
            text: page.playerId ? "Save" : "Add Player"
            icon.name: page.playerId ? "document-save" : "list-add"
            onTriggered: page.save()
        }
    ]

    Kirigami.InlineMessage {
        id: errorMessage
        Layout.fillWidth: true
        Layout.margins: Kirigami.Units.largeSpacing
        type: Kirigami.MessageType.Error
        visible: false
        showCloseButton: true
    }

    // ---- the player
    FormCard.FormHeader { title: "Player" }
    FormCard.FormCard {
        FormCard.FormTextFieldDelegate {
            label: "Name"
            text: page.prof.name || ""
            onTextChanged: page.p.name = text
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSwitchDelegate {
            text: "This is an iPod (Apple's firmware)"
            description: "Music goes in Apple's layout and database, with its artwork, playlists and play counts. Rockbox on the same iPod plays it too."
            checked: page.isIpod
            onToggled: page.isIpod = checked
        }
    }

    // ---- what goes on it
    FormCard.FormHeader { title: "What goes on it" }
    FormCard.FormCard {
        FormCard.FormComboBoxDelegate {
            text: "Music"
            model: page.scopes
            textRole: "text"
            valueRole: "value"
            currentIndex: page.idx(page.scopes, page.prof.scope)
            onActivated: {
                page.p.scope = page.scopes[currentIndex].value
                page.scope = page.p.scope
            }
        }
        FormCard.FormDelegateSeparator { visible: page.scope === "playlists" }
        FormCard.FormSwitchDelegate {
            visible: page.scope === "playlists"
            text: "Whole albums"
            description: "Every album with a track in a playlist or favourites goes on whole: favourite one song of a new album to get all of it."
            checked: !!page.prof.whole_albums
            onToggled: page.p.whole_albums = checked
        }
        FormCard.FormDelegateSeparator { visible: page.scope === "playlists" }
        FormCard.FormSwitchDelegate {
            visible: page.scope === "playlists"
            text: "Keep tracks after they leave the playlists"
            description: "Tracks stay on the player when they're taken out of a playlist or unfavourited. Put one on the skip list to take it off."
            checked: !!page.prof.keep_listed
            onToggled: page.p.keep_listed = checked
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormComboBoxDelegate {
            text: "If it won't all fit"
            description: "Worked out before anything is written, from what each track will take after converting"
            model: page.fullModes
            textRole: "text"
            valueRole: "value"
            currentIndex: page.idx(page.fullModes, page.prof.when_full || "ask")
            onActivated: page.p.when_full = page.fullModes[currentIndex].value
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSpinBoxDelegate {
            label: "Track limit (0 = none)"
            from: 0
            to: 1000000
            stepSize: 100
            value: page.prof.track_limit || 0
            onValueChanged: page.p.track_limit = value
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSpinBoxDelegate {
            label: "Space kept free (MB)"
            from: 0
            to: 1000000
            stepSize: 256
            value: page.prof.reserve_mb || 0
            onValueChanged: page.p.reserve_mb = value
        }
    }

    // ---- format
    FormCard.FormHeader { title: "Format" }
    FormCard.FormCard {
        FormCard.FormSwitchDelegate {
            text: "Allow lossless"
            description: page.isIpod ? "Lossless music is converted to Apple Lossless (ALAC). Off: converted to MP3."
                                     : "FLAC is copied as it is (other lossless formats become FLAC). Off: converted to MP3."
            checked: !!page.prof.allow_lossless
            onToggled: page.p.allow_lossless = checked
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormComboBoxDelegate {
            text: "MP3 quality"
            model: page.qualities
            textRole: "text"
            valueRole: "value"
            currentIndex: page.idx(page.qualities, page.prof.quality)
            onActivated: page.p.quality = page.qualities[currentIndex].value
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSwitchDelegate {
            text: page.isIpod ? "Keep AAC as it is" : "Keep AAC, Ogg and Opus as they are"
            description: page.isIpod ? "Off: converted to MP3. (Ogg and Opus are always converted: Apple's firmware can't play them.)"
                                     : "Off: converted to MP3."
            checked: !!page.prof.keep_lossy
            onToggled: page.p.keep_lossy = checked
        }
    }

    // ---- files and folders (plain folders only)
    FormCard.FormHeader { title: "Files and folders"; visible: !page.isIpod }
    FormCard.FormCard {
        visible: !page.isIpod
        FormCard.FormComboBoxDelegate {
            text: "File names"
            model: page.nameModes
            textRole: "text"
            valueRole: "value"
            currentIndex: page.idx(page.nameModes, page.prof.names)
            onActivated: page.p.names = page.nameModes[currentIndex].value
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSwitchDelegate {
            text: "Write albums whole, in track order"
            description: "For players that list files in the order they were copied"
            checked: !!page.prof.in_order
            onToggled: page.p.in_order = checked
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextFieldDelegate {
            label: "Music folder on the player"
            placeholderText: "(the top of the drive)"
            text: page.prof.music_dir || ""
            onTextChanged: page.p.music_dir = text
        }
    }

    // ---- extras
    FormCard.FormHeader { title: "Album art and lyrics" }
    FormCard.FormCard {
        FormCard.FormComboBoxDelegate {
            visible: !page.isIpod
            text: "Album art"
            model: page.artModes
            textRole: "text"
            valueRole: "value"
            currentIndex: page.idx(page.artModes, page.prof.art)
            onActivated: page.p.art = page.artModes[currentIndex].value
        }
        FormCard.FormTextDelegate {
            visible: page.isIpod
            text: "Album art"
            description: "Inside each file (for Rockbox) and in Apple's artwork database"
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSpinBoxDelegate {
            label: "Art size (pixels, never enlarged)"
            from: 32
            to: 2000
            stepSize: 20
            value: page.prof.art_size || 240
            onValueChanged: page.p.art_size = value
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSwitchDelegate {
            visible: page.isIpod
            text: "Lyrics"
            description: "From the .lrc files next to the tracks in your library, put inside each MP3 for the Now Playing screen. Tracks already on the iPod get them a couple of hundred at a time (favourites and the most played first); the New Lyrics playlist has the latest ones"
            checked: page.prof.ipod_lyrics !== false
            onToggled: page.p.ipod_lyrics = checked
        }
        FormCard.FormDelegateSeparator { visible: page.isIpod }
        FormCard.FormSwitchDelegate {
            text: page.isIpod ? "Lyrics files for Rockbox (.lrc)" : "Copy lyrics (.lrc files)"
            checked: !!page.prof.lyrics
            onToggled: page.p.lyrics = checked
        }
        FormCard.FormDelegateSeparator { visible: page.isIpod }
        FormCard.FormSwitchDelegate {
            visible: page.isIpod
            text: "Sound Check"
            description: "Even out loudness between tracks, from their ReplayGain tags, or from Jellyfin's loudness scan (its Audio Normalization task) for tracks without them"
            checked: page.prof.sound_check !== false
            onToggled: page.p.sound_check = checked
        }
    }

    // ---- playlists, plays and favourites
    FormCard.FormHeader { title: "Playlists, plays and favourites" }
    FormCard.FormCard {
        FormCard.FormSwitchDelegate {
            text: "Copy Jellyfin's playlists"
            checked: page.prof.playlists !== false
            onToggled: page.p.playlists = checked
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSwitchDelegate {
            text: "Favourites playlist"
            checked: page.prof.favourites !== false
            onToggled: page.p.favourites = checked
        }
        FormCard.FormDelegateSeparator { visible: page.isIpod }
        FormCard.FormSwitchDelegate {
            visible: page.isIpod
            text: "Smart playlists"
            description: "Recently Added, Most Played, Recently Played, Never Played and Not Heard in a While, kept up to date by the iPod itself as you listen"
            checked: page.prof.smart_playlists !== false
            onToggled: page.p.smart_playlists = checked
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSwitchDelegate {
            text: "Plays and favourites"
            description: "Where the player records them (Apple's firmware, Rockbox): synced with Jellyfin, or kept on the player if Jellyfin isn't set up"
            checked: page.prof.plays !== false
            onToggled: page.p.plays = checked
        }
        FormCard.FormDelegateSeparator { visible: !page.isIpod }
        FormCard.FormTextFieldDelegate {
            visible: !page.isIpod
            label: "Playlist folder"
            text: page.prof.playlist_dir || "Playlists"
            onTextChanged: page.p.playlist_dir = text
        }
        FormCard.FormDelegateSeparator { visible: !page.isIpod }
        FormCard.FormComboBoxDelegate {
            visible: !page.isIpod
            text: "Playlist format"
            model: page.exts
            textRole: "text"
            valueRole: "value"
            currentIndex: page.idx(page.exts, page.prof.playlist_ext)
            onActivated: page.p.playlist_ext = page.exts[currentIndex].value
        }
    }

    // ---- plugging in
    FormCard.FormHeader { title: "When it's plugged in" }
    FormCard.FormCard {
        FormCard.FormComboBoxDelegate {
            text: "Then"
            model: page.plugModes
            textRole: "text"
            valueRole: "value"
            currentIndex: page.idx(page.plugModes, page.prof.on_plug)
            onActivated: page.p.on_plug = page.plugModes[currentIndex].value
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSwitchDelegate {
            text: "Eject it when the sync finishes"
            checked: page.prof.eject_after !== false
            onToggled: page.p.eject_after = checked
        }
    }

    // ---- advanced
    FormCard.FormHeader { title: "Advanced"; visible: page.isIpod }
    FormCard.FormCard {
        visible: page.isIpod
        FormCard.FormTextFieldDelegate {
            readonly property var hint: backend.ipodModelHint(text)
            label: "iPod model number"
            placeholderText: "e.g. MC297"
            text: page.prof.ipod_model || ""
            statusMessage: hint.text
            status: hint.ok ? Kirigami.MessageType.Information : Kirigami.MessageType.Error
            onTextChanged: page.p.ipod_model = text
        }
    }

    FormCard.FormCard {
        Layout.topMargin: Kirigami.Units.largeSpacing * 2
        FormCard.FormButtonDelegate {
            icon.name: page.playerId ? "document-save" : "list-add"
            text: page.playerId ? "Save on the player" : "Add this player"
            onClicked: page.save()
        }
    }
}
