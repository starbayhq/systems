pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import qs.Commons as C
import qs.Ui as Ui
import "Tone.js" as Tone

Controls.AbstractButton {
    id: link
    required property bool current
    required property int number
    required property bool showKeys
    readonly property string keys: "Ctrl+" + number
    readonly property color activeInk: Tone.accent(C.Color.menu.text,
        Qt.tint(C.Color.menu.background, Qt.alpha(C.Color.menu.text, .1)), C.Color.menu.selectedText)
    hoverEnabled: true
    horizontalPadding: C.Style.space(8)
    verticalPadding: C.Style.space(6)
    implicitWidth: Math.ceil(contentItem.implicitWidth) + 2 * horizontalPadding
    implicitHeight: C.Style.space(32)
    Accessible.role: Accessible.PageTab
    Accessible.name: text
    Accessible.selected: current
    Accessible.description: keys
    Keys.onReturnPressed: event => { if (!event.isAutoRepeat) clicked() }
    Keys.onEnterPressed: event => { if (!event.isAutoRepeat) clicked() }
    contentItem: KeyHint {
        label: link.text
        keyText: link.showKeys ? link.keys : ""
        strong: link.current
        opacity: link.current || link.hovered || link.activeFocus ? 1 : .8
    }
    background: Rectangle {
        radius: C.Style.cornerRadius
        color: Qt.alpha(C.Color.menu.text, link.down ? .12 : link.hovered || link.current ? .06 : 0)
        border.width: link.activeFocus ? 1 : 0
        border.color: link.activeInk
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    Ui.PanelToolTip { text: link.keys; visible: !link.showKeys && link.hovered }
}
