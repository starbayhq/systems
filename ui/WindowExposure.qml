pragma ComponentBehavior: Bound
import QtQuick

// Wayland can suspend a surface while Window.visible remains true. Ask Qt
// for one frame and wait for the render loop to resume, even on an unfocused
// monitor. The bar owns its own lifetime and never creates this observer.
Item {
    id: observer
    required property Session session
    readonly property var surface: Window.window

    function probe() {
        if (!surface) return
        grace.restart()
        surface.update()
    }

    Connections {
        target: observer.surface
        // Some Quickshell versions also signal exposure changes. Allow the
        // compositor's last frame during a workspace switch to drain first.
        ignoreUnknownSignals: true
        function onExposed() { settle.restart() }
        function onAfterAnimating() {
            paint.stop()
            grace.stop()
            if (observer.session.background) observer.session.background = false
        }
    }
    Connections {
        target: observer.session
        // A live reply normally paints on its own. If that frame never
        // comes, verify exposure even without a compositor notification.
        function onReplyProcessed() {
            if (!observer.session.paused && !observer.session.background) paint.restart()
        }
    }
    Timer { id: settle; interval: 150; onTriggered: observer.probe() }
    Timer { id: paint; interval: 150; onTriggered: observer.probe() }
    Timer { id: grace; interval: 250; onTriggered: observer.session.background = true }
}
