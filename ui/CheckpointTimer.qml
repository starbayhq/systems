import QtQuick
import QtNetwork

// Closed panels and paused sessions use the same local calendar boundaries.
Timer {
    id: timer
    property bool enabled: true
    property bool locked: false
    property double dueAt: 0
    property double expected: 0
    property double retryAt: 0
    readonly property int clockTolerance: 2000
    readonly property int wakeDelay: 3000
    // Qt exposes link changes without device names, addresses or SSIDs.
    // An unavailable backend leaves the timer and lock fallback intact.
    readonly property int reachability: NetworkInformation.reachability
    readonly property int medium: NetworkInformation.transportMedium
    signal due()

    function wallTime() { return Date.now() }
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
        // Let a nearby calendar reading cover the retry.
        const next = retryAt && retryAt + reconnect.interval < dueAt ? retryAt : dueAt
        interval = Math.max(1, Math.min(locked ? 5000 : 30000, next - now))
        expected = now + interval
        restart()
    }
    function plan(now = wallTime()) {
        reconnect.stop()
        retryAt = 0
        if (!enabled) return stop()
        // Enabling does not itself sample the new day. Keep the pending
        // post-midnight reading even if the date has already rolled over.
        const after = new Date(now).setHours(0, 0, 0, 250)
        dueAt = after >= now ? after : now + delay(now)
        arm(now)
    }
    function save(now = wallTime(), wake = false) {
        if (!enabled) return
        reconnect.stop()
        // Adapters can still be absent at wake. Allow one more reading
        // even without Qt link events, independent of the calendar timer.
        if (wake) retryAt = now + wakeDelay
        else if (now + reconnect.interval >= retryAt || now < retryAt - wakeDelay) retryAt = 0
        dueAt = now + delay(now)
        arm(now)
        due()
    }
    function elapsed(now) {
        if (!enabled) return
        if (Math.abs(now - expected) > clockTolerance) return save(now, now > expected)
        if (now >= dueAt) return save(now)
        if (!retryAt || now < retryAt) return arm(now)
        // The extra reading must not move the five-minute deadline.
        retryAt = 0
        reconnect.stop()
        arm(now)
        due()
    }
    function justWoke(now) {
        const age = now - (retryAt - wakeDelay)
        return age >= 0 && age < reconnect.interval
    }
    // Coalesce a burst of adapter changes and a near-simultaneous unlock.
    // A calendar deadline still takes precedence over this follow-up.
    function linkChanged() {
        if (running && !justWoke(wallTime())) reconnect.restart()
    }
    property Timer reconnect: Timer {
        interval: 250
        onTriggered: {
            const now = timer.wallTime()
            // A link notification queued before sleep can fire first.
            timer.retryAt = 0
            timer.save(now, now > timer.expected + timer.clockTolerance)
        }
    }
    onReachabilityChanged: if (reachability > NetworkInformation.Reachability.Disconnected) linkChanged()
    onMediumChanged: if (medium !== NetworkInformation.TransportMedium.Unknown) linkChanged()
    onLockedChanged: if (running) {
        const now = wallTime()
        if (!locked && justWoke(now)) arm(now)
        else save(now, !locked)
    }
    Component.onCompleted: plan()
    onEnabledChanged: plan()
    onTriggered: elapsed(wallTime())
}
