pragma ComponentBehavior: Bound
import QtQuick
import QtTest as Testing
import Quickshell
import qs.Commons as C
import "plugin/ui" as Local

// Use the real Session and helper with check_ui's two synthetic processes.
// Check dispatch at the key event, independent of machine speed.
ShellRoot {
    id: test
    C.Translations { id: words; directory: Qt.resolvedUrl("plugin/i18n") }
    Testing.TestEvent { id: events }
    FloatingWindow {
        visible: true
        implicitWidth: 920
        implicitHeight: 560
        Local.Desk {
            id: desk
            anchors.fill: parent
            strings: words
            firstPage: "tasks"
            standalone: true
        }
    }

    property int step: 0
    property int due: 0
    readonly property var session: desk.session
    function find(item, match) {
        if (!item.visible) return null
        if (match(item)) return item
        for (const child of item.children) {
            const found = find(child, match)
            if (found) return found
        }
        return null
    }
    function press(key, modifiers = Qt.NoModifier) { events.keyClick(key, modifiers, 0) }
    function click(item) {
        if (!item) return fail("missing control")
        events.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, 0, 0)
    }
    function typeDigits(text) {
        press(Qt.Key_F, Qt.ControlModifier)
        for (const digit of text) press(digit.charCodeAt(0))
    }
    function sent(text) {
        return session.query.search === text && session.sentRevision === session.revision
            && find(desk, item => item.filterHint)?.text === text
    }
    function fail(reason) { console.log("QUERY_FAIL", step, reason); Qt.quit() }
    Connections {
        target: desk.session
        function onTasksChanged() {
            const s = test.session
            if (s.tasks && s.sentRevision !== s.revision) test.fail("stale rows")
        }
    }
    Timer {
        running: true
        repeat: true
        interval: 50
        onTriggered: {
            const s = test.session
            if (s.failed) return test.fail("helper")
            if (s.waiting || !s.ready || s.sentRevision !== s.revision) return
            const work = test.find(desk, item => item instanceof Local.Worklist)
            if (s.listing && (!work?.resultsReady || work.pageMove || work.firstRequested >= 0)) return
            switch (test.step) {
            case 0:
                s.intervalMs = 5000
                s.change({mode:"processes", sort:"pid", asc:true, limit:1})
                break
            case 1:
                work.focusRows()
                test.press(Qt.Key_Home)
                break
            case 2:
                if (s.tasks.detail?.pid !== 731) return test.fail("first task")
                test.click(test.find(work, item => item.field === "memory" && item.sortable))
                if (s.sentRevision !== s.revision || s.sentOp !== "view") return test.fail("sort dispatch")
                break
            case 3:
                if (s.tasks.offset !== 0 || s.tasks.rows[0].pid !== 732 || s.tasks.detail?.visible
                    || s.query.selected !== "731:77") return test.fail("pointer sort")
                s.dispatch("tick")
                break
            case 4:
                if (s.tasks.offset !== 0) return test.fail("refresh after sort")
                test.press(Qt.Key_1, Qt.ControlModifier)
                break
            case 5:
                if (desk.page !== "overview") return test.fail("overview")
                test.press(Qt.Key_2, Qt.ControlModifier)
                break
            case 6:
                if (s.tasks.offset !== 0 || s.tasks.rows[0].pid !== 732) return test.fail("reopen tasks")
                work.focusRows()
                test.press(Qt.Key_Home)
                break
            case 7:
                if (s.tasks.detail?.pid !== 732) return test.fail("new selection")
                test.find(work, item => item.field === "memory" && item.sortable).forceActiveFocus()
                test.press(Qt.Key_Return)
                work.focusRows()
                break
            case 8:
                if (s.tasks.offset !== 0 || s.tasks.rows[0].pid !== 731 || s.query.selected !== "732:77")
                    return test.fail("keyboard sort")
                test.typeDigits("731")
                if (s.query.search !== "731" || s.sentRevision === s.revision) return test.fail("typing")
                test.press(Qt.Key_Return)
                if (!test.sent("731")) return test.fail("enter")
                break
            case 9:
                if (s.tasks.detail?.pid !== 731 || s.tasks.count !== 1) return test.fail("search result")
                test.press(Qt.Key_Escape)
                if (!test.sent("") || s.query.selected) return test.fail("escape")
                break
            case 10:
                if (s.tasks.count !== 2) return test.fail("clear results")
                test.typeDigits("9")
                test.press(Qt.Key_Backspace)
                if (!test.sent("")) return test.fail("delete last character")
                break
            case 11:
                test.typeDigits("99999")
                test.press(Qt.Key_Down)
                if (!test.sent("99999")) return test.fail("down")
                break
            case 12: {
                const field = test.find(work, item => item.filterHint)
                const list = test.find(work, item => item instanceof ListView)
                if (s.tasks.count || list?.count !== 0 || !field?.activeFocus) return test.fail("empty search")
                test.click(test.find(work, item => item instanceof Local.Press && item.text === "×"))
                if (!test.sent("")) return test.fail("clear button")
                break
            }
            case 13:
                s.dispatch("tick")
                test.typeDigits("732")
                test.press(Qt.Key_Down)
                if (s.query.selected) return test.fail("stale selection")
                break
            case 14: {
                const list = test.find(work, item => item instanceof ListView)
                const match = list?.itemAtIndex(0)
                if (s.tasks.detail?.pid !== 732 || s.tasks.count !== 1 || list?.count !== 1
                    || !match?.chosen || match.itemRow.key !== s.tasks.detail.key) return test.fail("search during poll")
                test.typeDigits("731")
                test.press(Qt.Key_Return)
                test.press(Qt.Key_Escape)
                break
            }
            case 15:
                if (!test.sent("") || s.query.selected || s.tasks.count !== 2) return test.fail("cancel pending search")
                // Send the same edit as a pasted phrase, with no clipboard access.
                work.refine({search:"731"})
                if (!test.sent("731")) return test.fail("multi-character input")
                break
            case 16:
                if (s.tasks.count !== 1 || s.tasks.rows[0].pid !== 731) return test.fail("pasted result")
                work.focusSearch()
                test.typeDigits("732")
                if (s.sentRevision === s.revision) return test.fail("replacing search")
                break
            case 17:
                if (s.tasks.count !== 1 || s.tasks.rows[0].pid !== 732) return test.fail("typed replacement")
                // Fire the periodic timer during the typing delay. A later
                // edit must neither starve the scan nor select the old row.
                test.typeDigits("731")
                s.scheduledPoll()
                if (!test.sent("731") || s.sentOp !== "view" || !s.needsPoll) return test.fail("view before scan")
                test.due = s.serial + 1
                work.refine({search:"732"})
                break
            case 18:
                if (s.serial !== test.due || s.sentOp !== "tick" || s.needsPoll || s.query.selected
                        || s.tasks.count !== 1 || s.tasks.rows[0].pid !== 732) return test.fail("queued refresh")
                test.press(Qt.Key_Escape)
                break
            case 19:
                work.page(1)
                if (!s.waiting || s.query.offset !== 1) return test.fail("page dispatch")
                test.click(test.find(work, item => item.field === "pid" && item.sortable))
                break
            case 20:
                if (s.tasks.offset !== 0 || s.tasks.rows[0].pid !== 731) return test.fail("sort during page turn")
                work.changeMode("apps")
                break
            case 21:
                work.pick(0, true)
                if (!s.waiting || !s.query.expanded) return test.fail("expand dispatch")
                break
            case 22:
                if (s.tasks.count !== 3 || s.tasks.detail?.key !== s.query.expanded
                        || s.query.selected !== s.query.expanded) return test.fail("expanded selection")
                // Leave while a cached view is in flight. Pause must never
                // freeze the reduced Tasks readings on the processor page.
                work.pick(0, true)
                if (s.sentOp !== "view" || !s.waiting) return test.fail("collapse dispatch")
                desk.go("overview")
                if (s.canPause) return test.fail("pause during navigation")
                break
            case 23:
                if (!s.canPause || !s.meters[0].cores?.length) return test.fail("missing processor detail")
                s.dispatch("tick")
                s.togglePause()
                s.dispatch("tick") // A last refresh request must not disable Resume.
                break
            case 24:
                if (!s.paused || !s.canPause || !s.meters[0].cores?.length) return test.fail("paused processor detail")
                s.togglePause()
                if (s.paused) return test.fail("resume")
                console.log("QUERY_PASS")
                Qt.quit()
                break
            }
            ++test.step
        }
    }
}
