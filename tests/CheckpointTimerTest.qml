import QtQml
import QtNetwork
import "../ui" as Local

// Run through test_checkpoint_timer.py with a private QtNetwork singleton.
// Advance the timer's wall clock without sleeping or changing the host clock.
Local.CheckpointTimer {
    enabled: false
    readonly property double midnight: new Date(2027, 0, 1).getTime()
    readonly property double noon: midnight + 12 * 3600000
    readonly property var backend: NetworkInformation
    property double now: noon
    property int saves: 0
    property bool failed: false
    function wallTime() { return now }
    onDue: ++saves

    function check(ok, message) {
        if (ok) return
        console.error(message, "saves", saves, "time", now, "next", expected)
        failed = true
    }
    function start(at, lock = false) {
        enabled = false
        locked = lock
        backend.reachability = NetworkInformation.Reachability.Unknown
        backend.transportMedium = NetworkInformation.TransportMedium.Unknown
        saves = 0
        now = at
        enabled = true
    }
    function step(at) {
        now = at
        triggered()
    }
    function idle() {
        start(noon)
        for (let i = 1; i <= 10; ++i) {
            check(interval === 30000, "idle clock check")
            step(expected)
            check(saves === (i === 10 ? 1 : 0), "five-minute cadence")
        }
        locked = true
        for (let i = 0; i < 6; ++i) {
            check(interval === 5000, "locked clock check")
            step(expected)
        }
        check(saves === 2, "locking must not start retries")
        step(noon)
        check(saves === 3 && interval === 5000, "backward correction must not start retries")
    }
    function noBackend(unlock) {
        start(noon, unlock)
        const wake = noon + 3600000
        now = wake
        if (unlock) locked = false
        else triggered()
        // The immediate read sees no adapter. A new adapter appears two
        // seconds later with no reachability or medium notification.
        check(saves === 1 && expected > wake + 2000 && expected <= wake + 5000, "missing follow-up")
        step(expected)
        check(saves === 2 && interval === 30000 && dueAt === wake + 300000, "one follow-up")
        for (let i = 0; i < 9; ++i) step(expected)
        check(saves === 2 && expected === wake + 300000, "no repeated retries")
        step(expected)
        check(saves === 3, "preserve original deadline")
    }
    function calendar() {
        start(midnight - 10000)
        step(expected)
        check(saves === 1 && now === midnight - 1000 && dueAt === midnight + 250, "pre-midnight")
        enabled = false
        now = midnight + 100
        enabled = true
        check(expected === midnight + 250 && interval === 150, "re-enable across midnight")
        step(expected)
        check(saves === 2 && interval === 30000 && dueAt === midnight + 300250, "post-midnight")

        start(midnight - 3600000)
        step(midnight - 500)
        check(saves === 1 && expected === midnight + 250, "midnight outranks wake retry")
        step(expected)
        check(saves === 2 && expected > midnight + 1500 && expected < midnight + 5000, "keep late reconnect")
        step(expected)
        check(saves === 3 && dueAt === midnight + 300250, "retry after midnight")

        start(midnight - 3600000)
        step(midnight - 4000)
        step(expected)
        check(saves === 2 && now === midnight - 1000 && expected === midnight + 250, "coincident retry")
        step(expected)
        check(saves === 3 && interval === 30000, "one reading per deadline")
        step(midnight - 500)
        check(saves === 4 && expected === midnight + 250, "clock moves back across midnight")

        start(midnight - 3600000)
        step(midnight + 100)
        check(saves === 1 && expected > midnight + 2000, "wake reading already covers the new day")
        step(expected)
        check(saves === 2 && interval === 30000, "one wake retry across the date change")

        start(midnight - 500)
        now = midnight + 100
        backend.reachability = NetworkInformation.Reachability.Local
        check(reconnect.running, "link pending at midnight")
        step(expected)
        check(saves === 1 && !reconnect.running && now === midnight + 250, "calendar covers pending link")
    }
    function links() {
        start(noon, true)
        step(noon + 3600000)
        now += 50
        locked = false
        backend.reachability = NetworkInformation.Reachability.Local
        check(saves === 1 && !reconnect.running, "wake, unlock and link burst")
        now += 2000
        backend.transportMedium = NetworkInformation.TransportMedium.WiFi
        backend.reachability = NetworkInformation.Reachability.Online
        check(reconnect.running && reconnect.interval === 250, "debounce backend changes")
        now += reconnect.interval
        reconnect.triggered()
        check(saves === 2 && !reconnect.running && interval === 30000, "backend replaces retry")
        backend.reachability = NetworkInformation.Reachability.Disconnected
        backend.transportMedium = NetworkInformation.TransportMedium.Unknown
        check(!reconnect.running, "ignore disconnects")
        backend.reachability = NetworkInformation.Reachability.Online
        check(reconnect.running, "reachability alone")
        locked = true
        check(saves === 3 && !reconnect.running, "lock covers pending link")
        locked = false
        now += 1000
        backend.transportMedium = NetworkInformation.TransportMedium.Ethernet
        check(reconnect.running, "medium alone")
        enabled = false
        step(now + 3000)
        check(saves === 4 && !running && !reconnect.running, "cancel pending checks")
        enabled = true
        check(interval === 30000, "no stale retry on re-enable")

        start(noon)
        backend.transportMedium = NetworkInformation.TransportMedium.WiFi
        now += 3600000
        reconnect.triggered()
        check(saves === 1 && interval === 3000, "link debounce stalled over sleep")
    }
    Component.onCompleted: Qt.callLater(function() {
        idle()
        noBackend(false)
        noBackend(true)
        calendar()
        links()
        if (!failed) console.log("CHECKPOINT_PASS")
        Qt.exit(failed ? 1 : 0)
    })
}
