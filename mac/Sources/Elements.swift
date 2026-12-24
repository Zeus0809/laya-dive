import AppKit
import ScreenCaptureKit
import Vision

struct Element {
    let id: Int, label: String, role: String
    let ax: AXUIElement?
    let frame: CGRect // screen points, origin top left
    let pid: pid_t
    var state = "" // whether a box is ticked, where a slider is
}

/// Reads the controls of the front window from the accessibility tree, and by OCR where an app has none.
enum Elements {
    static var last: [Int: Element] = [:]
    private static var numbers: [Int: Element] = [:]
    private static let lock = NSLock()

    static func attr(_ e: AXUIElement, _ name: String) -> AnyObject? {
        var v: AnyObject?
        return AXUIElementCopyAttributeValue(e, name as CFString, &v) == .success ? v : nil
    }

    static func element(_ e: AXUIElement, _ name: String) -> AXUIElement? {
        guard let v = attr(e, name), CFGetTypeID(v) == AXUIElementGetTypeID() else { return nil }
        return (v as! AXUIElement)
    }

    static func frame(_ position: AnyObject?, _ size: AnyObject?) -> CGRect? {
        guard let position, let size, CFGetTypeID(position) == AXValueGetTypeID(), CFGetTypeID(size) == AXValueGetTypeID() else { return nil }
        var p = CGPoint.zero, s = CGSize.zero
        guard AXValueGetValue(position as! AXValue, .cgPoint, &p), AXValueGetValue(size as! AXValue, .cgSize, &s) else { return nil }
        return CGRect(origin: p, size: s)
    }

    /// The app the user is working in. Our own panels never count.
    static func front() throws -> NSRunningApplication {
        guard let app = NSWorkspace.shared.frontmostApplication, app.processIdentifier != getpid() else { throw Fail("No app is in front") }
        return app
    }

    static func window(of app: NSRunningApplication) -> AXUIElement? {
        let ax = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(ax, 1.0)
        return element(ax, kAXFocusedWindowAttribute) ?? element(ax, kAXMainWindowAttribute) ?? (attr(ax, kAXWindowsAttribute) as? [AXUIElement])?.first
    }

    private static let chromium: Set<String> = ["com.google.Chrome", "com.google.Chrome.beta", "com.brave.Browser", "com.microsoft.edgemac", "company.thebrowser.Browser", "com.vivaldi.Vivaldi", "org.chromium.Chromium"]
    private static var awake: Set<pid_t> = []

    /// Chrome and Electron apps only build their tree once something asks for it. True the first time.
    @discardableResult
    static func wake(_ app: NSRunningApplication) -> Bool {
        let ax = AXUIElementCreateApplication(app.processIdentifier)
        if chromium.contains(app.bundleIdentifier ?? "") { AXUIElementSetAttributeValue(ax, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue) }
        else { AXUIElementSetAttributeValue(ax, "AXManualAccessibility" as CFString, kCFBooleanTrue) }
        lock.lock(); defer { lock.unlock() }
        return awake.insert(app.processIdentifier).inserted && chromium.contains(app.bundleIdentifier ?? "")
    }

