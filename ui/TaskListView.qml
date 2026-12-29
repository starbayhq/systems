pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import qs.Commons as C

ListView {
    id: list
    required property int rowCount
    required property var pastEnd
    property bool detachEmpty: false
    signal manualScroll()

    clip: true
    boundsBehavior: Flickable.StopAtBounds
    activeFocusOnTab: true
    keyNavigationEnabled: false
    currentIndex: -1
    Accessible.role: Accessible.List
    onMovementStarted: manualScroll()

    // Changing a numeric model resets the view. Grow or trim only the tail
    // of this placeholder list. The delegates read the current rows directly.
    model: detachEmpty && !placeholders.size ? null : placeholders
    ListModel {
        id: placeholders
        readonly property int size: list.rowCount
        onSizeChanged: {
            if (!size && list.detachEmpty) return
            if (size < count) {
                // Check before removal. Qt can jump to the beginning if
                // every visible row disappears at once.
                const keepEnd = size > 0 && list.pastEnd(size)
                remove(size, count - size)
                if (keepEnd) list.positionViewAtEnd()
            }
            while (count < size) append({})
        }
    }
    Controls.ScrollBar.vertical: Controls.ScrollBar {
        anchors.right: parent.right
        policy: list.contentHeight > list.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
        width: C.Style.space(4)
        onPressedChanged: if (pressed) list.manualScroll()
        padding: 0
        background: Item {}
        contentItem: Rectangle { color: Qt.alpha(C.Color.menu.text, .38) }
    }
}
