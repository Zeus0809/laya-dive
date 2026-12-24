import AppKit

/// Everything a trackpad does: every kind of click, dragging, moving and hovering.
enum Pointer {
    private static var held = false
    private static var heldSince = Date.distantPast
    static var menuAt: CGPoint? // where the last right click was, until its menu is gone
    static let flags: [String: CGEventFlags] = ["cmd": .maskCommand, "shift": .maskShift, "alt": .maskAlternate, "ctrl": .maskControl, "fn": .maskSecondaryFn]

    static var here: CGPoint { CGEvent(source: nil)?.location ?? .zero }

    private static func post(_ type: CGEventType, _ p: CGPoint, _ button: CGMouseButton = .left, clicks: Int64 = 1, flags: CGEventFlags = []) {
        let e = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: p, mouseButton: button)
        e?.setIntegerValueField(.mouseEventClickState, value: clicks)
        e?.flags = flags
        e?.post(tap: .cghidEventTap)
    }

    /// Moves in small steps: apps notice a drag or a hover only when the pointer passes through.
    private static func glide(to p: CGPoint, dragging: Bool, steps: Int = 14) {
        let from = here
        for i in 1 ... steps {
            let t = CGFloat(i) / CGFloat(steps)
            post(dragging ? .leftMouseDragged : .mouseMoved, CGPoint(x: from.x + (p.x - from.x) * t, y: from.y + (p.y - from.y) * t))
            usleep(9000)
        }
    }

    private static func onScreen(_ p: CGPoint, sameOne: Bool = false) -> CGPoint {
        let top = NSScreen.screens.first?.frame.maxY ?? 0
        let all = NSScreen.screens.map { CGRect(x: $0.frame.minX, y: top - $0.frame.maxY, width: $0.frame.width, height: $0.frame.height) }
        if !sameOne, all.contains(where: { $0.contains(p) }) { return p }
        guard let s = all.first(where: { $0.contains(here) }) ?? all.first else { return p }
        return CGPoint(x: min(max(p.x, s.minX), s.maxX - 1), y: min(max(p.y, s.minY), s.maxY - 1)) // the last point, where a hidden Dock or menu bar appears
    }

    /// Where a control is now, scrolled into view and not hidden behind something else.
    private static func spot(_ id: Int) throws -> CGPoint {
        guard let e = Elements.get(id) else { throw Fail("That control is gone") }
        return try Elements.reach(e)
    }

    static func act(_ action: String, _ id: Int?, _ mods: [String]) throws {
        if action == "up" { return try release() }
        let p = try id.map(spot) ?? here
        if action == "hover" { glide(to: p, dragging: held); return }
        let f = CGEventFlags(try mods.map { m in guard let x = flags[m] else { throw Fail("Unknown key \(m)") }; return x })
        try Guard.click(p, known: id.flatMap { Elements.get($0)?.label } ?? "")
        if held { try release() }
        if id == nil, hypot(here.x - p.x, here.y - p.y) > 2 { post(.mouseMoved, p) } // a question may have moved the hand
        switch action {
        case "click", "double", "triple":
            for n in 1 ... Int64(["click": 1, "double": 2, "triple": 3][action]!) {
                post(.leftMouseDown, p, clicks: n, flags: f); usleep(15000)
                post(.leftMouseUp, p, clicks: n, flags: f); usleep(25000)
            }
        case "right": menuAt = p; post(.rightMouseDown, p, .right, flags: f); usleep(20000); post(.rightMouseUp, p, .right, flags: f)
        case "middle": post(.otherMouseDown, p, .center, flags: f); usleep(20000); post(.otherMouseUp, p, .center, flags: f)
        case "hold": post(.leftMouseDown, p, flags: f); usleep(900_000); post(.leftMouseUp, p, flags: f)
        case "down":
            post(.leftMouseDown, p, flags: f)
            held = true
            let since = Date()
            heldSince = since
            // Never leave the button stuck down.
            DispatchQueue.global().asyncAfter(deadline: .now() + 60) { if held, heldSince == since { letGoSafely() } }
        default: throw Fail("Unknown click")
        }
    }

    private static func release() throws {
        guard held else { throw Fail("I'm not holding anything") }
        let p = here
        do { try Guard.drop(p) } catch { letGoSafely(); throw error }
        if hypot(here.x - p.x, here.y - p.y) > 2 { post(.leftMouseDragged, p) } // a click on Yes moved the pointer
        held = false
        usleep(120_000)
        post(.leftMouseUp, here)
    }

    /// Escape first, so what was being dragged goes back where it came from.
    private static func letGoSafely() {
        held = false
        Keys.press(53, [])
        usleep(120_000)
        post(.leftMouseUp, here)
    }

    /// Points in an inch of the display the pointer is on, from the size the display reports.
    static var perInch: Double {
        var id = CGMainDisplayID(), n: UInt32 = 0
        CGGetDisplaysWithPoint(here, 1, &id, &n)
        let mm = CGDisplayScreenSize(id), b = CGDisplayBounds(id)
        // The long side, whichever way the display is turned. Not the short one: beside a notch some of it can go unused.
        let long = max(mm.width, mm.height) / 25.4
        return long > 3 ? max(b.width, b.height) / long : 110
    }

    /// Returns how far it really went: the edge of the screen may be in the way.
    static func move(_ x: Double, _ y: Double, toEdge: Bool = false) -> CGPoint {
        let p = here
        glide(to: onScreen(CGPoint(x: p.x + x, y: p.y + y), sameOne: toEdge), dragging: held)
        usleep(15000)
        return CGPoint(x: here.x - p.x, y: here.y - p.y)
    }

    static func place(_ p: CGPoint) { glide(to: onScreen(p), dragging: held) }

    static func drag(from: Int?, to: Int?, _ x: Double, _ y: Double, toEdge: Bool = false) throws {
        let start = try from.map(spot) ?? here
        var end = CGPoint(x: start.x + x, y: start.y + y)
        if let to {
            guard let e = Elements.get(to) else { throw Fail("That control is gone") }
            end = Elements.point(e)
        }
        end = onScreen(end, sameOne: toEdge)
        try Guard.drop(end)
        try Guard.click(start)
        if held { try release() }
        post(.mouseMoved, start); usleep(40000)
        post(.leftMouseDown, start); usleep(150_000)
        glide(to: end, dragging: true, steps: 28)
        usleep(200_000)
        post(.leftMouseUp, here)
    }
}

