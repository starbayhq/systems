.pragma library
.import qs.Commons 1.0 as C

function number(n, digits) {
    return C.I18n.formatNumber(n, digits)
}

// Screen readers may skip punctuation. Expand both the dash and asterisk
// when a caller requests a spoken label.
function total(text, partial, strings = null, measured = 0, members = 0) {
    if (strings && text === "—") return strings.t("noReading")
    if (!partial) return text
    if (strings && measured > 0 && measured < members)
        return strings.t("work.partialMeasured").arg(text).arg(number(measured, 0)).arg(number(members, 0))
    return strings ? strings.t("work.partialTotal").arg(text) : text + "*"
}

function coverage(row, strings) {
    if (!row || !(row.members > 1)) return ""
    const parts = []
    for (const field of ["cpu", "memory", "io"]) {
        const n = row[field + "Measured"]
        if (n > 0 && n < row.members)
            parts.push(strings.t("work." + (field === "io" ? "disk" : field))
                + " " + number(n, 0) + "/" + number(row.members, 0))
    }
    return parts.join(" · ")
}

function coverageNote(row, strings) {
    const counts = coverage(row, strings)
    return counts ? strings.t("work.measured").arg(counts) : strings.t("work.partialNote")
}

function pretty(value, unit, digits = 1) {
    if (typeof value === "string") return value
    if (!Number.isFinite(value)) return "—"
    if (unit === "B") return memory(value)
    if (unit === "B/s") return friendly(value, unit, digits)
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

const binary = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"]
const decimal = ["B", "KB", "MB", "GB", "TB", "PB"]

function scaledBytes(value, base, digits, minimum = false) {
    const units = base === 1024 ? binary : decimal
    // Above 100 we display whole units. Promote at the rounding boundary
    // so 999.9 KB doesn't turn into 1000 KB. A minimum must never round up.
    const threshold = minimum ? base : base - .5
    let scale = 0
    while (value >= threshold && scale < units.length - 1) {
        value /= base
        ++scale
    }
    const precision = scale && value < 100 && !(base === 1024 && Number.isInteger(value)) ? digits : 0
    if (minimum) {
        const factor = 10 ** precision
        value = Math.floor(value * factor) / factor
    }
    return number(value, precision) + " " + units[scale]
}

// Physical, shared and graphics memory all use binary units.
function memory(bytes, minimum = false) {
    if (!Number.isFinite(bytes) || bytes < 0) return "—"
    return scaledBytes(bytes, 1024, 1, minimum)
}

function reading(meter, strings) {
    if (meter?.sleeping) return strings.t("sleep")
    return pretty(meter?.value, suffix(meter?.kind))
}

// Storage and transfer rates use decimal units in every view.
function friendly(value, unit, digits = 1) {
    if (unit !== "B" && unit !== "B/s") return pretty(value, unit, digits)
    if (!Number.isFinite(value) || value < 0) return "—"
    if (unit === "B/s" && value > 0 && value < 1) return "<" + number(1, 0) + " B/s"
    return scaledBytes(value, 1000, digits) + (unit === "B/s" ? "/s" : "")
}
