pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "plugin/ui" as Local
import "plugin/ui/Units.js" as Units

// Use the real Session and helper with check_ui's two synthetic processes.
// Check dispatch at the key event, independent of machine speed.
WindowTest {
    id: test
    marker: "QUERY"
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

    property int due: 0
    property double frozenAt: 0
    readonly property var session: desk.session
    function press(key, modifiers = Qt.NoModifier) { events.keyClick(key, modifiers, 0) }
    function checkActivity(pid, samples) {
        const panel = find(desk, item => item.objectName === "task-activity")
        const row = session.tasks.detail
        const cell = key => find(panel, item => item.objectName === "task-current-" + key)
        return panel && row.pid === pid && session.tasks.activity?.length === samples
            && cell("cpu")?.text === Units.pretty(row.cpu, "%")
            && cell("memory")?.text === Units.memory(row.memory)
            && cell("io")?.text === Units.friendly(row.io, "B/s")
    }
    function typeDigits(text) {
        press(Qt.Key_F, Qt.ControlModifier)
        for (const digit of text) press(digit.charCodeAt(0))
    }
    function sent(text) {
        return session.query.search === text && session.sentRevision === session.revision
            && find(desk, item => item.filterHint)?.text === text
    }
    function checkWindows() {
        function window(pid, appId, title, name = "Desk") {
            return {lastIpcObject:{pid}, wayland:{appId}, title, workspace:{name}}
        }
        const many = Array.from({length:100}, () => window(700, "Browser", "Tab 0"))
        many.push(window(700, "WebApp", "Mail"), window(701, "Reader", "Book"))
        const hints = session.windows(true, many)
        if (hints.limited || hints.items?.length !== 3 || hints.items[0].title !== "Tab 0"
            || hints.items[1].app !== "WebApp" || hints.items[2].pid !== 701) return false
        const brief = session.windows(false, many)
        if (brief.items.length !== 3 || brief.targets.size
            || brief.items.some(item => "title" in item || "workspace" in item || "windowId" in item))
            return false
        // Separators can occur in any field. Both the app and the workspace
        // boundaries matter even when the concatenated text is identical.
        const distinct = session.windows(true, [window(700, "a:b", "d:e", "c"), window(700, "a:b", "e", "cd:"),
            window(700, "a:", "d:e", "bc"), window(700, "a:b", "d:e", "c")])
        if (distinct.items.length !== 3 || distinct.targets.size !== 3) return false
        // Additional titles cannot crowd a different app out of the request.
        const docs = Array.from({length:100}, (_, i) => window(700, "Browser", "Tab " + i))
        const hidden = window(702, "Other", "Unmapped")
        hidden.lastIpcObject.mapped = false
        const more = session.windows(true, [hidden, ...docs, ...many])
        if (!more.limited || more.items.length !== 67 || more.items[64].title !== "Tab 64"
            || more.items[65].app !== "WebApp" || more.items[66].pid !== 701
            || more.items.some(item => "address" in item || "handle" in item)
            || new Set(more.items.map(item => item.windowId)).size !== 67) return false
        const full = Array.from({length:96}, (_, i) => window(800 + i, "Window", "Document"))
        full.push(full[0])
        if (session.windows(true, full).limited) return false
        full.push(window(900, "Extra", "Overflow"))
        const capped = session.windows(true, full)
        if (!capped.limited || capped.items.length !== 96) return false

        // Even if each character needs a six-byte JSON escape, leave
        // headroom for the rest of the helper's 256 KiB request.
        const escaped = "\u0001"
        const longest = Array.from({length:160}, (_, i) => {
            const item = window(800 + i % 96, escaped.repeat(64), escaped.repeat(127) + (i < 96 ? "A" : "B"))
            item.workspace.name = escaped.repeat(24)
            return item
        })
        const all = session.windows(true, longest)
        return !all.limited && all.items.length === 160 && JSON.stringify(all.items).length < 240000
    }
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
            if (s.listing && (!work?.resultsReady || work.pageMove || work.firstRequest)) return
            switch (test.step) {
            case 0:
                if (!test.checkWindows()) return test.fail("duplicate window hints")
                s.intervalMs = 5000
                s.change({mode:"processes", sort:"pid", asc:true, limit:1})
                break
            case 1:
                work.focusRows()
                test.press(Qt.Key_Home)
                break
            case 2:
                if (s.tasks.detail?.pid !== 731) return test.fail("first task")
                if (!test.checkActivity(731, 1)) return test.fail("missing current readings")
                test.click(test.find(work, item => item instanceof Local.TaskHeading && item.field === "memory"))
                if (s.sentRevision !== s.revision || s.sentOp !== "view") return test.fail("sort dispatch")
                break
            case 3:
                if (s.tasks.offset !== 0 || s.tasks.rows[0].pid !== 732 || s.tasks.detail?.visible
                    || s.query.selected !== "731:77") return test.fail("pointer sort")
                if (!test.checkActivity(731, 1)) return test.fail("off-page readings after sorting")
                s.dispatch("tick")
                break
            case 4:
                if (s.tasks.offset !== 0) return test.fail("refresh after sort")
                if (!test.frozenAt) {
                    if (!test.checkActivity(731, 2)) return test.fail("off-page activity")
                    test.frozenAt = s.taskAt
                    s.togglePause()
                    return
                }
                if (s.paused) {
                    const serial = s.serial
                    const panel = test.find(work, item => item.objectName === "task-activity")
                    if (!panel || !test.checkActivity(731, 2)) return test.fail("lost paused activity")
                    test.click(test.find(panel, item => item.objectName === "task-peak-memory"))
                    test.press(Qt.Key_Home)
                    if (!(panel.pinned?.at < test.frozenAt) || s.serial !== serial) return test.fail("paused peak")
                    s.togglePause()
                    return
                }
                if (s.taskAt <= test.frozenAt || !test.checkActivity(731, 1))
                    return test.fail("stale activity after resume")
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
                if (!test.checkActivity(732, 1)) return test.fail("carried previous readings")
                test.find(work, item => item instanceof Local.TaskHeading && item.field === "memory").forceActiveFocus()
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
                test.click(test.find(work, item => item instanceof Local.TaskHeading && item.field === "pid"))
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
                s.change({mode:"processes", sort:"pid", asc:true})
                desk.go("tasks")
                break
            case 25:
                work.changeMode("services")
                s.dispatch("tick") // The fixture assigns the two service units on a live scan.
                break
            case 26: {
                const services = test.find(work, item => item instanceof Local.TaskSources)
                if (services.rows.length !== 2) return test.fail("service units")
                // The helper must ignore this old order when the scan finishes.
                s.dispatch("tick")
                test.click(test.find(services, item => item.field === "name"))
                if (!s.waiting || services.rows.length || services.currentKey) return test.fail("stale services")
                break
            }
            case 27: {
                const services = test.find(work, item => item instanceof Local.TaskSources)
                if (!s.query.serviceAsc || services.rows[0]?.unit !== "backup.service"
                    || s.sentOp !== "view") return test.fail("service name sort")
                s.togglePause()
                break
            }
            case 28: {
                if (!s.paused) return test.fail("service pause")
                const services = test.find(work, item => item instanceof Local.TaskSources)
                test.frozenAt = s.points[s.points.length - 1].at
                const header = test.find(work, item => item.objectName === "service-heading-1")
                header.forceActiveFocus()
                // The key event can also process a fast reply. Check which
                // request was sent, even when it has already finished.
                const before = s.serial
                test.press(Qt.Key_Enter, Qt.KeypadModifier)
                if (s.serial !== before + 1 || s.sentRevision !== s.revision || s.sentOp !== "view"
                        || s.query.serviceAsc || s.query.serviceSort !== "memory")
                    return test.fail("frozen memory sort")
                break
            }
            case 29: {
                const services = test.find(work, item => item instanceof Local.TaskSources)
                const header = test.find(services, item => item.objectName === "service-heading-1")
                if (!header.activeFocus || !header.current || services.rows[0].memory <= services.rows[1].memory)
                    return test.fail("descending memory")
                test.press(Qt.Key_Space)
                test.press(Qt.Key_Down)
                break
            }
            case 30: {
                const services = test.find(work, item => item instanceof Local.TaskSources)
                if (!s.query.serviceAsc || services.rows[0].memory >= services.rows[1].memory)
                    return test.fail("ascending memory")
                if (services.currentKey !== services.rows[0].key) return test.fail("first sorted service")
                test.due = s.serial + 1
                test.press(Qt.Key_Return)
                if (s.query.mode !== "processes") return test.fail("paused service jump")
                break
            }
            case 31:
            case 32: {
                const parent = test.step === 31
                const target = parent ? "732:77" : "731:77"
                const inspector = test.find(work, item => item instanceof Local.WorkInspector)
                if (!s.paused || s.serial !== test.due || s.sentOp !== "view" || s.tasks.detail?.canEnd
                        || !s.tasks.detail?.visible || s.query.offset !== (parent ? 0 : 1)
                        || s.tasks.detail.key !== (parent ? "731:77" : "732:77"))
                    return test.fail("frozen process")
                test.press(Qt.Key_Delete)
                if (!inspector || inspector.pending || inspector.actionable) return test.fail("paused action")
                const link = test.find(inspector, item => item instanceof Local.JumpRow && item.target === target)
                if (!link?.actionable) return test.fail("paused relative")
                test.due = s.serial + 1
                link.forceActiveFocus()
                test.press(Qt.Key_Return)
                break
            }
            case 33:
                if (!s.paused || s.serial !== test.due || s.tasks.detail?.key !== "731:77")
                    return test.fail("frozen parent")
                test.press(Qt.Key_Escape)
                break
            case 34: {
                const services = test.find(work, item => item instanceof Local.TaskSources)
                if (!s.paused || services?.currentKey !== "731:77" || s.sentOp !== "view"
                        || s.points[s.points.length - 1].at !== test.frozenAt)
                    return test.fail("frozen return")
                work.changeMode("processes")
                break
            }
            case 35: {
                if (!s.paused || s.query.sort !== "pid" || !s.query.asc || s.tasks.rows[0]?.pid !== 731)
                    return test.fail("independent process order")
                const header = test.find(work, item => item instanceof Local.TaskHeading && item.field === "user")
                header.forceActiveFocus()
                test.press(Qt.Key_Enter, Qt.KeypadModifier)
                test.press(Qt.Key_Down)
                break
            }
            case 36: {
                if (!s.paused || s.query.sort !== "user" || !s.query.asc || s.tasks.detail?.pid !== 732)
                    return test.fail("paused user sort and selection")
                const header = test.find(work, item => item instanceof Local.TaskHeading && item.field === "user")
                if (!header.Accessible.name.includes(words.t("work.az"))) return test.fail("user direction")
                test.click(header)
                break
            }
            case 37:
                if (s.query.sort === "user") {
                    if (s.query.asc) return test.fail("reverse user sort")
                    test.click(test.find(work, item => item instanceof Local.TaskHeading && item.field === "pid"))
                    return
                }
                if (!s.followSelection) {
                    if (s.tasks.detail?.visible || s.tasks.selectedOffset !== 1) return test.fail("detached task")
                    test.due = s.serial + 1
                    test.click(test.find(work, item => item instanceof Local.Press && item.text === words.t("work.follow")))
                    if (!s.followSelection) return test.fail("follow button")
                    return
                }
                if (!s.paused || s.serial !== test.due || s.query.offset !== 1 || !s.tasks.detail?.visible
                        || s.tasks.detail.key !== "732:77" || s.tasks.detail.canEnd
                        || !test.checkActivity(732, 1)) return test.fail("paused follow")
                work.changeMode("apps")
                break
            case 38:
                if (s.query.sort !== "cpu" || s.query.asc) return test.fail("hidden user order")
                work.changeMode("services")
                break
            case 39:
                work.focusSearch()
                work.refine({search:"pipewire"})
                break
            case 40:
                if (s.tasks.services?.rows.length !== 1) return test.fail("service filter")
                test.press(Qt.Key_Escape)
                break
            case 41: {
                const services = test.find(work, item => item instanceof Local.TaskSources)
                if (s.query.search || services?.rows.length !== 2 || !services.activeFocus
                        || services.currentKey !== services.rows[0].key) return test.fail("cleared service filter")
                s.togglePause()
                s.change({sort:"pid", asc:true})
                break
            }
            case 42: {
                const services = test.find(work, item => item instanceof Local.TaskSources)
                services.focusFirst()
                services.pick(services.rows.findIndex(item => item.unit === "pipewire.service"))
                if (s.paused || services.currentKey !== "732:77") return test.fail("off-page service")
                test.due = s.serial + 1
                test.press(Qt.Key_Return)
                break
            }
            case 43: {
                if (s.serial !== test.due || s.query.mode !== "processes" || s.query.offset !== 1
                        || s.tasks.rows[0]?.key !== "732:77" || !s.tasks.detail?.visible)
                    return test.fail("single request to service leader")
                test.click(test.find(work, item => item instanceof Local.TaskHeading && item.field === "pid"))
                break
            }
            case 44: {
                if (s.query.asc || s.query.offset !== 0 || !s.tasks.detail?.visible)
                    return test.fail("descending PID after service jump")
                test.click(test.find(work, item => item instanceof Local.TaskHeading && item.field === "pid"))
                break
            }
            case 45: {
                if (s.query.offset !== 0 || s.query.selected !== "732:77" || s.tasks.detail?.visible)
                    return test.fail("sort after service jump")
                test.press(Qt.Key_Escape)
                break
            }
            case 46: {
                if (desk.page !== "tasks") return test.fail("left Tasks on Back")
                const services = test.find(work, item => item instanceof Local.TaskSources)
                if (!services?.activeFocus || services.currentKey !== "732:77"
                        || services.sortField !== "memory" || !services.ascending)
                    return test.fail("return to service")
                work.focusSearch()
                work.refine({search:"backup"})
                test.press(Qt.Key_Return)
                break
            }
            case 47: {
                const services = test.find(work, item => item instanceof Local.TaskSources)
                if (!services.activeFocus || services.currentKey !== "731:77") return test.fail("filtered target")
                test.press(Qt.Key_Return)
                break
            }
            case 48: {
                // Follow a child onto a different page. Back still belongs
                // to the filtered service that started the investigation.
                if (s.query.search) return test.fail("process inherited service search")
                if (s.tasks.detail?.key === "731:77") {
                    const child = test.find(work, item => item instanceof Local.JumpRow && item.target === "732:77")
                    if (!child?.actionable) return test.fail("missing child")
                    test.due = s.serial + 1
                    child.activate()
                    if (s.query.selected !== "732:77") return test.fail("child jump")
                    return
                }
                if (s.tasks.detail?.key !== "732:77" || !s.tasks.detail.visible || s.query.offset !== 1
                        || test.due !== s.serial) return test.fail("single request to child")
                test.click(test.find(desk, item => item instanceof Local.Press && item.tooltipText === words.t("sources.back")))
                break
            }
            case 49: {
                const services = test.find(work, item => item instanceof Local.TaskSources)
                if (!test.sent("backup") || !services?.activeFocus || services.currentKey !== "731:77"
                        || services.rows.length !== 1) return test.fail("restore service search")
                test.press(Qt.Key_Escape)
                break
            }
            case 50:
                if (s.query.search || s.tasks.services?.rows.length !== 2) return test.fail("clear restored search")
                work.changeMode("startup")
                break
            case 51:
                if (s.tasks.startup?.total !== 66 || s.tasks.startup.entries.length !== 64)
                    return test.fail("startup limit")
                s.togglePause()
                work.focusSearch()
                work.refine({search:"user service"})
                test.press(Qt.Key_Down)
                break
            case 52: {
                const sources = test.find(work, item => item instanceof Local.TaskSources)
                if (!s.paused || s.sentOp !== "view" || sources.rows.length !== 1 || sources.selectedIndex !== 0
                        || sources.rows[0].name !== "Audio" || !sources.activeFocus)
                    return test.fail("translated source after limit")
                work.changeMode("processes")
                if (s.query.mode !== "startup") return test.fail("left frozen startup")
                work.focusSearch()
                work.refine({search:"clock"})
                test.press(Qt.Key_Return)
                break
            }
            case 53:
                if (!s.paused || s.tasks.startup?.entries[0]?.source !== "omarchy" || s.tasks.startup.total)
                    return test.fail("omarchy result after limit")
                test.press(Qt.Key_Escape)
                break
            case 54:
                if (s.query.search || s.tasks.startup?.total !== 66) return test.fail("restore startup list")
                s.togglePause()
                break
            case 55:
                test.press(Qt.Key_Escape)
                break
            case 56:
                if (desk.page !== "overview") return test.fail("return to original page")
                test.pass()
                break
            }
            ++test.step
        }
    }
}
