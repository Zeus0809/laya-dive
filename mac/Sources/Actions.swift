import AppKit
import CoreAudio
import AudioToolbox

/// Carries out the calls in core/layadive/host.py. Arguments are checked here again: the core is
/// treated as a caller to be verified, not trusted.
final class Actions {
    var confirm: (String) -> Bool = { _ in false } { didSet { Guard.ask = confirm } }
    private var apps: [String: URL] = [:]
    private let editors = ["Visual Studio Code", "Cursor", "Xcode", "IntelliJ IDEA", "Zed", "Sublime Text"]

    func perform(_ call: String, _ a: [String: Any]) throws -> Any {
        func string(_ k: String) throws -> String {
            guard let s = a[k] as? String, !s.isEmpty else { throw Fail("Missing \(k)") }
            return s
        }
        if Guard.locked, !["list_apps", "vault_get", "vault_set"].contains(call) { throw Fail("The Mac is locked") }
        switch call {
        case "list_apps": return listApps()
        case "frontmost":
            let app = try Elements.front()
            let title = Elements.window(of: app).flatMap { Elements.attr($0, kAXTitleAttribute) as? String } ?? ""
            return ["name": app.localizedName ?? "", "id": app.bundleIdentifier ?? "", "title": title]
        case "open_app": try openApp(string("id"))
        case "quit_app": try quitApp(string("id"))
        case "open_path": try openPath(string("path"), a["app"] as? String)
        case "open_url":
            guard let u = URL(string: try string("url")), ["http", "https"].contains(u.scheme?.lowercased()), u.host != nil, u.user == nil else { throw Fail("I only open web pages") }
            guard NSWorkspace.shared.open(u) else { throw Fail("The browser didn't open") }
            if let browser = NSWorkspace.shared.urlForApplication(toOpen: u).flatMap({ Bundle(url: $0)?.bundleIdentifier }) { waitForFront(browser) }
        case "window": try window(string("action"))
        case "system": try system(string("action"), a["value"] as? Int)
        case "media":
            guard let key = ["playpause": 16, "next": 17, "previous": 18][try string("action")] else { throw Fail("Unknown media action") }
            Keys.special(Int32(key))
        case "shortcut": try Keys.shortcut(string("name"), times: a["times"] as? Int ?? 1)
        case "keys":
            guard let k = a["keys"] as? [String] else { throw Fail("Missing keys") }
            try Keys.combo(k, times: a["times"] as? Int ?? 1)
        case "scroll": return ["marked": try scroll(string("direction"), a["amount"] as? Double ?? 1)]
        case "pointer":
            Overlay.shared.hide()
            try Pointer.act(string("action"), a["id"] as? Int, a["mods"] as? [String] ?? [])
        case "move":
            if let to = a["place"] as? String { try place(to) } else {
                let k = a["unit"] as? String == "in" ? Pointer.perInch : 1
                let went = Pointer.move((a["x"] as? Double ?? 0) * k, (a["y"] as? Double ?? 0) * k, toEdge: a["edge"] as? Bool ?? false)
                return ["x": went.x / k, "y": went.y / k]
            }
        case "drag":
            Overlay.shared.hide()
            let k = a["unit"] as? String == "in" ? Pointer.perInch : 1
            try Pointer.drag(from: a["source"] as? Int, to: a["target"] as? Int, (a["x"] as? Double ?? 0) * k, (a["y"] as? Double ?? 0) * k, toEdge: a["edge"] as? Bool ?? false)
        case "overlay":
            switch try string("show") {
            case "numbers":
                Overlay.shared.hide()
                let all = try Elements.numbered()
                Overlay.shared.numbers(all)
                return all.map { ["id": $0.id, "label": $0.label, "role": $0.role] }
            case "grid": try Overlay.shared.grid(a["cell"] as? Int)
            default: Overlay.shared.hide()
            }
        case "look":
            var seen = Elements.look(deep: a["deep"] as? Bool ?? false, fresh: a["fresh"] as? Bool ?? true, marking: a["mark"] as? Bool ?? false, tabs: a["tabs"] as? Bool ?? false)
            if let id = a["id"] as? String { seen["running"] = !NSRunningApplication.runningApplications(withBundleIdentifier: id).isEmpty }
            return seen
        case "menu": return try Elements.menu(string("name")).map { ["id": $0.id, "label": $0.label, "role": $0.role] }
        case "select_text": try Elements.select(string("text"), a["place"] as? String ?? "select")
        case "type_text": try Keys.type(string("text"))
        case "elements": return try Elements.read().map { ["id": $0.id, "label": $0.label, "role": $0.role] }
        case "press":
            guard let id = a["id"] as? Int, let e = Elements.get(id) else { throw Fail("That control is gone") }
            Overlay.shared.hide()
            try Elements.press(e)
        case "confirm": return confirm(String(try string("text").prefix(1500)))
        case "vault_get": return try Vault.get(string("name")) ?? NSNull()
        case "vault_set": try Vault.set(string("name"), string("text"))
        default: throw Fail("That isn't something I'm allowed to do")
        }
        return true
    }

