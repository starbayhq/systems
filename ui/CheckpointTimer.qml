import QtQuick

// Closed panels and paused sessions use the same local calendar boundaries.
Timer {
    id: timer
    property bool enabled: true
    signal due()

    function delay(now) {
        const midnight = new Date(now)
        midnight.setHours(24, 0, 0, 0)
        const remaining = midnight.getTime() - now
        // Aim for one reading just before midnight and another just after it.
        return Math.min(300000, remaining > 2000 ? remaining - 1000 : remaining + 250)
    }
    function plan() {
        if (!enabled) return stop()
        interval = delay(Date.now())
        restart()
    }
    Component.onCompleted: plan()
    onEnabledChanged: plan()
    onTriggered: {
        plan()
        due()
    }
}
