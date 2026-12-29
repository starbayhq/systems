pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import "Tone.js" as Tone

RowLayout {
    id: hint
    required property string label
    required property string keyText
    property color ink: C.Color.menu.text
    property color surface: C.Color.menu.background
    property bool strong: false
    spacing: C.Style.space(3)
    Ink {
        text: hint.label
        Layout.fillWidth: true
        Layout.rightMargin: hint.keyText ? C.Style.space(4) : 0
        color: hint.ink
        font.bold: hint.strong
        Layout.preferredWidth: Math.ceil(implicitWidth) + 1
        Layout.maximumWidth: Layout.preferredWidth
        font.pixelSize: C.Style.font.bodySmall
    }
    Repeater {
        model: hint.keyText ? hint.keyText.split(/[+ ]/) : []
        Rectangle {
            id: cap
            required property string modelData
            implicitWidth: Math.max(implicitHeight, Math.ceil(key.implicitWidth) + C.Style.space(9))
            implicitHeight: key.implicitHeight + C.Style.space(4)
            color: Tone.selection(C.Color.menu.text, hint.surface, Qt.alpha(C.Color.menu.text, .1))
            radius: C.Style.space(4)
            Ink {
                id: key
                anchors.centerIn: parent
                color: C.Color.menu.text
                text: cap.modelData
                font.pixelSize: C.Style.font.caption
            }
        }
    }
}