    // Apps

    private func listApps() -> [[String: Any]] {
        let fm = FileManager.default
        var found: [String: (String, URL)] = [:]
        let dirs = ["/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities", fm.homeDirectoryForCurrentUser.path + "/Applications"]
        var urls = dirs.flatMap { d in ((try? fm.contentsOfDirectory(atPath: d)) ?? []).filter { $0.hasSuffix(".app") }.map { URL(fileURLWithPath: d).appendingPathComponent($0) } }
        urls.append(URL(fileURLWithPath: "/System/Library/CoreServices/Finder.app"))
        for u in urls {
            guard let id = Bundle(url: u)?.bundleIdentifier, id != Bundle.main.bundleIdentifier, found[id] == nil else { continue }
            found[id] = (fm.displayName(atPath: u.path).replacingOccurrences(of: ".app", with: ""), u)
        }
        let running = Set(NSWorkspace.shared.runningApplications.compactMap(\.bundleIdentifier))
        DispatchQueue.main.sync { apps = found.mapValues(\.1) }
        let link = URL(string: "https://example.com")!, id = { (u: URL) in Bundle(url: u)?.bundleIdentifier }
        let browsers = Set(NSWorkspace.shared.urlsForApplications(toOpen: link).compactMap(id)), usual = NSWorkspace.shared.urlForApplication(toOpen: link).flatMap(id)
        return found.map { ["id": $0.key, "name": $0.value.0, "running": running.contains($0.key), "browser": $0.key == usual ? "default" : browsers.contains($0.key) ? "yes" : ""] }.sorted { ($0["name"] as! String) < ($1["name"] as! String) }
    }

    private func openApp(_ id: String) throws {
        guard let url = DispatchQueue.main.sync(execute: { apps[id] }) else { throw Fail("That app isn't installed") }
        try open(url, [])
        waitForFront(id)
    }

    private func open(_ app: URL, _ files: [URL]) throws {
        let config = NSWorkspace.OpenConfiguration()
        config.activates = true
        let done = DispatchSemaphore(value: 0)
        var problem: Error?
        let finish: (NSRunningApplication?, Error?) -> Void = { _, e in problem = e; done.signal() }
        if files.isEmpty { NSWorkspace.shared.openApplication(at: app, configuration: config, completionHandler: finish) }
        else { NSWorkspace.shared.open(files, withApplicationAt: app, configuration: config, completionHandler: finish) }
        if done.wait(timeout: .now() + 8) == .timedOut { throw Fail("It's taking a while to open") }
        if problem != nil { throw Fail("macOS couldn't open it") }
    }

    /// The next step may type or click, so it must not start before the app is in front.
    private func waitForFront(_ id: String) {
        let end = Date().addingTimeInterval(3)
        while Date() < end, NSWorkspace.shared.frontmostApplication?.bundleIdentifier != id { usleep(10000) }
    }

