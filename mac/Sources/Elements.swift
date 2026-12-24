import AppKit
import ScreenCaptureKit
import Vision

struct Element {
    let id: Int, label: String, role: String
    let ax: AXUIElement?
    let frame: CGRect // screen points, origin top left
    let pid: pid_t
}

/// Reads the controls of the front window from the accessibility tree, and by OCR where an app has none.
enum Elements {
    static var last: [Int: Element] = [:]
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

    static func read(limit: Int = 350, budget: TimeInterval = 0.9) throws -> [Element] {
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
        while head < queue.count, out.count < limit, Date() < end {
            let (e, depth) = queue[head]
            head += 1
            var raw: CFArray?
            guard AXUIElementCopyMultipleAttributeValues(e, wanted, AXCopyMultipleAttributeOptions(), &raw) == .success, let v = raw as? [AnyObject], v.count == 11 else { continue }
            let role = v[0] as? String ?? ""
            let box = frame(v[4], v[5]) ?? .zero
            let isMenuBar = depth == 99
            let visible = isMenuBar || (box.width > 2 && box.height > 2 && box.intersects(bounds))
            // Links and buttons further down the page count too, but only after everything in view.
            let offscreen = !visible && box.width > 2 && box.height > 2 && (role == "AXLink" || role == "AXButton") && below.count < 120
            if let kind = roles[role], visible || offscreen, v[9] as? String != "AXSecureTextField" {
                // A field's contents are private and long; its name is what someone would say.
                let text = kind == "field" ? [v[1], v[2], v[7], v[8]] : [v[1], v[2], v[3], v[8]]
                var label = text.lazy.compactMap { $0 as? String }.first { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty } ?? ""
                if label.isEmpty, kind == "button" || kind == "link" || kind == "row" || kind == "tab" { label = inner(v[6] as? [AXUIElement] ?? [], 3) }
                label = label.split(whereSeparator: \.isWhitespace).joined(separator: " ")
                if !label.isEmpty, label.count <= 160 {
                    let found = Element(id: 1000 + head, label: label, role: kind, ax: e, frame: box, pid: app.processIdentifier)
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
        lock.lock(); last = Dictionary(uniqueKeysWithValues: out.map { ($0.id, $0) }); lock.unlock()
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

    static func get(_ id: Int) -> Element? { lock.lock(); defer { lock.unlock() }; return last[id] }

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
        guard try front().processIdentifier == e.pid else { throw Fail("The window changed, so I didn't click") }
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
        let now = e.ax.flatMap { frame(attr($0, kAXPositionAttribute), attr($0, kAXSizeAttribute)) } ?? e.frame
        try click(CGPoint(x: now.midX, y: now.midY), pid: e.pid)
    }

    private static func click(_ p: CGPoint, pid: pid_t) throws {
        var hit: AXUIElement?, owner: pid_t = 0
        if AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(p.x), Float(p.y), &hit) == .success, let hit {
            AXUIElementGetPid(hit, &owner)
            if owner != pid { throw Fail("Something is covering that, so I didn't click") }
        }
        let back = CGEvent(source: nil)?.location
        for type in [CGEventType.leftMouseDown, .leftMouseUp] {
            CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap)
            usleep(20000)
        }
        if let back { CGWarpMouseCursorPosition(back) }
    }
}
