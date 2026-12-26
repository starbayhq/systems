pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import "Overview.js" as Overview
import "Units.js" as Units

ColumnLayout {
    id: controls
    required property var storage
    required property var device
    required property string title
    required property string status
    readonly property var words: storage.words
    readonly property var choices: device ? storage.choices.filter(c => c.device.name === device.name) : []
    readonly property var selected: device && storage.selection?.device.name === device.name ? storage.selection : null
    readonly property bool detailed: choices.length > 1 || device?.volumes?.length > 1
        || (choices[0]?.action.op === "mount" && !!device?.volumes?.length)
    readonly property bool inlineRow: storage.wide && !selected && (!choices.length || !detailed)
    visible: inlineRow || !!status || choices.length > 0
    Layout.columnSpan: inlineRow ? 1 : storage.wide ? 3 : 2
    Layout.fillWidth: !inlineRow
    Layout.preferredWidth: storage.barWidth
    spacing: C.Style.space(5)

    function target(choice) {
        if (!choice) return ""
        const action = choice.action
        const parts = []
        if (choice.volume) parts.push(Overview.volumeLabel(choice.volume, words))
        parts.push("/dev/" + action.name)
        if (action.fs) parts.push(action.fs)
        if (action.size > 0) parts.push(Units.friendly(action.size, "B"))
        return parts.join(" · ")
    }

    component Caption: Ink {
        Layout.fillWidth: true
        font.pixelSize: C.Style.font.bodySmall
        wrapMode: Text.Wrap
        maximumLineCount: 12
    }

    Caption {
        objectName: "storage-status-" + (controls.device?.name || "other")
        visible: !controls.selected && !controls.choices.length && !!text
        horizontalAlignment: controls.inlineRow ? Text.AlignRight : Text.AlignLeft
        text: controls.status
        Accessible.name: text ? controls.title + " " + text : ""
    }
    Repeater {
        model: controls.choices.length
        RowLayout {
            id: row
            required property int index
            readonly property var choice: controls.choices[index]
            readonly property var action: choice?.action
            visible: !controls.selected && !!action
            Layout.fillWidth: true
            spacing: C.Style.space(6)
            Caption {
                objectName: "storage-status-" + (controls.device?.name || "other")
                text: controls.detailed ? controls.target(row.choice)
                    : row.action?.op === "unmount" ? controls.words.t("storage.mountedState") : controls.status
                horizontalAlignment: controls.inlineRow ? Text.AlignRight : Text.AlignLeft
                Accessible.name: text ? controls.title + " " + text : ""
            }
            Press {
                id: button
                objectName: "storage-" + row.action?.op + "-" + row.action?.name
                readonly property string key: row.choice?.key || ""
                property string heldKey: ""
                enabled: controls.storage.available && !controls.storage.reviewing && !!key
                text: controls.words.t(row.action?.op === "unmount" ? "storage.unmount" : "storage.mount")
                tooltipText: [text, controls.title, controls.target(row.choice)].join(" · ")
                onActiveFocusChanged: if (activeFocus) controls.storage.reveal(button)
                onPressed: heldKey = key
                onCanceled: heldKey = ""
                onClicked: {
                    const sameTarget = !heldKey || key === heldKey
                    heldKey = ""
                    if (visible && enabled && sameTarget) controls.storage.review(row.choice, button)
                }
            }
        }
    }

    ColumnLayout {
        id: prompt
        readonly property bool removing: controls.selected?.action.op === "unmount"
        visible: !!controls.selected
        Layout.fillWidth: true
        spacing: C.Style.space(5)
        onVisibleChanged: if (visible && controls.selected) {
            cancel.forceActiveFocus()
            Qt.callLater(revealPrompt)
        }
        function revealPrompt() {
            if (visible) controls.storage.reveal(prompt)
        }
        Caption {
            id: question
            objectName: "storage-prompt"
            font.bold: true
            font.pixelSize: C.Style.font.body
            text: controls.words.t(prompt.removing ? "storage.askUnmount" : "storage.askMount")
        }
        Caption {
            id: target
            objectName: "storage-target"
            text: controls.target(controls.selected)
        }
        Caption {
            id: warning
            visible: prompt.removing
            text: controls.words.t("storage.closeFiles")
        }
        Flow {
            Layout.fillWidth: true
            spacing: C.Style.space(6)
            Press {
                id: cancel
                objectName: "storage-cancel"
                text: controls.words.t("work.cancel")
                keyText: "Esc"
                Accessible.description: [controls.title, question.text, target.text, warning.visible ? warning.text : "", keyText].join(" ")
                onActiveFocusChanged: if (activeFocus) controls.storage.reveal(cancel)
                onClicked: if (visible) controls.storage.cancel()
            }
            Press {
                id: confirm
                objectName: "storage-confirm"
                text: controls.words.t(prompt.removing ? "storage.unmount" : "storage.mount")
                enabled: !!controls.selected && controls.storage.available
                Accessible.description: controls.title + " " + target.text
                onActiveFocusChanged: if (activeFocus) controls.storage.reveal(confirm)
                onClicked: if (visible && enabled) {
                    if (!inView()) return controls.storage.reveal(confirm)
                    controls.storage.confirm(controls.selected.key)
                }
            }
        }
    }
}
