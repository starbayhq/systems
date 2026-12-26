.pragma library
.import qs.Commons 1.0 as C

function number(n, digits) {
    return C.I18n.formatNumber(n, digits)
}

function pretty(value, unit, digits = 1) {
    if (typeof value === "string") return value
    if (!Number.isFinite(value)) return "—"
    if (unit === "B" || unit === "B/s") {
        const step = Math.min(5, Math.floor(Math.log2(Math.max(1, value)) / 10))
        const scaled = value / Math.pow(1024, step)
        const magnitude = ["B","KiB","MiB","GiB","TiB","PiB"][step]
        return number(scaled, step && scaled < 100 ? digits : 0) + " " + magnitude + (unit === "B" ? "" : "/s")
    }
    if (unit === "s") {
        const whole = n => number(Math.floor(n), 0)
        if (value >= 86400) return whole(value / 86400) + "d " + whole(value % 86400 / 3600) + "h"
        if (value >= 3600) return whole(value / 3600) + "h " + whole(value % 3600 / 60) + "m"
        if (value >= 60) return whole(value / 60) + "m" + (value % 60 >= 1 ? " " + whole(value % 60) + "s" : "")
        return whole(value) + "s"
    }
    if (unit === "%") {
        if (value > 0 && value < 0.01) return "<" + number(0.01, 2) + "%"
        return number(value, value > 0 && value < 1 ? 2 : digits) + "%"
    }
    return number(value, Number.isInteger(value) ? 0 : digits) + (unit ? " " + unit : "")
}

function suffix(kind) {
    return (kind === "network" || kind === "disk") ? "B/s" : "%"
}

// Use the same binary scale for physical, shared and graphics memory.
// Drop an unnecessary decimal on exact capacities such as 16 GiB.
function memory(bytes) {
    if (!Number.isFinite(bytes) || bytes < 0) return "—"
    const scale = Math.min(5, Math.floor(Math.log2(Math.max(1, bytes)) / 10))
    return pretty(bytes, "B", bytes % Math.pow(1024, scale) === 0 ? 0 : 1)
}

function reading(meter, strings) {
    if (meter?.sleeping) return strings.t("sleep")
    return pretty(meter?.value, suffix(meter?.kind))
}

// Storage and transfer rates use decimal units in every view.
function friendly(value, unit, digits = 1) {
    if ((unit !== "B" && unit !== "B/s") || !Number.isFinite(value))
        return pretty(value, unit, digits)
    const units = ["B", "KB", "MB", "GB", "TB", "PB"]
    let scale = 0
    while (value >= 1000 && scale + 1 < units.length) {
        value /= 1000
        scale++
    }
    return number(value, scale && value < 100 ? digits : 0) + " " + units[scale] + (unit === "B" ? "" : "/s")
}