    private func quitApp(_ id: String) throws {
        if id == "com.apple.finder" { throw Fail("Finder stays open") }
        let running = NSRunningApplication.runningApplications(withBundleIdentifier: id)
        guard !running.isEmpty else { throw Fail("It isn't running") }
        // A polite request: the app can still ask about unsaved work.
        for app in running where !app.terminate() { throw Fail("\(app.localizedName ?? "It") didn't want to quit") }
    }

    private func openPath(_ path: String, _ editor: String?) throws {
        let url = URL(fileURLWithPath: path).resolvingSymlinksInPath()
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        var isDir: ObjCBool = false
        guard url.path == "/Applications" || url.path == home || url.path.hasPrefix(home + "/"), FileManager.default.fileExists(atPath: url.path, isDirectory: &isDir) else { throw Fail("I can't find that folder") }
        // Opening an app or a package as if it were a folder would run it.
        if !isDir.boolValue || NSWorkspace.shared.isFilePackage(atPath: url.path) { throw Fail("I only open folders") }
        guard let editor else {
            guard NSWorkspace.shared.open(url) else { throw Fail("Finder couldn't open it") }
            waitForFront("com.apple.finder")
            return
        }
        guard editors.contains(editor), let app = apps.first(where: { $0.value.deletingPathExtension().lastPathComponent == editor }) else { throw Fail("\(editor) isn't installed") }
        try open(app.value, [url])
        waitForFront(app.key)
    }

    // Windows

    private func window(_ action: String) throws {
        let app = try Elements.front()
        guard let w = Elements.window(of: app) else { throw Fail("There's no window to move") }
        if !["fullscreen", "close", "next"].contains(action), Elements.attr(w, "AXFullScreen") as? Bool == true {
            AXUIElementSetAttributeValue(w, "AXFullScreen" as CFString, kCFBooleanFalse)
            // The window refuses to move until macOS has finished its full-screen animation.
            let end = Date().addingTimeInterval(3)
            var can = DarwinBoolean(false)
            while Date() < end, !can.boolValue {
                usleep(50000)
                AXUIElementIsAttributeSettable(w, kAXPositionAttribute as CFString, &can)
            }
            usleep(250_000)
        }
        try Elements.still(app) { try arrange(w, app, action) }
    }