    /// Is there something that scrolls at this point: a page, a list, a text?
    static func scrolls(at p: CGPoint, in app: pid_t) -> Bool {
        var hit: AXUIElement?
        guard AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(p.x), Float(p.y), &hit) == .success else { return false }
        var owner: pid_t = 0
        guard let first = hit, AXUIElementGetPid(first, &owner) == .success, owner == app else { return false }
        for _ in 0 ..< 40 {
            guard let e = hit else { return false }
            if let role = attr(e, kAXRoleAttribute) as? String, role == "AXWebArea" || role == "AXScrollArea" { return true }
            guard let up = attr(e, kAXParentAttribute), CFGetTypeID(up) == AXUIElementGetTypeID() else { return false }
            hit = (up as! AXUIElement)
        }
        return false
    }

    // Checking that something happened. All of this is only ever compared with an earlier look, so contents are
    // reduced to a hash, seeded anew at each launch, before the core gets them.

    static func look(deep: Bool, fresh: Bool, marking: Bool, tabs counting: Bool) -> [String: Any] {
        guard let app = try? front() else { return ["app": ""] }
        let ax = AXUIElementCreateApplication(app.processIdentifier), w = window(of: app)
        var out: [String: Any] = ["app": app.bundleIdentifier ?? "", "windows": ((attr(ax, kAXWindowsAttribute) as? [AXUIElement]) ?? []).count]
        out["title"] = w.flatMap { attr($0, kAXTitleAttribute) as? String } ?? ""
        out["frame"] = w.flatMap { frame(attr($0, kAXPositionAttribute), attr($0, kAXSizeAttribute)) }.map { "\($0)" } ?? ""
        if let f = element(ax, kAXFocusedUIElementAttribute) {
            out["role"] = attr(f, kAXRoleAttribute) as? String ?? ""
            out["focus"] = "\(CFHash(f))"
            let hidden = attr(f, kAXSubroleAttribute) as? String == "AXSecureTextField"
            if !hidden, let v = attr(f, kAXValueAttribute) as? String { out["value"] = "\(v.hashValue)" }
        }
        if counting, let w { out["tabs"] = tabs(w) }
        if marking { out["moved"] = mark(app.processIdentifier) > 0 ? false : NSNull() } else { out["moved"] = moved() ?? NSNull() as Any }
        if deep {
            // A fresh look isn't kept: the ids handed out earlier must go on meaning the same controls.
            lock.lock(); let known = Array(last.values); lock.unlock()
            let all = (fresh ? (try? read(keep: false)) ?? [] : known).filter { $0.role != "menu" }.sorted { $0.id < $1.id }
            var h = Hasher()
            for e in all { h.combine(e.label); h.combine(e.role); h.combine(e.state); h.combine(Int(e.frame.minX)); h.combine(Int(e.frame.minY)) }
            out["deep"] = "\(all.count) \(h.finalize())"
        }
        return out
    }

    /// How many tabs the window has and which is in front: a new empty tab looks just like the empty tab before it.
    /// Empty when there is no tab bar to be found.
    static func tabs(_ window: AXUIElement) -> String {
        var queue = [window], head = 0
        let end = Date().addingTimeInterval(0.25)
        while head < queue.count, head < 900, Date() < end {
            let e = queue[head], role = attr(e, kAXRoleAttribute) as? String
            head += 1
            if role == "AXWebArea" { continue }
            let below = (attr(e, kAXChildrenAttribute) as? [AXUIElement]) ?? []
            if role == "AXTabGroup" {
                let all = below.filter { attr($0, kAXRoleAttribute) as? String == "AXRadioButton" }
                if !all.isEmpty { return "\(all.count) \(all.firstIndex { (attr($0, kAXValueAttribute) as? NSNumber)?.intValue == 1 } ?? -1)" }
            }
            queue += below.prefix(100)
        }
        return ""
    }

    private static var anchors: [(AXUIElement, String)] = []

    private static func place(_ e: AXUIElement) -> String? {
        if attr(e, kAXRoleAttribute) as? String == kAXScrollBarRole { return (attr(e, kAXValueAttribute) as? NSNumber).map { "\($0)" } }
        return frame(attr(e, kAXPositionAttribute), attr(e, kAXSizeAttribute)).map { "\($0)" }
    }

    /// Remembers a few things in the page or list under the pointer, and where they are, so that `moved` can tell
    /// whether they went anywhere. The same controls are looked at again: asking what is at a point gives a different
    /// answer from one time to the next even on a page that stands still.
    static func mark(_ app: pid_t) -> Int {
        var found: [(AXUIElement, String)] = []
        defer { lock.lock(); anchors = found; lock.unlock() }
        guard let front = try? front(), let w = window(of: front), let f = frame(attr(w, kAXPositionAttribute), attr(w, kAXSizeAttribute)) else { return 0 }
        let system = AXUIElementCreateSystemWide(), p = f.contains(Pointer.here) ? Pointer.here : CGPoint(x: f.midX, y: f.midY)
        func at(_ p: CGPoint) -> AXUIElement? {
            var hit: AXUIElement?, owner: pid_t = 0
            guard AXUIElementCopyElementAtPosition(system, Float(p.x), Float(p.y), &hit) == .success, let hit, AXUIElementGetPid(hit, &owner) == .success, owner == app else { return nil }
            return hit
        }
        func isArea(_ e: AXUIElement) -> Bool { ["AXWebArea", "AXScrollArea"].contains(attr(e, kAXRoleAttribute) as? String ?? "") }
        func add(_ e: AXUIElement) { if !isArea(e), !found.contains(where: { CFEqual($0.0, e) }), let at = place(e) { found.append((e, at)) } }
        var e = at(p), area: AXUIElement?
        for _ in 0 ..< 40 {
            guard let x = e else { break }
            if isArea(x) {
                if area == nil { area = x }
                for bar in [kAXVerticalScrollBarAttribute, kAXHorizontalScrollBarAttribute] { if let b = element(x, bar) { add(b) } }
                if attr(x, kAXRoleAttribute) as? String == "AXScrollArea" { break }
            }
            e = element(x, kAXParentAttribute)
        }
        guard let area, let box = frame(attr(area, kAXPositionAttribute), attr(area, kAXSizeAttribute))?.intersection(f), !box.isNull, box.width > 4 else { return found.count }
        for (x, y) in [(0.5, 0.25), (0.3, 0.45), (0.5, 0.6), (0.35, 0.75), (0.6, 0.9)] { if let e = at(CGPoint(x: box.minX + box.width * x, y: box.minY + box.height * y)) { add(e) } }
        // Between paragraphs there is only the page itself. Then whatever it holds will do.
        var level = [area]
        for _ in 0 ..< 8 where found.count < 3 {
            level = Array(level.flatMap { ((attr($0, kAXChildrenAttribute) as? [AXUIElement]) ?? []).prefix(12) }.prefix(24))
            for e in level.prefix(6) { add(e) }
        }
        return found.count
    }

    /// Did anything that was marked move or go away? Nil when nothing could be marked.
    static func moved() -> Bool? {
        lock.lock(); let all = anchors; lock.unlock()
        return all.isEmpty ? nil : all.contains { place($0.0) != $0.1 }
    }

    /// Runs `body` with the browser's assistive mode off: it animates window moves and gets them wrong.
    static func still(_ app: NSRunningApplication, _ body: () throws -> Void) rethrows {
        guard chromium.contains(app.bundleIdentifier ?? "") else { return try body() }
        let ax = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetAttributeValue(ax, "AXEnhancedUserInterface" as CFString, kCFBooleanFalse)
        defer { AXUIElementSetAttributeValue(ax, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue) }
        try body()
    }

    private static func waitForPage(_ window: AXUIElement) {
        let end = Date().addingTimeInterval(1.2)
        while Date() < end {
            var level = [window]
            for _ in 0 ..< 9 {
                if level.contains(where: { attr($0, kAXRoleAttribute) as? String == "AXWebArea" && !((attr($0, kAXChildrenAttribute) as? [AXUIElement]) ?? []).isEmpty }) { return }
                level = level.flatMap { (attr($0, kAXChildrenAttribute) as? [AXUIElement]) ?? [] }.prefix(60).map { $0 }
            }
            usleep(50000)
        }
    }

    private static let roles: [String: String] = [
        "AXButton": "button", "AXLink": "link", "AXCheckBox": "checkbox", "AXRadioButton": "tab", "AXPopUpButton": "menu", "AXMenuButton": "menu",
        "AXMenuItem": "menu item", "AXMenuBarItem": "menu", "AXTextField": "field", "AXTextArea": "field", "AXComboBox": "field", "AXSearchField": "field",
        "AXTab": "tab", "AXRow": "row", "AXCell": "row", "AXDisclosureTriangle": "button", "AXSwitch": "switch", "AXStaticText": "text", "AXHeading": "text",
        "AXImage": "image", "AXSlider": "slider",
    ]
    private static let wanted = [kAXRoleAttribute, kAXTitleAttribute, kAXDescriptionAttribute, kAXValueAttribute, kAXPositionAttribute, kAXSizeAttribute,
                                 kAXChildrenAttribute, "AXPlaceholderValue", kAXHelpAttribute, kAXSubroleAttribute, "AXVisibleChildren"] as CFArray

    static func read(limit: Int = 350, budget: TimeInterval = 0.9, unnamed: Bool = false, keep: Bool = true) throws -> [Element] {
        let app = try front()
        let ax = AXUIElementCreateApplication(app.processIdentifier)
        guard let window = window(of: app) else { throw Fail("\(app.localizedName ?? "This app") has no window open") }
        if wake(app) { waitForPage(window) }
        let bounds = frame(attr(window, kAXPositionAttribute), attr(window, kAXSizeAttribute)) ?? .infinite
        var out: [Element] = [], below: [Element] = [], queue: [(AXUIElement, Int)] = [(window, 0)], head = 0
        let end = Date().addingTimeInterval(budget)
        if let menuBar = element(ax, kAXMenuBarAttribute) {
            for item in (attr(menuBar, kAXChildrenAttribute) as? [AXUIElement] ?? []).dropFirst() { queue.append((item, 99)) }
        }
        for m in openMenus(ax) { queue.insert((m, 0), at: 0) }
        while head < queue.count, out.count < limit, Date() < end {
            let (e, depth) = queue[head]
            head += 1
            var raw: CFArray?
            guard AXUIElementCopyMultipleAttributeValues(e, wanted, AXCopyMultipleAttributeOptions(), &raw) == .success, let v = raw as? [AnyObject], v.count == 11 else { continue }
            let role = v[0] as? String ?? ""
            let box = frame(v[4], v[5]) ?? .zero
            let isMenuBar = depth == 99
            let visible = isMenuBar || (role == "AXMenuItem" && box.width > 2) || (box.width > 2 && box.height > 2 && box.intersects(bounds))
            // Links and buttons further down the page count too, but only after everything in view.
            let offscreen = !visible && box.width > 2 && box.height > 2 && (role == "AXLink" || role == "AXButton") && below.count < 120
            if let kind = roles[role], visible || offscreen, v[9] as? String != "AXSecureTextField" {
                // A field's contents are private and long; its name is what someone would say.
                let text = kind == "field" ? [v[1], v[2], v[7], v[8]] : [v[1], v[2], v[3], v[8]]
                var label = text.lazy.compactMap { $0 as? String }.first { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty } ?? ""
                if label.isEmpty, kind == "button" || kind == "link" || kind == "row" || kind == "tab" { label = inner(v[6] as? [AXUIElement] ?? [], 3) }
                label = label.split(whereSeparator: \.isWhitespace).joined(separator: " ")
                if label.isEmpty, unnamed { label = kind }
                if !label.isEmpty, label.count <= 160 {
                    let found = Element(id: 1000 + head, label: label, role: kind, ax: e, frame: box, pid: app.processIdentifier,
                                        state: ["checkbox", "tab", "switch", "slider"].contains(kind) ? "\((v[3] as? NSNumber)?.doubleValue ?? 0)" : "")
                    if visible { out.append(found) } else { below.append(found) }
                }
            }
            if !isMenuBar, depth < 60, role != "AXMenuItem" {
                let next = (v[10] as? [AXUIElement]) ?? (v[6] as? [AXUIElement]) ?? []
                for child in next.prefix(400) { queue.append((child, depth + 1)) }
            }
        }
        if out.filter({ $0.role != "menu" && !["close button", "minimize button", "zoom button"].contains($0.label.lowercased()) }).count < 4 {
            out += ocr(bounds, app.processIdentifier, from: 0)
        }
        out += below
        if keep { lock.lock(); last = Dictionary(uniqueKeysWithValues: out.map { ($0.id, $0) }); lock.unlock() }
        return out
    }

    /// Menus that are open right now: one from the menu bar, or a right-click menu.
    private static func openMenus(_ app: AXUIElement) -> [AXUIElement] {
        var out: [AXUIElement] = []
        if let bar = element(app, kAXMenuBarAttribute) {
            for item in (attr(bar, kAXChildrenAttribute) as? [AXUIElement]) ?? [] where attr(item, kAXSelectedAttribute) as? Bool == true { out += (attr(item, kAXChildrenAttribute) as? [AXUIElement]) ?? [] }
        }
        for c in (attr(app, kAXChildrenAttribute) as? [AXUIElement]) ?? [] where attr(c, kAXRoleAttribute) as? String == "AXMenu" { out.append(c) }
        // Finder and some others don't list a right-click menu anywhere, but it is there on screen.
        var hit: AXUIElement?
        if let p = Pointer.menuAt, AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(p.x + 14), Float(p.y + 14), &hit) == .success, var f = hit {
            for _ in 0 ..< 3 {
                if attr(f, kAXRoleAttribute) as? String == "AXMenu" { out.append(f); break }
                guard let up = element(f, kAXParentAttribute) else { break }
                f = up
            }
            if out.isEmpty { Pointer.menuAt = nil }
        }
        if out.isEmpty, var f = element(app, kAXFocusedUIElementAttribute) {
            if let m = element(f, "AXShownMenu") { out.append(m) }
            for _ in 0 ..< 3 {
                if attr(f, kAXRoleAttribute) as? String == "AXMenu" { out.append(f); break }
                guard let up = element(f, kAXParentAttribute) else { break }
                f = up
            }
        }
        return out
    }

    private static func inner(_ children: [AXUIElement], _ depth: Int) -> String {
        guard depth > 0 else { return "" }
        for c in children.prefix(6) {
            for a in [kAXTitleAttribute, kAXDescriptionAttribute, kAXValueAttribute] {
                if let s = attr(c, a) as? String, !s.isEmpty { return s }
            }
            let s = inner(attr(c, kAXChildrenAttribute) as? [AXUIElement] ?? [], depth - 1)
            if !s.isEmpty { return s }
        }
        return ""
    }

    static func get(_ id: Int) -> Element? { lock.lock(); defer { lock.unlock() }; return numbers[id] ?? last[id] }

    /// Text on screen, for windows without an accessibility tree. The picture stays in memory.
    private static func ocr(_ bounds: CGRect, _ pid: pid_t, from start: Int) -> [Element] {
        guard CGPreflightScreenCaptureAccess(), bounds.width > 20, bounds.width < 20000 else { return [] }
        let done = DispatchSemaphore(value: 0)
        var image: CGImage?, seen = bounds
        Task {
            defer { done.signal() }
            guard let content = try? await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true),
                  let display = content.displays.max(by: { a, b in
                      let x = a.frame.intersection(bounds), y = b.frame.intersection(bounds)
                      return (x.isNull ? 0 : x.width * x.height) < (y.isNull ? 0 : y.width * y.height)
                  }) else { return }
            // The display, showing only this app: its coordinates are the screen's, whatever the window reports.
            let mine = content.windows.filter { $0.owningApplication?.processID == pid }
            guard !mine.isEmpty else { return }
            seen = display.frame
            let c = SCStreamConfiguration()
            c.width = Int(seen.width * 2); c.height = Int(seen.height * 2); c.showsCursor = false
            image = try? await SCScreenshotManager.captureImage(contentFilter: SCContentFilter(display: display, including: mine), configuration: c)
        }
        guard done.wait(timeout: .now() + 2) == .success, let image else { return [] }
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = false
        try? VNImageRequestHandler(cgImage: image).perform([request])
        var n = start
        return (request.results ?? []).prefix(150).compactMap { r in
            guard let t = r.topCandidates(1).first, t.confidence > 0.3 else { return nil }
            let b = r.boundingBox
            n += 1
            return Element(id: n, label: t.string, role: "text", ax: nil,
                           frame: CGRect(x: seen.minX + b.minX * seen.width, y: seen.minY + (1 - b.maxY) * seen.height, width: b.width * seen.width, height: b.height * seen.height), pid: pid)
        }
    }

    static func press(_ e: Element) throws {
        try same(e)
        try Guard.input()
        try Guard.label(e.label)
        if let ax = e.ax {
            if e.role == "field" {
                AXUIElementSetAttributeValue(ax, kAXFocusedAttribute as CFString, kCFBooleanTrue)
                return
            }
            AXUIElementPerformAction(ax, "AXScrollToVisible" as CFString)
            var names: CFArray?
            AXUIElementCopyActionNames(ax, &names)
            // Web content often reports success for AXPress and does nothing, so only trust it for real controls.
            if e.role != "text", e.role != "image", e.role != "row", (names as? [String] ?? []).contains(kAXPressAction), AXUIElementPerformAction(ax, kAXPressAction as CFString) == .success { return }
        }
        let back = Pointer.here, p = try reach(e)
        for type in [CGEventType.leftMouseDown, .leftMouseUp] {
            CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap)
            usleep(20000)
        }
        CGWarpMouseCursorPosition(back)
    }

    private static func same(_ e: Element) throws {
        guard try front().processIdentifier == e.pid else { throw Fail("The window changed, so I didn't click") }
    }

    /// Where on a control to click: its middle, or for a row its name. The rest of a row is often
    /// empty space, and dragging from there selects instead of moving.
    static func point(_ e: Element) -> CGPoint {
        var r = e.ax.flatMap { frame(attr($0, kAXPositionAttribute), attr($0, kAXSizeAttribute)) } ?? e.frame
        if e.role == "row", let ax = e.ax, let t = text(ax, 4) { r = CGRect(x: t.minX, y: t.minY, width: min(t.width, 50), height: t.height) }
        return CGPoint(x: r.midX, y: r.midY)
    }

    private static func text(_ e: AXUIElement, _ depth: Int) -> CGRect? {
        for c in ((attr(e, kAXChildrenAttribute) as? [AXUIElement]) ?? []).prefix(8) {
            if ["AXTextField", "AXStaticText"].contains(attr(c, kAXRoleAttribute) as? String ?? ""), let f = frame(attr(c, kAXPositionAttribute), attr(c, kAXSizeAttribute)), f.width > 4 { return f }
            if depth > 0, let f = text(c, depth - 1) { return f }
        }
        return nil
    }

    /// The point to click for a control: scrolled into view, and with nothing in front of it.
    static func reach(_ e: Element) throws -> CGPoint {
        try same(e)
        if let ax = e.ax, e.role != "menu item" { AXUIElementPerformAction(ax, "AXScrollToVisible" as CFString) }
        let p = point(e)
        var hit: AXUIElement?, owner: pid_t = 0
        if AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(p.x), Float(p.y), &hit) == .success, let hit {
            AXUIElementGetPid(hit, &owner)
            if owner != e.pid { throw Fail("\(NSRunningApplication(processIdentifier: owner)?.localizedName ?? "Something") is covering that, so I didn't click") }
        }
        return p
    }

    /// The items of one menu in the menu bar, whether it is open or not.
    static func menu(_ name: String) throws -> [Element] {
        let app = try front(), ax = AXUIElementCreateApplication(app.processIdentifier)
        guard let bar = element(ax, kAXMenuBarAttribute),
              let head = (attr(bar, kAXChildrenAttribute) as? [AXUIElement] ?? []).dropFirst().first(where: { (attr($0, kAXTitleAttribute) as? String)?.caseInsensitiveCompare(name) == .orderedSame })
        else { throw Fail("There's no \(name) menu here") }
        var out: [Element] = []
        func walk(_ e: AXUIElement, _ depth: Int) {
            for c in (attr(e, kAXChildrenAttribute) as? [AXUIElement] ?? []).prefix(80) {
                if attr(c, kAXRoleAttribute) as? String == "AXMenuItem", let t = attr(c, kAXTitleAttribute) as? String, !t.isEmpty, attr(c, kAXEnabledAttribute) as? Bool != false {
                    out.append(Element(id: 500_000 + out.count, label: t, role: "menu item", ax: c, frame: .zero, pid: app.processIdentifier))
                }
                if depth > 0 { walk(c, depth - 1) }
            }
        }
        walk(head, 3)
        lock.lock(); for e in out { last[e.id] = e }; lock.unlock()
        return out
    }

    /// Everything that can be clicked or typed in, named or not, for numbering. The numbers keep working until the next set.
    static func numbered() throws -> [Element] {
        let all = try read(unnamed: true).filter { !["text", "image"].contains($0.role) && $0.frame.width > 2 }
        var taken: [CGRect] = [], out: [Element] = []
        for e in all where out.count < 200 {
            // A row and the link inside it share a corner; one number is enough.
            if taken.contains(where: { abs($0.minX - e.frame.minX) < 9 && abs($0.minY - e.frame.minY) < 9 }) { continue }
            taken.append(e.frame)
            out.append(Element(id: 1_000_000 + out.count, label: e.label, role: e.role, ax: e.ax, frame: e.frame, pid: e.pid))
        }
        lock.lock(); numbers = Dictionary(uniqueKeysWithValues: out.map { ($0.id, $0) }); lock.unlock()
        return out
    }

    /// Selects words in the field being edited, or puts the cursor before or after them.
    static func select(_ text: String, _ place: String) throws {
        let app = try front()
        try Guard.input()
        guard let f = element(AXUIElementCreateApplication(app.processIdentifier), kAXFocusedUIElementAttribute), attr(f, kAXSubroleAttribute) as? String != "AXSecureTextField",
              let value = attr(f, kAXValueAttribute) as? String else { throw Fail("Click into some text first") }
        let found = (value as NSString).range(of: text, options: [.caseInsensitive, .diacriticInsensitive])
        guard found.location != NSNotFound else { throw Fail("I can't find “\(text.prefix(60))” in this text") }
        var r = CFRange(location: place == "after" ? found.location + found.length : found.location, length: place == "select" ? found.length : 0)
        guard let v = AXValueCreate(.cfRange, &r), AXUIElementSetAttributeValue(f, kAXSelectedTextRangeAttribute as CFString, v) == .success else { throw Fail("This app doesn't let me select text") }
    }
}
