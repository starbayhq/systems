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
    required property color surface
    readonly property string keys: "Ctrl+" + number
    readonly property color fill: Tone.selection(C.Color.menu.text, surface,
        Qt.alpha(C.Color.menu.text, down ? .12 : hovered || current ? .06 : 0))
    readonly property color face: Qt.tint(surface, fill)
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
        surface: link.face
        ink: link.current || link.hovered || link.activeFocus ? C.Color.menu.text
            : Tone.secondary(C.Color.menu.text, link.face)
    }
    background: Rectangle {
        radius: C.Style.cornerRadius
        color: link.fill
        border.width: link.activeFocus ? 1 : 0
        border.color: Tone.accent(C.Color.menu.text, link.face, C.Color.menu.selectedText)
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    Ui.PanelToolTip { text: link.keys; visible: !link.showKeys && link.hovered }
}