    private func arrange(_ w: AXUIElement, _ app: NSRunningApplication, _ action: String) throws {
        var moved = true
        func set(_ r: CGRect) {
            var p = r.origin, s = r.size
            let position = AXValueCreate(.cgPoint, &p)!, size = AXValueCreate(.cgSize, &s)!
            // Size, move, size: a window is clamped to the screen it is on at each step.
            AXUIElementSetAttributeValue(w, kAXSizeAttribute as CFString, size)
            AXUIElementSetAttributeValue(w, kAXPositionAttribute as CFString, position)
            AXUIElementSetAttributeValue(w, kAXSizeAttribute as CFString, size)
            moved = Elements.frame(Elements.attr(w, kAXPositionAttribute), Elements.attr(w, kAXSizeAttribute)).map {
                // Some windows have a smallest size, so a wider one is fine as long as it sits where it was put.
                abs($0.minX - r.minX) < 40 || (abs($0.maxX - r.maxX) < 40 && $0.minX > r.minX - r.width / 3)
            } ?? false
        }
        guard let now = Elements.frame(Elements.attr(w, kAXPositionAttribute), Elements.attr(w, kAXSizeAttribute)) else { throw Fail("This window can't be moved") }
        let top = NSScreen.screens.first?.frame.maxY ?? 0
        let areas = NSScreen.screens.map { CGRect(x: $0.visibleFrame.minX, y: top - $0.visibleFrame.maxY, width: $0.visibleFrame.width, height: $0.visibleFrame.height) }
        func shared(_ r: CGRect) -> CGFloat { let i = r.intersection(now); return i.isNull ? 0 : i.width * i.height }
        guard let area = areas.max(by: { shared($0) < shared($1) }) else { throw Fail("No screen") }
        switch action {
        case "left": set(CGRect(x: area.minX, y: area.minY, width: area.width / 2, height: area.height))
        case "right": set(CGRect(x: area.midX, y: area.minY, width: area.width / 2, height: area.height))
        case "top": set(CGRect(x: area.minX, y: area.minY, width: area.width, height: area.height / 2))
        case "bottom": set(CGRect(x: area.minX, y: area.midY, width: area.width, height: area.height / 2))
        case "top_left": set(CGRect(x: area.minX, y: area.minY, width: area.width / 2, height: area.height / 2))
        case "top_right": set(CGRect(x: area.midX, y: area.minY, width: area.width / 2, height: area.height / 2))
        case "bottom_left": set(CGRect(x: area.minX, y: area.midY, width: area.width / 2, height: area.height / 2))
        case "bottom_right": set(CGRect(x: area.midX, y: area.midY, width: area.width / 2, height: area.height / 2))
        case "wider": set(CGRect(x: max(area.minX, now.minX - 80), y: now.minY, width: min(area.width, now.width + 160), height: now.height))
        case "narrower": set(CGRect(x: now.minX + 80, y: now.minY, width: max(300, now.width - 160), height: now.height))
        case "taller": set(CGRect(x: now.minX, y: max(area.minY, now.minY - 60), width: now.width, height: min(area.height, now.height + 120)))
        case "shorter": set(CGRect(x: now.minX, y: now.minY + 60, width: now.width, height: max(200, now.height - 120)))
        case "next_display":
            guard areas.count > 1, let i = areas.firstIndex(of: area) else { throw Fail("There's only one display") }
            let to = areas[(i + 1) % areas.count]
            set(CGRect(x: to.minX, y: to.minY, width: min(now.width, to.width), height: min(now.height, to.height)))
        case "maximize": set(area)
        case "center": set(CGRect(x: area.minX + area.width * 0.15, y: area.minY + area.height * 0.08, width: area.width * 0.7, height: area.height * 0.84))
        case "minimize":
            guard AXUIElementSetAttributeValue(w, kAXMinimizedAttribute as CFString, kCFBooleanTrue) == .success else { throw Fail("This window can't be minimized") }
        case "fullscreen":
            let on = Elements.attr(w, "AXFullScreen") as? Bool ?? false
            guard AXUIElementSetAttributeValue(w, "AXFullScreen" as CFString, (!on) as CFBoolean) == .success else { throw Fail("This window has no full screen") }
        case "close":
            guard let b = Elements.element(w, kAXCloseButtonAttribute), AXUIElementPerformAction(b, kAXPressAction as CFString) == .success else { throw Fail("This window can't be closed") }
        case "next":
            let all = (Elements.attr(AXUIElementCreateApplication(app.processIdentifier), kAXWindowsAttribute) as? [AXUIElement]) ?? []
            guard all.count > 1, let last = all.last else { throw Fail("There's only one window") }
            AXUIElementPerformAction(last, kAXRaiseAction as CFString)
        default: throw Fail("Unknown window action")
        }
        if !moved { throw Fail("\(app.localizedName ?? "The app") didn't let me move its window") }
    }

    private func place(_ to: String) throws {
        guard let s = NSScreen.main?.frame, let top = NSScreen.screens.first?.frame.maxY else { throw Fail("No screen") }
        let spots: [String: (CGFloat, CGFloat)] = ["center": (0.5, 0.5), "top_left": (0.02, 0.05), "top_right": (0.98, 0.05), "bottom_left": (0.02, 0.95), "bottom_right": (0.98, 0.95),
                                                   "left": (0.02, 0.5), "right": (0.98, 0.5), "top": (0.5, 0.05), "bottom": (0.5, 0.95)]
        guard let (x, y) = spots[to] else { throw Fail("Unknown place") }
        Pointer.place(CGPoint(x: s.minX + s.width * x, y: top - s.maxY + s.height * y))
    }

