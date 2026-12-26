pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import qs.Commons as C
import "ui" as Local

// The screenshot tool stages only visual components and the demo reader.
ShellRoot {
    id: gallery
    C.Translations { id: words; directory: Qt.resolvedUrl("i18n") }
    FloatingWindow {
        visible: true
        implicitWidth: desk.width
        implicitHeight: desk.height
        color: C.Color.menu.background
        Local.Desk {
            id: desk
            width: Number(Quickshell.env("EXAMPLE_WIDTH"))
            height: Number(Quickshell.env("EXAMPLE_HEIGHT"))
            standalone: true
            strings: words
        }
    }
    readonly property var pages: ["overview", "history", "storage", "network", "apps", "services", "startup", "insights"]
    property int step: 0
    function find(item, name) {
        if (!item.visible) return null
        if (item.objectName === name) return item
        for (const child of item.children) {
            const found = find(child, name)
            if (found) return found
        }
        return null
    }
    function populate() {
        const samples = []
        for (let t = 0; t < 60; ++t) {
            const values = {}
            for (const [i,m] of desk.session.meters.entries()) {
                const wave = Math.sin(t / 5 + i) * .18 + Math.cos(t / 1.35 + i) * .13
                const scale = m.kind === "memory" ? .94 + wave * .15 : .73 + wave + (t > 28 && t < 38 ? .26 : 0)
                values[m.key] = m.value * scale
                for (const [name,value,unit] of m.facts) if (unit === "B/s") values[name] = scale * value
            }
            samples.push({at:60+t, time:Date.now() - (60-t)*1000, values})
        }
        desk.session.points = samples.concat(desk.session.points.slice(-1))
    }
    function prepare(name) {
        switch (name) {
        case "overview": populate(); break
        case "history": desk.inspect("cpu"); desk.session.trendSpan = 86400; break
        case "storage": desk.inspect("disk"); break
        case "network": desk.inspect("network"); desk.session.networkAppsEnabled = true; break
        case "apps": desk.go("tasks"); desk.session.change({expanded:"app:studio"}); break
        case "services": desk.session.change({mode:"services",expanded:""}); break
        case "startup": desk.session.change({mode:"startup"}); break
        case "insights": desk.go("insights"); break
        }
    }
    Timer {
        id: advance
        interval: 150
        running: true
        onTriggered: {
            if (desk.session.failed) return Qt.quit()
            if (!desk.session.meters.length || desk.session.waiting) return restart()
            gallery.prepare(gallery.pages[gallery.step])
            settle.start()
        }
    }
    Timer {
        id: settle
        interval: 180
        onTriggered: {
            if (desk.session.failed) return Qt.quit()
            if (desk.session.waiting || (desk.session.listing &&
                    (!desk.session.tasks || desk.session.revision !== desk.session.sentRevision))) return restart()
            if (gallery.pages[gallery.step] === "storage")
                gallery.find(desk, "storage-health-toggle-nvme0n1")?.clicked()
            capture.start()
        }
    }
    Timer {
        id: capture
        interval: 160
        onTriggered: {
            const destination = Quickshell.env("SYSTEMS_GALLERY") + "/" + gallery.pages[gallery.step] + ".png"
            desk.grabToImage(image => {
                if (!image.saveToFile(destination)) return Qt.quit()
                if (++gallery.step < gallery.pages.length) return advance.start()
                console.log("GALLERY_PASS")
                Qt.quit()
            })
        }
    }
}
