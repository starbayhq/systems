pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C

ColumnLayout {
    id: cell
    required property string caption
    required property string value
    Layout.fillWidth: true
    Layout.alignment: Qt.AlignTop
    spacing: C.Style.space(3)
    Ink {
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        text: cell.caption
        font.pixelSize: C.Style.font.bodySmall
        opacity: .82
        wrapMode: Text.Wrap
        maximumLineCount: 3
    }
    Ink {
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        text: cell.value
        visible: text.length > 0
        font.bold: true
        font.features: ({ "tnum": 1 })
        wrapMode: Text.Wrap
        maximumLineCount: 32
    }
}
