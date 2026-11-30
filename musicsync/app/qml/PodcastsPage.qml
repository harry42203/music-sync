// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

// A player's podcasts: the shows it gets, and adding more (Apple's podcast
// directory, or a feed address). Kept in the player's profile, on the player.
FormCard.FormCardPage {
    id: page

    property string playerId
    readonly property var player: applicationWindow().playerById(playerId)
    property var subs: backend.podcastSubs(playerId)
    property var results: []
    property bool searching: false
    property string searchError: ""

    objectName: "PodcastsPage"
    title: "Podcasts"
    titleDelegate: Component { ClosableTitle { target: page } }

    function reload() { subs = backend.podcastSubs(playerId) }

    Connections {
        target: backend
        function onPodcastSearchDone(found, error) {
            page.searching = false
            page.results = found
            page.searchError = error
        }
        function onPodcastChanged(pid, ok, text) {
            if (pid !== page.playerId) return
            page.reload()
            result.type = ok ? Kirigami.MessageType.Positive : Kirigami.MessageType.Error
            result.text = text
            result.visible = text !== ""
            if (ok) feedField.text = ""
        }
    }

    Kirigami.InlineMessage {
        id: result
        Layout.fillWidth: true
        Layout.margins: Kirigami.Units.largeSpacing
        visible: false
        showCloseButton: true
    }

    // ---- the shows this player gets
    FormCard.FormHeader { title: "On " + (page.player ? page.player.name : "this player") }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            visible: page.subs.length === 0
            icon.name: "dialog-information"
            text: "No podcasts yet"
            description: "Search for a show below, or paste its feed address. New episodes are downloaded at each sync, after the music. Each leaves once played, or after 30 days if it hasn't been started."
        }
        Repeater {
            model: page.subs
            delegate: FormCard.FormButtonDelegate {
                required property var modelData
                required property int index
                icon.name: "audio-headphones"
                text: modelData.title
                description: modelData.how + " · " + modelData.onPlayer + " on the player"
                onClicked: applicationWindow().openFrom(page, "ShowPage",
                               { playerId: page.playerId, feed: modelData.feed, showTitle: modelData.title,
                                 keep: modelData.keep, latestOnly: modelData.latestOnly })
            }
        }
    }

    // ---- adding a show
    FormCard.FormHeader { title: "Add a show" }
    FormCard.FormCard {
        FormCard.FormTextFieldDelegate {
            id: searchField
            label: "Search"
            placeholderText: "Show name or topic"
            onAccepted: searchButton.clicked()
        }
        FormCard.FormButtonDelegate {
            id: searchButton
            icon.name: "edit-find"
            text: page.searching ? "Searching…" : "Search Apple's podcast directory"
            enabled: !page.searching && searchField.text.trim() !== ""
            onClicked: {
                page.searching = true
                page.searchError = ""
                backend.podcastSearch(searchField.text.trim())
            }
        }
        FormCard.FormTextDelegate {
            visible: page.searchError !== ""
            icon.name: "dialog-error"
            text: page.searchError
        }
        Repeater {
            model: page.results
            delegate: FormCard.FormButtonDelegate {
                required property var modelData
                readonly property bool have: page.subs.some(s => s.feed === modelData.feed)
                icon.name: have ? "checkmark" : "list-add"
                text: modelData.title
                description: modelData.author + (modelData.episodes ? " · " + modelData.episodes + " episodes" : "")
                             + (have ? " · on this player" : "")
                enabled: !have
                onClicked: backend.podcastSubscribe(page.playerId, modelData.feed, modelData.title, modelData.image, 3)
            }
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextFieldDelegate {
            id: feedField
            label: "Or a feed address"
            placeholderText: "https://…/feed.xml"
            onAccepted: addFeed.clicked()
        }
        FormCard.FormButtonDelegate {
            id: addFeed
            icon.name: "list-add"
            text: "Add This Feed"
            enabled: /^https?:\/\/\S+$/.test(feedField.text.trim())
            onClicked: backend.podcastSubscribe(page.playerId, feedField.text.trim(), "", "", 3)
        }
    }
}
