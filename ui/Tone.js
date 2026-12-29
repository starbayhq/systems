.pragma library

function linear(c) {
    return c <= .04045 ? c / 12.92 : Math.pow((c + .055) / 1.055, 2.4)
}

function luminance(color) {
    return .2126 * linear(color.r) + .7152 * linear(color.g) + .0722 * linear(color.b)
}

function contrast(a, b) {
    const x = luminance(a), y = luminance(b)
    return (Math.max(x, y) + .05) / (Math.min(x, y) + .05)
}

// Keep secondary values readable even with an inverted menu selection.
function selection(ink, background, candidate) {
    if (contrast(ink, Qt.tint(background, candidate)) >= 4.5) return candidate
    for (const alpha of [.08, .04, .02]) {
        const fill = Qt.alpha(ink, alpha)
        if (contrast(ink, Qt.tint(background, fill)) >= 4.5) return fill
    }
    return Qt.alpha(ink, 0)
}

// Applying opacity after choosing a text colour can undo its contrast.
// Blend first, then restore only as much ink as the surface needs.
function secondary(ink, background, opacity = .8) {
    return accent(ink, background, Qt.tint(background, Qt.alpha(ink, opacity)))
}

// Prefer the theme's accent. If it is too faint, borrow just enough of
// the text colour to keep small readings legible on the popup surface.
function accent(ink, background, candidate) {
    if (contrast(candidate, background) >= 4.5) return candidate
    for (let i = 1; i <= 8; i++) {
        const t = i / 8
        const mix = Qt.rgba(candidate.r * (1 - t) + ink.r * t,
                            candidate.g * (1 - t) + ink.g * t,
                            candidate.b * (1 - t) + ink.b * t, 1)
        if (contrast(mix, background) >= 4.5) return mix
    }
    return ink
}
