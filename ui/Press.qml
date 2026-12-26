pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import qs.Ui as Ui
import qs.Commons as C
import "Tone.js" as Tone

Controls.AbstractButton {
    id: control
    property bool chosen: false
    property bool bordered: true
    property bool destructive: false
    property string tooltipText: ""
    property string keyText: ""
    readonly property color ink: C.Color.menu.text
    readonly property color mark: Tone.accent(ink, C.Color.menu.background,
        destructive ? C.Color.urgent : C.Color.menu.selectedText)

    // A clipped control is still "visible" to Qt and can receive Return,
    // Space or an accessibility action. Check geometry at confirmation time,
    // never via enabled, so Tab can still focus and reveal a hidden control.
    function inView() {
        if (!visible || width <= 0 || height <= 0) return false
        for (let clipper = parent; clipper; clipper = clipper.parent) {
            if (!clipper.clip) continue
            const box = mapToItem(clipper, 0, 0, width, height)
            if (box.x < -0.5 || box.y < -0.5 || box.x + box.width > clipper.width + 0.5
                    || box.y + box.height > clipper.height + 0.5) return false
        }
        return true
    }

    hoverEnabled: true
    focusPolicy: Qt.TabFocus
    horizontalPadding: C.Style.space(9)
    verticalPadding: C.Style.space(4)
    implicitWidth: Math.ceil(contentItem.implicitWidth) + 2 * horizontalPadding
    implicitHeight: Math.max(C.Style.space(28), contentItem.implicitHeight + 2 * verticalPadding)
    opacity: enabled ? 1 : .5
    Accessible.name: tooltipText || text
    Accessible.description: keyText
    Keys.onReturnPressed: event => { if (enabled && !event.isAutoRepeat) clicked() }
    Keys.onEnterPressed: event => { if (enabled && !event.isAutoRepeat) clicked() }
    contentItem: Item {
        implicitWidth: hint.implicitWidth
        implicitHeight: hint.implicitHeight
        KeyHint {
            id: hint
            anchors.centerIn: parent
            width: Math.min(parent.width, implicitWidth)
            label: control.text
            keyText: control.keyText
            strong: control.chosen || control.destructive
        }
    }
    background: Rectangle {
        readonly property bool hot: control.hovered || control.activeFocus
        radius: C.Style.cornerRadius
        color: control.destructive
            ? Qt.alpha(C.Color.urgent, control.down ? .32 : hot ? .23 : .14)
            : Qt.alpha(control.ink, control.down ? .18 : control.chosen || control.activeFocus
                ? .13 : control.hovered ? .1 : control.bordered ? .055 : 0)
        border.width: control.activeFocus || control.bordered ? 1 : 0
        border.color: control.activeFocus ? control.mark : control.destructive
            ? Qt.alpha(control.mark, .7) : Qt.alpha(control.ink, hot ? .3 : .14)
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    Ui.PanelToolTip {
        text: control.tooltipText
        visible: control.hovered && !!text
    }
}
