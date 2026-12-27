import QtQuick
import QtNetwork

// Closed panels and paused sessions use the same local calendar boundaries.
Timer {
    id: timer
    property bool enabled: true
    property bool locked: false
    property double dueAt: 0
    property double expected: 0
    // Qt exposes link changes without device names, addresses or SSIDs.
    // An unavailable backend leaves the timer and lock fallback intact.
    readonly property int reachability: NetworkInformation.reachability
    readonly property int medium: NetworkInformation.transportMedium
    signal due()

    function delay(now) {
        const midnight = new Date(now)
        midnight.setHours(24, 0, 0, 0)
        const remaining = midnight.getTime() - now
        // Aim for one reading just before midnight and another just after it.
        return Math.min(300000, remaining > 2000 ? remaining - 1000 : remaining + 250)
    }
    function arm(now) {
        // A Qt timer stops advancing during Linux sleep. Check the wall
        // clock between saves, more often while Omarchy has the screen
        // locked. These checks do not launch a worker or read any files.
        interval = Math.max(1, Math.min(locked ? 5000 : 30000, dueAt - now))
        expected = now + interval
        restart()
    }
    function plan(now = Date.now()) {
        if (!enabled) {
            reconnect.stop()
            return stop()
        }
        dueAt = now + delay(now)
        arm(now)
    }
    function save(now = Date.now()) {
        if (!enabled) return
        reconnect.stop()
        plan(now)
        due()
    }
    function elapsed(now) {
        if (!enabled) return
        if (now >= dueAt || Math.abs(now - expected) > 2000) save(now)
        else arm(now)
    }
    // Coalesce a burst of adapter changes and a near-simultaneous unlock.
    // A calendar deadline still takes precedence over this follow-up.
    property Timer reconnect: Timer {
        interval: 250
        onTriggered: timer.save()
    }
    onReachabilityChanged: if (running && reachability > NetworkInformation.Reachability.Disconnected)
        reconnect.restart()
    onMediumChanged: if (running && medium !== NetworkInformation.TransportMedium.Unknown)
        reconnect.restart()
    onLockedChanged: if (running) save()
    Component.onCompleted: plan()
    onEnabledChanged: plan()
    onTriggered: elapsed(Date.now())
}
