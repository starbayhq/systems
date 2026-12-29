.pragma library
.import "Units.js" as Units

function fact(meter, label) {
    return meter?.facts?.find(pair => pair[0] === label)?.[1]
}

// A pinned speed must use the coverage of its own interval, even after
// the missing adapter or drive starts reporting again.
function speed(meter, field, point = null, spoken = null) {
    const partial = point ? Number.isFinite(point.partialRates?.[field]) : meter?.partialRates?.includes(field)
    const value = point ? point.values[field] ?? point.partialRates?.[field]
        : field === meter?.key ? meter?.value : fact(meter, field)
    if (!Number.isFinite(value)) return spoken ? spoken.t("noReading") : "—"
    return Units.total(Units.friendly(value, "B/s"), partial, spoken)
}

function label(meter, meters, words, compact = false) {
    if (!meter) return ""
    if (meter.kind === "gpu") {
        const cards = meters.filter(m => m.kind === "gpu")
        const index = cards.findIndex(m => m.key === meter.key)
        if (cards.length > 1 && index >= 0)
            return words.t(compact ? "gpu.compactNumber" : "gpu.number").arg(Units.number(index + 1, 0))
    }
    return words.t(meter.kind)
}

function gpuRole(meter, words) {
    if (meter.sleeping) return words.t("sleep")
    if (meter.displays === 0) return words.t("computer.noDisplay")
    if (meter.displays === 1) return words.t("computer.display")
    return meter.displays > 1 ? words.t("computer.displays").arg(Units.number(meter.displays, 0)) : ""
}

function startup(volume) {
    return !volume.home && !volume.root && ["/boot", "/efi", "/boot/efi"].includes(volume.path)
}

// The order of mounts is not a reliable indication of where files are saved.
function primaryVolume(volumes) {
    return volumes?.find(v => v.home) || volumes?.find(v => v.root)
        || volumes?.find(v => !startup(v) && !v.readOnly)
        || volumes?.find(v => !startup(v))
}

function volumeLabel(volume, words) {
    if (volume.home) return words.t(volume.root ? "volumeShared" : "volumeHome")
    if (volume.root) return words.t("volumeSystem")
    if (startup(volume)) return words.t("startupFiles")
    return volume.path?.split("/").pop().replace(/\s+/g, " ") || words.t("disk")
}

function driveName(device, devices, words, technical = false) {
    const model = device.model?.trim()
    if (!model) {
        const index = devices.findIndex(d => d.name === device.name)
        if (technical || index < 0) return device.name || words.t("disk")
        return words.t("storage.drive").arg(Units.number(index + 1, 0))
    }
    return technical || devices.some(d => d.name !== device.name && d.model?.trim() === model)
        ? model + " (" + device.name + ")" : model
}

function driveState(device, words) {
    if (device.state === "locked") return words.t("storage.locked")
    if (device.state === "unmounted") return words.t("storage.unmounted")
    return words.t("storage.unavailable")
}

function spaceFull(volume, words) {
    // A whole percent can round to 100 while gigabytes are still available.
    const percent = volume.percent
    const amount = percent >= 99.5 && volume.available > 0 ? ">" + Units.pretty(99, "%", 0)
        : percent > 0 && percent < 1 ? "<" + Units.pretty(1, "%", 0)
        : Units.pretty(percent, "%", 0)
    return words.t("spaceFull").arg(amount)
}

function value(meter, words, measuring, spoken = false) {
    if (!meter) return ""
    if (meter.sleeping) return words.t("sleep")
    if (meter.kind === "network" && meter.session?.started)
        return words.t("downloadBytes").arg(Units.friendly(meter.session.download, "B"))
    if (meter.kind === "disk") {
        const count = meter.devices?.length
        const main = primaryVolume(meter.volumes)
        if (count > 1 || (count && !Number.isFinite(main?.percent)))
            return words.tn("storage.count", count).arg(Units.number(count, 0))
        if (Number.isFinite(main?.percent)) return spaceFull(main, words)
    }
    if (!Number.isFinite(meter.value))
        return words.t(measuring && ["cpu", "disk", "network"].includes(meter.kind) ? "measure" : "noReading")
    if (["network", "disk"].includes(meter.kind)) return speed(meter, meter.key, null, spoken ? words : null)
    const amount = meter.value > 0 && meter.value < 1 ? "<1%" : Units.pretty(meter.value, "%", 0)
    return words.t(meter.kind === "memory" ? "inUse" : meter.kind === "battery" ? "batteryLeft" : "busyPercent").arg(amount)
}

function subtitle(meter, words, spoken = false) {
    if (!meter) return ""
    const field = label => fact(meter, label)
    switch (meter.kind) {
    case "gpu": return (meter.name || "").replace(/^(NVIDIA |AMD )/, "")
    case "cpu": return field("Temperature") != null
        ? words.t("cpuTemperature").arg(Units.pretty(field("Temperature"), "°C")) : words.t("cpuLoad")
    case "memory": return field("Available") == null ? words.t("noReading")
        : words.t("availableBytes").arg(Units.memory(field("Available")))
    case "network": return meter.session?.started
        ? words.t("since").arg(Qt.formatDateTime(new Date(meter.session.started * 1000), "d MMM hh:mm"))
            : words.t("networkSpeed").arg(speed(meter, "Download", null, spoken ? words : null))
    case "disk": {
        const main = primaryVolume(meter.volumes)
        if (!main) {
            const devices = meter.devices || []
            if (!devices.length) return words.t("writeRate").arg(speed(meter, "Write", null, spoken ? words : null))
            return devices.every(d => d.state === devices[0].state)
                ? driveState(devices[0], words) : words.t("storage.unavailable")
        }
        const label = main.home ? words.t("volumeHome") : volumeLabel(main, words)
        if (main.readOnly) return label + " · " + words.t("storage.readOnly")
        if (!Number.isFinite(main.available)) return words.t("storage.unavailable")
        const free = Units.friendly(main.available, "B")
        if (meter.devices?.length > 1 || meter.volumes.length > 1 || !main.total)
            return label + " · " + words.t("storage.free").arg(free)
        return words.t("spaceFree").arg(free).arg(Units.friendly(main.total, "B"))
    }
    case "battery": return field("Status") || ""
    default: return ""
    }
}
