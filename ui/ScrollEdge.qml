import QtQuick
import qs.Commons as C

// Stay on the viewport as the content moves. Leave the scrollbar clear.
Rectangle {
    required property Flickable viewport
    parent: viewport
    anchors { left: parent.left; right: parent.right; bottom: parent.bottom; rightMargin: C.Style.space(8) }
    height: C.Style.space(10)
    z: 1
    visible: enabled && viewport.contentHeight > viewport.height && !viewport.atYEnd
    gradient: Gradient {
        GradientStop { position: 0; color: Qt.alpha(C.Color.menu.background, 0) }
        GradientStop { position: 1; color: C.Color.menu.background }
    }
}
