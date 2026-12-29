pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import qs.Commons as C
import "plugin/ui" as Local

// Two fixture processes, three windows. Never activate a real client.
WindowTest {
    id: test
    marker: "WINDOWS"
    FloatingWindow {
        visible: true
        implicitWidth: 920
        implicitHeight: 610
        Local.Desk {
            id: desk
            width: test.small ? 440 : parent.width
            height: test.shortPrompt ? 310 : test.small ? 380 : parent.height
            strings: words
            firstPage: "tasks"
            standalone: true
        }
    }

    property bool small: false
    property bool shortPrompt: false
    property bool holdingSwitch: false
    property var visits: []
    property var prompt
    function window(address, pid, title, workspace) {
        return {address, lastIpcObject:{pid, mapped:true}, title, workspace:{name:workspace},
                wayland:{appId:"Editor", activate:() => test.visits.push(title),
                         close:() => test.fail("unexpected close")}}
    }
    readonly property var draft: window("a", 731, "Draft", "One")
    readonly property var notes: window("b", 731, "Notes", "Two")
    readonly property var chapter: window("c", 732, "Chapter", "Three")
    function search(text) {
        key(Qt.Key_F, Qt.ControlModifier)
        for (const char of text) key(char.charCodeAt(0))
        key(Qt.Key_Return)
    }

    Timer {
        interval: 80
        running: true
        repeat: true
        onTriggered: {
            const s = desk.session
            if (s.failed) return test.fail("sampler")
            const work = test.find(desk, item => item instanceof Local.Worklist)
            if (s.waiting || !s.ready || !work?.resultsReady || work.firstRequest) return
            const detail = s.tasks.detail
            const show = test.find(work, item => item.text === words.t("work.show"))
            const inspector = test.find(work, item => item instanceof Local.WorkInspector)
            switch (test.step) {
            case 0:
                s.intervalMs = 60000
                s.taskWindows = [test.draft, test.notes, test.chapter]
                s.dispatch("tick")
                break
            case 1:
                if (s.tasks.count !== 1 || s.tasks.rows[0].members !== 2) return test.fail("group")
                work.focusRows()
                test.key(Qt.Key_Down)
                break
            case 2:
                if (detail?.title !== "Draft" || !show) return test.fail("original window")
                // The old row remains interactive while a newer scan is in flight.
                s.taskWindows = [test.notes, test.draft, test.chapter]
                s.dispatch("tick")
                test.key(Qt.Key_Return)
                if (test.visits.join() !== "Draft") return test.fail("visited a reordered sibling")
                break
            case 3:
                if (detail?.title !== "Notes") return test.fail("new reading")
                s.taskWindows = [test.window("b", 731, "Replacement", "Two"), test.chapter]
                test.key(Qt.Key_Return)
                if (test.visits.length !== 1 || s.notice !== "work.windowGone")
                    return test.fail("reused address")
                s.taskWindows = [Object.assign({}, test.notes, {lastIpcObject:{pid:731, mapped:false}})]
                test.key(Qt.Key_Return)
                if (test.visits.length !== 1) return test.fail("unmapped window")
                s.notice = ""
                events.mousePress(show, show.width / 2, show.height / 2, Qt.LeftButton, 0, 0)
                s.taskWindows = [test.draft, test.notes, test.chapter]
                s.dispatch("tick")
                break
            case 4:
                events.mouseRelease(show, show.width / 2, show.height / 2, Qt.LeftButton, 0, 0)
                if (detail?.title !== "Draft" || test.visits.length !== 1 || s.notice !== "work.windowGone")
                    return test.fail("switch changed during click")
                test.search("NOTES")
                break
            case 5:
                if (detail?.title !== "Notes" || detail.workspace !== "Two" || detail.members !== 2)
                    return test.fail("second title")
                test.key(Qt.Key_Return)
                if (test.visits.join() !== "Draft,Notes") return test.fail("filtered Enter")
                test.search("THREE")
                break
            case 6:
                if (detail?.title !== "Chapter" || detail.windowPid !== 732 || !show)
                    return test.fail("second owner")
                if (!test.holdingSwitch) {
                    events.mousePress(show, show.width / 2, show.height / 2, Qt.LeftButton, 0, 0)
                    test.holdingSwitch = true
                    s.dispatch("tick")
                    return
                }
                events.mouseRelease(show, show.width / 2, show.height / 2, Qt.LeftButton, 0, 0)
                if (test.visits.join() !== "Draft,Notes,Chapter") return test.fail("filtered switch")
                s.togglePause()
                break
            case 7:
                if (!s.paused || show?.enabled) return test.fail("paused action")
                s.taskWindows = [test.chapter]
                work.changeMode("processes")
                test.search("NOTES")
                break
            case 8:
                if (!s.paused || s.tasks.count !== 1 || detail?.pid !== 731 || detail.title !== "Notes"
                    || !show || show.enabled) return test.fail("frozen caption")
                test.key(Qt.Key_Return)
                if (test.visits.length !== 3) return test.fail("activated while paused")
                s.togglePause()
                break
            case 9:
                if (s.paused || s.tasks.count || show?.enabled) return test.fail("stale result after resume")
                s.taskWindows = [test.draft, test.notes, test.chapter]
                s.dispatch("tick")
                break
            case 10:
                work.changeMode("apps")
                test.search("CHAPTER")
                break
            case 11: {
                const close = test.find(work, item => item.text === words.t("work.closeApp"))
                if (!close || detail?.windowPid !== 732) return test.fail("close action missing")
                close.clicked()
                test.prompt = test.find(inspector, item => item instanceof Local.AppClose)
                if (!test.prompt?.valid || test.prompt.count !== 3) return test.fail("filtered close count")
                // The filter matches one window. The confirmation still
                // covers all three and must expire if any one is replaced.
                s.taskWindows = [test.window("a", 731, "Draft", "One"), test.notes, test.chapter]
                if (test.prompt.pending || s.notice !== "work.windowsChanged")
                    return test.fail("replaced hidden sibling")
                s.taskWindows = [test.draft, test.notes, test.chapter]
                break
            }
            case 12:
                if (!test.prompt.ask()) return test.fail("retry")
                s.notice = ""
                s.taskWindows = [Object.assign({}, test.draft, {title:"Restarted"}), test.notes, test.chapter]
                test.prompt.confirm()
                if (!test.prompt.checking) return test.fail("close verification")
                break
            case 13:
                if (test.prompt.pending || test.prompt.ownerKey || s.notice !== "work.windowsChanged"
                    || !s.tasks.windowsLimited || detail?.members !== 1 || detail.windowOwners.length)
                    return test.fail("changed owner during close")
                work.showProcess("732:77")
                break
            case 14:
                if (detail?.key !== "732:77" || !inspector.actionable) return test.fail("process")
                inspector.ask(false)
                s.taskWindows = [Object.assign({}, test.chapter, {title:"Restarted"})]
                s.dispatch("tick")
                inspector.confirm()
                if (!inspector.queued) return test.fail("queued stop")
                break
            case 15:
                if (inspector.confirming || inspector.queued || inspector.stopRequest || detail
                    || s.notice !== "work.stopCancelled" || !s.tasks.windowsLimited
                    || s.tasks.rows.some(row => row.windowPid || row.title))
                    return test.fail("stop followed replacement")
                s.taskWindows = [test.window("c", 732, "Chapter", "Three")]
                s.dispatch("tick")
                break
            case 16:
                if (detail || s.tasks.windowsLimited || test.visits.length !== 3
                    || !s.tasks.rows.some(row => row.key === "732:88" && row.title === "Chapter"))
                    return test.fail("new owner")
                s.notice = ""
                test.small = true
                C.Style.spacingScaleWithFont = false
                C.Style.fontBaseSize = 22
                test.search("CHAPTER")
                break
            case 17:
                if (detail?.key !== "732:88") return test.fail("fresh process")
                test.key(Qt.Key_Delete)
                break
            case 18:
            case 21: {
                const cancel = test.find(inspector, item => item.text === words.t("work.cancel"))
                if (!test.shortPrompt) {
                    if (inspector.overflow || !cancel?.activeFocus || !cancel.inView())
                        return test.fail("confirmation clipped")
                    const action = test.find(inspector, item => item.destructive && item.enabled)
                    const subject = test.step === 18 ? "732" : "Editor"
                    const warning = words.t(test.step === 18 ? "work.warning" : "work.closeHint")
                    if (![action, cancel].every(b => b?.Accessible.description.includes(subject)
                        && b.Accessible.description.includes(warning))) return test.fail("unlabelled confirmation")
                    test.shortPrompt = true
                    return
                }
                if (!inspector.confirming || !cancel?.activeFocus || !cancel.inView()
                    || !inspector.overflow || inspector.contentY < 1) return test.fail("short prompt")
                test.key(Qt.Key_Home)
                if (inspector.contentY > 0 || !inspector.confirming) return test.fail("unreachable subject")
                test.key(Qt.Key_Return)
                if (s.waiting || !inspector.confirming || test.prompt.checking) return test.fail("hidden action")
                test.key(Qt.Key_Tab)
                break
            }
            case 19:
            case 22: {
                const cancel = test.find(inspector, item => item.text === words.t("work.cancel"))
                if (!cancel?.activeFocus || !cancel.inView()) return test.fail("return to cancel")
                test.key(Qt.Key_Escape)
                if (inspector.confirming || s.waiting) return test.fail("escape")
                test.shortPrompt = false
                if (test.step === 19) {
                    work.changeMode("apps")
                    test.search("CHAPTER")
                    break
                }
                test.pass()
                break
            }
            case 20:
                if (!test.prompt.ask()) return test.fail("short close")
                break
            }
            ++test.step
        }
    }
}