    /// Marks what is about to scroll, for `look`. Returns how many things it could mark.
    private func scroll(_ direction: String, _ much: Double) throws -> Int {
        let app = try Elements.front()
        let steps: [String: (Int32, Int)] = ["down": (-120, 5), "up": (120, 5), "right": (-120, 4), "left": (120, 4), "bottom": (-3000, 25), "top": (3000, 25)]
        guard let (amount, base) = steps[direction] else { throw Fail("Unknown direction") }
        guard let w = Elements.window(of: app), let f = Elements.frame(Elements.attr(w, kAXPositionAttribute), Elements.attr(w, kAXSizeAttribute)) else { throw Fail("There's nothing to scroll") }
        // Under the pointer, as with a trackpad, so a sidebar can be scrolled too. But a pointer left on a tab or a
        // toolbar would scroll nothing, so then it moves to the middle of the window.
        let over = Pointer.here, sideways = direction == "left" || direction == "right"
        if !f.contains(over) || !Elements.scrolls(at: over, in: app.processIdentifier) { Pointer.place(CGPoint(x: f.midX, y: f.midY)) }
        let marked = Elements.mark(app.processIdentifier)
        for _ in 0 ..< max(1, Int(Double(base) * max(0.2, min(much, 10)))) {
            let e = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 2, wheel1: sideways ? 0 : amount, wheel2: sideways ? amount : 0, wheel3: 0)
            e?.post(tap: .cghidEventTap) // Chrome ignores scrolling sent straight to it
            usleep(8000)
        }
        return marked
    }

    // System

    private func system(_ action: String, _ value: Int?) throws {
        switch action {
        case "volume": try setVolume(Float(max(0, min(100, value ?? 50))) / 100)
        case "volume_up", "volume_down": try setVolume(max(0, min(1, volume() + (action == "volume_up" ? 0.12 : -0.12))))
        case "mute", "unmute":
            var on: UInt32 = action == "mute" ? 1 : 0
            var addr = address(kAudioDevicePropertyMute)
            guard AudioObjectSetPropertyData(try output(), &addr, 0, nil, 4, &on) == noErr else { throw Fail("This speaker can't be muted") }
        case "dark", "light", "toggle_dark":
            let to = action == "toggle_dark" ? "not dark mode" : action == "dark" ? "true" : "false"
            var problem: NSDictionary?
            DispatchQueue.main.sync { _ = NSAppleScript(source: "tell application \"System Events\" to tell appearance preferences to set dark mode to \(to)")?.executeAndReturnError(&problem) }
            if problem != nil { throw Fail("I couldn't change the appearance") }
        case "mission_control", "app_windows", "show_desktop":
            let config = NSWorkspace.OpenConfiguration()
            config.arguments = ["mission_control": [], "show_desktop": ["1"], "app_windows": ["2"]][action]!
            NSWorkspace.shared.openApplication(at: URL(fileURLWithPath: "/System/Applications/Mission Control.app"), configuration: config)
        case "lock": Keys.press(12, [.maskCommand, .maskControl]) // Control-Command-Q
        case "sleep": try tool("/usr/bin/pmset", ["displaysleepnow"])
        case "screenshot":
            let f = DateFormatter()
            f.dateFormat = "yyyy-MM-dd 'at' HH.mm.ss"
            try tool("/usr/sbin/screencapture", ["-x", FileManager.default.homeDirectoryForCurrentUser.path + "/Desktop/Screenshot \(f.string(from: Date())).png"])
        case "brightness_up", "brightness_down": for _ in 0 ..< 2 { Keys.special(action == "brightness_up" ? 2 : 3) }
        default: throw Fail("Unknown system action")
        }
    }

    private func tool(_ path: String, _ args: [String]) throws {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = args
        try p.run()
        p.waitUntilExit()
        if p.terminationStatus != 0 { throw Fail("That didn't work") }
    }

    private func address(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioDevicePropertyScopeOutput, mElement: kAudioObjectPropertyElementMain)
    }

    private func output() throws -> AudioDeviceID {
        var id = AudioDeviceID(0), size = UInt32(4)
        var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &id) == noErr else { throw Fail("No speaker found") }
        return id
    }

    private func volume() throws -> Float {
        var v = Float32(0), size = UInt32(4)
        var addr = address(kAudioHardwareServiceDeviceProperty_VirtualMainVolume)
        guard AudioObjectGetPropertyData(try output(), &addr, 0, nil, &size, &v) == noErr else { throw Fail("This speaker has no volume control") }
        return v
    }

    private func setVolume(_ to: Float) throws {
        var v = to, off = UInt32(0)
        var addr = address(kAudioHardwareServiceDeviceProperty_VirtualMainVolume), mute = address(kAudioDevicePropertyMute)
        guard AudioObjectSetPropertyData(try output(), &addr, 0, nil, 4, &v) == noErr else { throw Fail("This speaker has no volume control") }
        AudioObjectSetPropertyData(try output(), &mute, 0, nil, 4, &off)
    }
}

