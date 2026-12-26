import QtQuick
import qs.Commons as C

Text {
    font.family: C.Style.font.menuFamily
    font.pixelSize: C.Style.font.body
    color: C.Color.menu.text
    textFormat: Text.PlainText
    elide: Text.ElideRight
    maximumLineCount: 1
    verticalAlignment: Text.AlignVCenter
}
