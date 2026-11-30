// SPDX-FileCopyrightText: 2026 Ballycon
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

// One show on a player: which episodes it keeps, its episodes (ticking
// one played takes it off every player at their next sync), and removing it.
// Normally every new episode goes on and leaves once played, or after 30 days
// if it was never started; "Only keep the latest" keeps just the newest few.
FormCard.FormCardPage {
    id: page

    property string playerId
    property string feed
    property string showTitle
    property int keep: 3
    property bool latestOnly: false
    property var episodes: []
    property bool loading: true
    property string error: ""
    property bool removing: false

    objectName: "ShowPage"
    title: showTitle
    titleDelegate: Component { ClosableTitle { target: page } }

    Component.onCompleted: backend.podcastEpisodes(playerId, feed)

    Connections {
        target: backend
        function onPodcastEpisodesDone(feed, found, error) {
            if (feed !== page.feed) return
            page.loading = false
            page.episodes = found
            page.error = error
        }
        function onPodcastChanged(pid, ok, text) {
            if (pid === page.playerId && page.removing) {
                page.removing = false
                if (ok) applicationWindow().closePage(page)
            }
        }
    }

    FormCard.FormHeader { title: "On this player" }
    FormCard.FormCard {
        FormCard.FormSwitchDelegate {
            text: "Only keep the latest episodes"
            description: page.latestOnly
                         ? "The newest unplayed episodes stay; older ones leave as new ones come out, and played ones leave too."
                         : "Off: every new episode goes on. Each leaves once played, or after 30 days if it hasn't been started."
            checked: page.latestOnly
            onToggled: { page.latestOnly = checked; backend.podcastSetLatestOnly(page.playerId, page.feed, checked) }
        }
        FormCard.FormDelegateSeparator { visible: page.latestOnly }
        FormCard.FormSpinBoxDelegate {
            visible: page.latestOnly
            label: "How many to keep"
            from: 1
            to: 50
            value: page.keep
            onValueChanged: if (value !== page.keep) { page.keep = value; backend.podcastSetKeep(page.playerId, page.feed, value) }
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            icon.name: "list-remove"
            text: "Remove From This Player"
            description: "Its episodes are taken off at the next sync"
            onClicked: { page.removing = true; backend.podcastUnsubscribe(page.playerId, page.feed) }
        }
    }

    FormCard.FormHeader { title: "Episodes" }
    FormCard.FormCard {
        FormCard.AbstractFormDelegate {
            visible: page.loading
            background: null
            contentItem: Kirigami.LoadingPlaceholder { text: "Checking the feed…" }
        }
        FormCard.FormTextDelegate {
            visible: page.error !== ""
            icon.name: "dialog-error"
            text: page.error
        }
        FormCard.FormTextDelegate {
            visible: !page.loading && page.error === ""
            icon.name: "dialog-information"
            text: "Ticked episodes count as played"
            description: "A played episode leaves every player at its next sync and isn't downloaded again. Plays on an iPod or in Rockbox are counted too."
        }
        Repeater {
            model: page.episodes
            delegate: FormCard.FormCheckDelegate {
                required property var modelData
                text: modelData.title
                description: modelData.info
                checked: modelData.played
                onToggled: backend.podcastMarkPlayed([modelData.key], checked)
            }
        }
    }
}
