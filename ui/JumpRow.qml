pragma ComponentBehavior: Bound
import QtQuick
import "Tone.js" as Tone
import qs.Commons as C

Rectangle {
    id: row
    required property string target
    required property string description
    property color stripe: "transparent"
    property bool actionable: target !== ""
    readonly property color surface: Qt.tint(C.Color.menu.background, color)
    readonly property color secondary: Tone.secondary(C.Color.menu.text, surface, .82)
    readonly property color highlight: Tone.accent(C.Color.menu.text, surface, C.Color.accent)
    readonly property int inset: C.Style.space(10)
    readonly property int endInset: inset + (actionable ? C.Style.space(20) : 0)
    signal follow(string key)

    activeFocusOnTab: activeFocus || actionable
    color: {
        const fill = actionable && (hit.containsMouse || activeFocus) ? Qt.alpha(C.Color.accent, .1) : stripe
        return fill.a ? Tone.selection(C.Color.menu.text, C.Color.menu.background, fill) : fill
    }
    border.width: actionable && activeFocus ? 1 : 0
    border.color: highlight
    Accessible.role: actionable ? Accessible.Button : Accessible.StaticText
    Accessible.name: description
    Accessible.onPressAction: activate()
    function activate() {
        if (actionable && target) follow(target)
    }
    Keys.onPressed: event => {
        if (actionable && [Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space].includes(event.key)) {
            event.accepted = true
            if (!event.isAutoRepeat) activate()
        }
    }
    Ink {
        visible: row.actionable
        anchors.right: parent.right
        anchors.rightMargin: row.inset
        anchors.verticalCenter: parent.verticalCenter
        color: row.highlight
        text: C.I18n.rightToLeft ? "‹" : "›"
        font.pixelSize: C.Style.font.subtitle
        Accessible.ignored: true
    }
    MouseArea {
        anchors.fill: parent
        id: hit
        enabled: row.actionable
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        // A live refresh may change the warning or the leading process mid-click.
        property string atPress: ""
        onPressed: atPress = row.target
        onClicked: if (atPress === row.target) row.activate()
    }
}
