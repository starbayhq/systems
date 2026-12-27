pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import qs.Commons as C
import "ui" as Local

ShellRoot {
    id: test
    C.Translations { id: words; directory: Qt.resolvedUrl("i18n") }
    QtObject {
        id: model
        property var strings: words
        property var insights: test.sample()
        property var meters: []
        property var uptime: null
        property var health: null
        property bool paused: false
        property var incidents: []
    }
    FloatingWindow {
        visible: true
        implicitWidth: 1060
        implicitHeight: 680
        Local.Insights { id: report; width: 1060; height: 680; session: model }
    }

    function sample() { return JSON.parse(Quickshell.env("INSIGHTS_SAMPLE")) }
    function find(item, match) {
        if (!item.visible) return null
        if (match(item)) return item
        for (const child of item.children) {
            const found = find(child, match)
            if (found) return found
        }
        return null
    }
    function cell(key) {
        return find(report, item => item instanceof Local.FactCell && item.caption === words.t(key))
    }
    function fail(reason) { console.log("INSIGHTS_FAIL", step, reason); Qt.quit() }
    property int step: 0
    property Local.JumpRow leader
    property string original
    Timer {
        running: true
        repeat: true
        interval: 70
        onTriggered: {
            const gpu = test.cell("gpu")
            const disk = test.cell("disk")
            if (!gpu || !disk) return test.fail("missing hardware")
            for (const cell of [gpu, disk]) {
                const row = report.profile[cell.index]
                if (cell.value !== (row.lines ? report.hardwareText(row.lines, cell.width) : row.value))
                    return test.fail("stale " + cell.caption)
            }
            switch (test.step) {
            case 0:
                test.leader = test.find(report, item => item.target === "1221:88" && item.description.includes("14.2%"))
                if (!test.leader) return test.fail("missing leader")
                test.original = gpu.value
                model.insights = test.sample()
                break
            case 1: {
                if (gpu.value !== test.original) return test.fail("identical snapshot")
                const next = test.sample()
                // The new task has the same CPU reading, and both hardware lists keep their lengths.
                Object.assign(next.busiest.cpu[0], {key:"2331:11", name:"Second task", pid:2331})
                next.meters.find(m => m.kind === "gpu").displays = 2
                next.meters.find(m => m.kind === "disk").devices[1].model = "Replacement"
                model.insights = next
                break
            }
            case 2:
                if (gpu.value === test.original || !disk.value.includes("Replacement")
                    || test.leader.target !== "2331:11" || !test.leader.description.includes("Second task 14.2%"))
                    return test.fail("same-size replacement")
                test.original = gpu.value
                C.Style.fontOverrides = ({body:36})
                model.incidents = [{resource:"memory", reason:"pressure", name:"Build", path:"/build.slice",
                                    time:Date.now(), pressure:5.4, current:1024}]
                break
            case 3:
                if (gpu.value === test.original) return test.fail("font wrapping")
                C.Style.fontOverrides = ({})
                report.width = 710
                report.expanded = true
                C.I18n.languageFile.path = Quickshell.env("INSIGHTS_LANGUAGE")
                break
            case 4: {
                if (!test.leader.description.includes("14,2%") || !disk.value.includes("nvme0n1"))
                    return test.fail("language or expansion")
                const proof = report.evidence(model.incidents[0])
                if (!test.find(report, item => item.text === proof)) return test.fail("hidden evidence")
                const next = test.sample()
                const storage = next.meters.find(m => m.kind === "disk")
                storage.volumes.length = storage.devices.length = 1
                next.busiest.cpu = []
                report.expanded = false
                model.insights = next
                break
            }
            case 5:
                if (disk.value.includes("Replacement") || test.leader.target || test.leader.description.includes("14,2%"))
                    return test.fail("compact storage or inactive task")
                console.log("INSIGHTS_PASS")
                Qt.quit()
                break
            }
            ++test.step
        }
    }
}
