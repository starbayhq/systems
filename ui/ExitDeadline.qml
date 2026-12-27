pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Io

// A workspace change must never restart the four-second deadline. If the
// user returns, allow a shorter grace period for the final write to finish.
Item {
    id: guard
    visible: false
    required property Process target
    required property bool foreground
    property bool active: true
    readonly property bool waiting: active && target.running

    Timer {
        running: guard.waiting
        interval: 4000
        onTriggered: guard.target.running = false
    }
    Timer {
        running: guard.waiting && guard.foreground
        interval: 500
        onTriggered: guard.target.running = false
    }
}
