pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import "Tone.js" as Tone

Rectangle {
    id: heading
    required property var strings
    required property string field
    required property string label
    required property bool current
    required property bool ascending
    required property color surface
    readonly property color accent: Tone.accent(C.Color.menu.text, Qt.tint(surface, color), C.Color.accent)
    readonly property bool alphabetical: field === "name" || field === "user"
    property int leftInset: 0
    property int rightInset: 0
    signal ordered(bool asc)

    function sort() {
        if (visible && enabled)
            ordered(current ? !ascending : alphabetical || field === "pid")
    }

    implicitHeight: Math.max(C.Style.space(28), content.implicitHeight + 2 * content.spacing)
    activeFocusOnTab: true
    color: mouse.containsMouse || activeFocus
        ? Tone.selection(C.Color.menu.text, surface, Qt.alpha(C.Color.menu.text, .08)) : "transparent"
    border.color: activeFocus ? accent : "transparent"
    Accessible.role: Accessible.Button
    Accessible.name: {
        if (!current) return label
        const direction = alphabetical ? (ascending ? "work.az" : "work.za")
            : (ascending ? "work.ascending" : "work.descending")
        return label + ", " + strings.t(direction)
    }
    Accessible.onPressAction: sort()
    Keys.onPressed: event => {
        if (event.modifiers & ~Qt.KeypadModifier) return
        if (![Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space].includes(event.key)) return
        if (!event.isAutoRepeat) sort()
        event.accepted = true
    }
    RowLayout {
        id: content
        anchors { fill: parent; leftMargin: heading.leftInset; rightMargin: heading.rightInset }
        spacing: C.Style.space(4)
        // Keep the label on the same edge as its values when sorting.
        layoutDirection: heading.field === "name" ? Qt.LeftToRight : Qt.RightToLeft
        Ink {
            text: heading.label
            font.bold: heading.current
            font.pixelSize: C.Style.font.bodySmall
            Accessible.ignored: true
        }
        Ink {
            visible: heading.current
            Layout.minimumWidth: implicitWidth
            text: heading.ascending ? "↑" : "↓"
            color: heading.accent
            font.bold: true
            font.pixelSize: C.Style.font.bodySmall
            Accessible.ignored: true
        }
        Item { Layout.fillWidth: true }
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: heading.sort()
    }
}