/// The voice profile and the two phrases live in the login keychain, readable only by this signed app.
enum Vault {
    private static func query(_ name: String) throws -> [CFString: Any] {
        guard ["voice", "phrases"].contains(name) else { throw Fail("Unknown item") }
        #if DEV
        let account = name + "-test" // tests never touch the real profile
        #else
        let account = name
        #endif
        return [kSecClass: kSecClassGenericPassword, kSecAttrService: "dev.layadive.mac", kSecAttrAccount: account]
    }

    /// What the user is teaching right now. A lesson allows one save; replacing a voice needs Touch ID first.
    static var mayLearn: Set<String> = []

    /// Anything but a clear "not found" counts as yes, so a keychain problem can't be used to teach a new voice.
    static var hasVoice: Bool {
        guard let q = try? query("voice") else { return true }
        return SecItemCopyMatching(q as CFDictionary, nil) != errSecItemNotFound
    }

    private static let check: [CFString: Any] = {
        #if DEV
        let account = "check-test"
        #else
        let account = "check"
        #endif
        return [kSecClass: kSecClassGenericPassword, kSecAttrService: "dev.layadive.mac", kSecAttrAccount: account]
    }()

    /// Whether to obey only the taught voice. Anything but a clear "off" means on. The core can't reach this.
    static var checksVoice: Bool {
        get {
            var q = check, out: AnyObject?
            q[kSecReturnData] = true
            return SecItemCopyMatching(q as CFDictionary, &out) != errSecSuccess || (out as? Data) != Data("off".utf8)
        }
        set {
            let data = [kSecValueData: Data((newValue ? "on" : "off").utf8)]
            if SecItemUpdate(check as CFDictionary, data as CFDictionary) == errSecItemNotFound { SecItemAdd(check.merging(data) { $1 } as CFDictionary, nil) }
        }
    }

    static func get(_ name: String) throws -> String? {
        var q = try query(name)
        q[kSecReturnData] = true
        var out: AnyObject?
        let status = SecItemCopyMatching(q as CFDictionary, &out)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let d = out as? Data else { throw Fail("The keychain didn't answer") }
        return String(data: d, encoding: .utf8)
    }

    static func set(_ name: String, _ text: String) throws {
        #if !DEV
        guard mayLearn.remove(name) != nil else { throw Fail("That can only be saved after it was taught") }
        #endif
        let q = try query(name), data = [kSecValueData: Data(text.utf8)]
        var status = SecItemUpdate(q as CFDictionary, data as CFDictionary)
        if status == errSecItemNotFound { status = SecItemAdd(q.merging(data) { $1 } as CFDictionary, nil) }
        guard status == errSecSuccess else { throw Fail("The keychain didn't save it") }
    }
}