/// Numbers on every control, or a grid over the whole screen, so anything can be named by voice.
final class Overlay: NSView {
    static let shared = Overlay()
    private var panel: NSPanel?
    private var tags: [(String, CGRect)] = [], cells = false, area = CGRect.zero // screen points, origin top left
    override var isFlipped: Bool { true }

    private static var top: CGFloat { NSScreen.screens.first?.frame.maxY ?? 0 }
    private static func flip(_ r: CGRect) -> CGRect { CGRect(x: r.minX, y: top - r.maxY, width: r.width, height: r.height) }

    var visible: Bool { DispatchQueue.main.sync { panel?.isVisible ?? false } }

    /// Out of the way before a click, so what is hit is the app and not the labels.
    func hide() {
        let was = DispatchQueue.main.sync { () -> Bool in let v = panel?.isVisible ?? false; panel?.orderOut(nil); return v }
        if was { usleep(40000) }
    }

    func numbers(_ items: [Element]) {
        DispatchQueue.main.sync {
            cells = false
            tags = items.enumerated().map { ("\($0 + 1)", $1.frame) }
            let middle = items.first.map { CGPoint(x: $0.frame.midX, y: $0.frame.midY) } ?? Pointer.here
            show(on: NSScreen.screens.first { Self.flip($0.frame).contains(middle) } ?? NSScreen.main)
        }
    }

    /// Without a cell the grid covers the screen; with one it closes in on that cell and points at its middle.
    func grid(_ cell: Int?) throws {
        let target: CGPoint = try DispatchQueue.main.sync {
            if let cell {
                guard cells, panel?.isVisible == true, (1 ... 9).contains(cell) else { throw Fail("Say “show grid” first, then a number from 1 to 9") }
                let w = area.width / 3, h = area.height / 3
                area = CGRect(x: area.minX + CGFloat((cell - 1) % 3) * w, y: area.minY + CGFloat((cell - 1) / 3) * h, width: w, height: h)
            } else {
                let screen = NSScreen.screens.first { Self.flip($0.frame).contains(Pointer.here) } ?? NSScreen.main
                area = Self.flip(screen?.frame ?? .zero)
            }
            cells = true
            show(on: NSScreen.screens.first { Self.flip($0.frame).contains(CGPoint(x: area.midX, y: area.midY)) } ?? NSScreen.main)
            return CGPoint(x: area.midX, y: area.midY)
        }
        if cell != nil { Pointer.place(target) }
    }

    private func show(on screen: NSScreen?) {
        guard let screen else { return }
        let p = panel ?? NSPanel(contentRect: screen.frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel = p
        p.level = .popUpMenu
        p.isOpaque = false
        p.backgroundColor = .clear
        p.ignoresMouseEvents = true
        p.hasShadow = false
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        p.contentView = self
        p.setFrame(screen.frame, display: false)
        needsDisplay = true
        p.orderFrontRegardless()
    }

    override func draw(_: NSRect) {
        guard let screen = panel?.frame else { return }
        let origin = Self.flip(screen).origin
        func tag(_ s: String, _ at: CGPoint, _ size: CGFloat, centered: Bool) {
            let t = NSAttributedString(string: s, attributes: [.font: NSFont.monospacedDigitSystemFont(ofSize: size, weight: .bold), .foregroundColor: NSColor.black])
            let b = t.size()
            var r = CGRect(x: at.x, y: at.y, width: b.width + size * 0.6, height: b.height + 1)
            if centered { r.origin = CGPoint(x: at.x - r.width / 2, y: at.y - r.height / 2) }
            NSColor.systemYellow.withAlphaComponent(0.93).setFill()
            NSBezierPath(roundedRect: r, xRadius: size * 0.3, yRadius: size * 0.3).fill()
            t.draw(at: CGPoint(x: r.minX + size * 0.3, y: r.minY))
        }
        if cells {
            let a = area.offsetBy(dx: -origin.x, dy: -origin.y), w = a.width / 3, h = a.height / 3
            NSColor.systemYellow.withAlphaComponent(0.9).setStroke()
            for i in 0 ... 3 {
                let line = NSBezierPath()
                line.lineWidth = 1.5
                line.move(to: CGPoint(x: a.minX + CGFloat(i) * w, y: a.minY)); line.line(to: CGPoint(x: a.minX + CGFloat(i) * w, y: a.maxY))
                line.move(to: CGPoint(x: a.minX, y: a.minY + CGFloat(i) * h)); line.line(to: CGPoint(x: a.maxX, y: a.minY + CGFloat(i) * h))
                line.stroke()
            }
            // In the corner of each cell, so the numbers don't cover what you are aiming at.
            for n in 0 ..< 9 { tag("\(n + 1)", CGPoint(x: a.minX + CGFloat(n % 3) * w + 2, y: a.minY + CGFloat(n / 3) * h + 2), max(8, min(20, h / 4)), centered: false) }
        } else {
            for (s, f) in tags { tag(s, CGPoint(x: f.minX - origin.x, y: f.minY - origin.y), 11, centered: false) }
        }
    }
}
