pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import qs.Commons as C
import "plugin/ui" as Local

// The private helper reads two invented processes. Only atlas belongs to
// the build group. Change the order of its findings between input events.
WindowTest {
    id: test
    marker: "INVESTIGATION"
    FloatingWindow {
        visible: true
        implicitWidth: 920
        implicitHeight: 610
        Local.Desk {
            id: desk
            standalone: true
            firstPage: "insights"
            strings: words
            width: 440
            height: 380
        }
    }
    property var build
    property var other
    function group(path) {
        return find(desk, item => item.text === words.t("viewTasks") && item.path === path)
    }
    function leader(key) {
        return find(desk, item => item instanceof Local.JumpRow && item.target === key)
    }
    function focused(item, report) {
        if (!item?.activeFocus) return false
        const y = item.mapToItem(report, 0, 0).y
        return y >= -1 && y + item.height <= report.height + 1
    }
    function snapshot(at, constraints) {
        const s = desk.session
        const insights = Object.assign({}, s.insights, {at, constraints})
        s.record({at, uptime:s.uptime, health:s.health, meters:s.meters, insights})
    }

    Timer {
        interval: 80
        running: true
        repeat: true
        onTriggered: {
            const s = desk.session
            if (s.failed) return test.fail("sampler")
            if (!s.ready || s.waiting) return
            const report = test.find(desk, item => item instanceof Local.Insights)
            const build = test.group("/build.slice")
            switch (test.step) {
            case 0:
                if (!s.insights) return
                if (s.incidents[0]?.path !== "/build.slice") return test.fail("fixture")
                s.intervalMs = 60000
                test.build = s.incidents[0]
                test.other = Object.assign({}, test.build, {path:"/other.slice", name:"other"})
                s.incidents = [test.build, test.other]
                test.find(report, item => item instanceof Local.Press && item.text === words.t("technicalDetails")).clicked()
                break
            case 1:
                build.forceActiveFocus()
                break
            case 2: {
                if (!test.focused(build, report)) return test.fail("build out of view")
                const x = build.width / 2, y = build.height / 2
                events.mousePress(build, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                s.incidents = [test.other, test.build]
                events.mouseRelease(build, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                if (desk.page !== "insights") return test.fail("opened replacement group")
                break
            }
            case 3:
                if (!test.focused(build, report)) return test.fail("keyboard stayed on the old slot")
                if (!build.Accessible.name.includes(test.build.name)) return test.fail("ambiguous group link")
                test.key(Qt.Key_End)
                test.key(Qt.Key_Return)
                if (desk.page !== "insights") return test.fail("activated a hidden group")
                build.forceActiveFocus()
                // A new layout can move the focused group off screen one
                // frame before the queued scroll catches up.
                report.contentY = 0
                test.key(Qt.Key_Return)
                if (desk.page !== "insights" || !test.focused(build, report))
                    return test.fail("opened before revealing")
                break
            case 4:
                test.key(Qt.Key_Return)
                if (desk.page !== "tasks") return test.fail("group link")
                break
            case 5:
                if (!s.tasks) return
                if (!s.query.mine || s.query.scope !== "/build.slice" || s.query.mode !== "processes"
                    || s.query.sort !== "memory" || s.query.asc || s.tasks.count !== 1
                    || s.tasks.rows[0].key !== "731:77") return test.fail("wrong group, user or order")
                test.key(Qt.Key_Escape)
                break
            case 6:
                if (!s.insights) return
                if (!report.expanded || !test.focused(build, report)) return test.fail("lost group on return")
                test.leader("732:77").forceActiveFocus()
                break
            case 7: {
                const memory = s.insights.busiest.memory
                if (memory.length !== 2 || !test.focused(test.leader("732:77"), report))
                    return test.fail("memory ranking")
                s.insights = Object.assign({}, s.insights, {
                    busiest:Object.assign({}, s.insights.busiest, {memory:[memory[1], memory[0]]})})
                break
            }
            case 8:
                if (!test.focused(test.leader("732:77"), report)) return test.fail("rank change")
                test.key(Qt.Key_Space)
                if (desk.page !== "tasks") return test.fail("leader link")
                break
            case 9:
                if (!s.tasks) return
                if (s.query.scope || s.query.mine || s.query.sort !== "memory" || s.query.asc
                    || s.tasks.detail?.key !== "732:77" || !s.tasks.detail.visible)
                    return test.fail("wrong process or inherited filter")
                test.key(Qt.Key_Escape)
                break
            case 10: {
                if (!s.insights) return
                if (!report.expanded || !test.focused(test.leader("732:77"), report))
                    return test.fail("lost process on return")
                const replacement = Object.assign({}, s.insights.busiest.memory[0], {key:"732:99"})
                s.insights = Object.assign({}, s.insights, {
                    busiest:Object.assign({}, s.insights.busiest, {memory:[replacement]})})
                break
            }
            case 11: {
                test.key(Qt.Key_Return)
                if (desk.page !== "insights" || !report.activeFocus) return test.fail("followed reused PID")
                C.Style.spacingScaleWithFont = false
                C.Style.fontBaseSize = 22
                report.expanded = false
                const at = s.insights.at
                test.snapshot(at, [{path:"/render.slice", name:"Renderer", reason:"oomKill", resource:"memory",
                    events:{oomKill:1}, limit:4 * 1024 ** 3, seconds:.25, empty:true}])
                test.snapshot(at + .01, [test.build, test.other])
                break
            }
            case 12: {
                const link = test.group("/render.slice")
                const heading = test.find(report, item => item.text === words.t("health.title"))
                if (!heading || heading.truncated) return test.fail("clipped health heading")
                if (report.findings[0]?.reason !== "oomKill" || !link
                    || !link.Accessible.description.includes("250\u00a0ms") || !link.Accessible.description.includes("4\u00a0GiB")
                    || !link.Accessible.description.includes(words.t("insights.empty"))
                    || !test.find(report, item => item.text === words.t("insights.empty") && !item.truncated))
                    return test.fail("kill hidden by newer waits")
                link.forceActiveFocus()
                break
            }
            case 13: {
                const link = test.group("/render.slice")
                if (!test.focused(link, report)) return test.fail("empty group below viewport")
                const x = link.width / 2, y = link.height / 2
                events.mousePress(link, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                s.incidents = s.incidents.map(event => Object.assign({}, event, {time:Date.now()}))
                events.mouseRelease(link, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                if (desk.page !== "tasks") return test.fail("ordinary refresh canceled click")
                break
            }
            case 14: {
                if (!s.tasks) return
                const label = test.find(desk, item => item.text === words.t("work.emptyScope"))
                if (s.tasks.count || s.query.scope !== "/render.slice" || !label || label.truncated)
                    return test.fail("ambiguous empty scope")
                const scope = test.find(desk, item => item.Accessible.name === words.t("scope").arg("Renderer"))
                if (!scope || scope.truncated || !scope.text.includes("Renderer")) return test.fail("group clipped")
                test.key(Qt.Key_Escape)
                break
            }
            case 15:
                if (!s.insights) return
                if (!test.focused(test.group("/render.slice"), report)) return test.fail("lost empty group")
                test.snapshot(s.insights.at + 301, [test.build])
                break
            case 16:
                if (test.group("/render.slice") || !report.activeFocus) return test.fail("expired group")
                test.key(Qt.Key_Return)
                if (desk.page !== "insights") return test.fail("opened next group on expiry")
                test.pass()
                break
            }
            ++test.step
        }
    }
}
