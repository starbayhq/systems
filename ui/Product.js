.pragma library

const release = "0.2.0"
const desktopId = "starbay.systems"

// Use the running helper's path. Quickshell rewrites QML URLs, and a
// window can outlive the launcher that opened it.
function version(words, entry = Qt.resolvedUrl("../monitor.py")) {
    const match = String(entry).match(/\/build-([\d.]+)-([0-9a-f]{16})(?:-(?:[0-9a-f]{16}|[0-9a-f]{12}))?\/monitor\.py$/)
    return match && match[1] === release
        ? words.t("version.build").arg(release).arg(match[2].slice(0, 8)) : release
}
