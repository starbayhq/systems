pragma ComponentBehavior: Bound
import QtQuick
import qs.Commons as C
import qs.Ui as Ui
import "Tone.js" as Tone

// One focus target and one hit area, including the label. The caller owns
// the value, so a failed change never leaves the switch in the wrong state.
Rectangle {
    id: control
    required property string text
    required property bool checked
    property bool busy: false
    property string tooltipText: ""
    signal clicked()
    readonly property int gap: C.Style.space(7)
    implicitWidth: caption.implicitWidth + toggle.implicitWidth + 3 * gap
    implicitHeight: Math.max(C.Style.space(30), caption.implicitHeight + gap)
    activeFocusOnTab: true
    radius: C.Style.cornerRadius
    color: Qt.alpha(C.Color.menu.text, hover.containsMouse || activeFocus ? .08 : 0)
    border.width: activeFocus ? 1 : 0
    border.color: toggle.accent
    opacity: enabled ? 1 : .55
    Accessible.role: Accessible.CheckBox
    Accessible.name: text
    Accessible.description: tooltipText
    Accessible.checkable: true
    Accessible.checked: checked
    Accessible.onPressAction: activate()
    Accessible.onToggleAction: activate()
    function activate() {
        if (enabled && !busy) clicked()
    }
    Keys.onPressed: event => {
        if (![Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space].includes(event.key)) return
        event.accepted = true
        if (!event.isAutoRepeat) activate()
    }
    Ink {
        id: caption
        anchors { left: parent.left; right: toggle.left; margins: control.gap; verticalCenter: parent.verticalCenter }
        text: control.text
        Accessible.ignored: true
    }
    Ui.ToggleSwitch {
        id: toggle
        anchors { right: parent.right; rightMargin: control.gap; verticalCenter: parent.verticalCenter }
        interactive: false
        checked: control.checked
        busy: control.busy
        trackHeight: C.Style.space(16)
        foreground: C.Color.menu.text
        accent: Tone.accent(foreground, C.Color.menu.background, C.Color.accent)
    }
    MouseArea {
        id: hover
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            control.forceActiveFocus()
            control.activate()
        }
    }
    Ui.PanelToolTip {
        text: control.tooltipText
        visible: control.tooltipText !== "" && hover.containsMouse
    }
}
