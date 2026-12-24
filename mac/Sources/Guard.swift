import AppKit
import Carbon.HIToolbox

/// What voice must never do, and what it may do only after a yes. Checked here, in the program that
/// presses the keys, so no mistake in the core or the models can get past it.
enum Guard {
    static var ask: (String) -> Bool = { _ in false }
    static var asking = false // a question is open: until it is answered, nothing may be pressed or clicked
    static var asked = 0 // how many questions there have been
    static let risky = try! NSRegularExpression(pattern: #"\b(send|delete|remove|erase|buy|pay|purchase|order|checkout|submit|post|publish|transfer|merge|approve|unsubscribe|sign out|log out|empty|discard|reset|uninstall|confirm|deactivate|tweet|donate|withdraw|allow|grant|shut down|restart|trash|replace|overwrite|don.t save|wipe|force quit|install|disable|turn off|clear history|clear data|clear all)\b"#, options: .caseInsensitive)
    /// Passwords, disks and macOS's own permission questions. Only hands may work these.
    private static let offLimits: Set<String> = [
        "com.apple.Passwords", "com.apple.keychainaccess", "com.1password.1password", "com.agilebits.onepassword7", "com.bitwarden.desktop", "com.lastpass.LastPass", "com.dashlane.dashlanephonefinal",
        "com.apple.DiskUtility", "com.apple.MigrateAssistant", "com.apple.DirectoryUtility", "com.apple.SecurityAgent", "com.apple.LocalAuthentication.UIAgent",
        "com.apple.UserNotificationCenter", "com.apple.CoreServicesUIAgent", "com.apple.accessibility.universalAccessAuthWarn", "com.apple.loginwindow", "com.apple.installer",
    ]
    private static let settings: Set<String> = ["com.apple.systempreferences", "com.apple.SystemSettings"]
    private static let lockedPages = try! NSRegularExpression(pattern: #"privacy|security|password|passkey|touch id|users|groups|login|filevault|firewall|lock screen|profile|device management|startup disk|sharing|remote|transfer or reset|family|apple account|wallet|screen time|vpn|network"#, options: .caseInsensitive)
    private static let terminals: Set<String> = [
        "com.apple.Terminal", "com.googlecode.iterm2", "dev.warp.Warp-Stable", "com.mitchellh.ghostty", "net.kovidgoyal.kitty", "org.alacritty", "io.alacritty", "com.github.wez.wezterm", "co.zeit.hyper",
    ]

    static func matches(_ r: NSRegularExpression, _ s: String) -> Bool { r.firstMatch(in: s, range: NSRange(s.startIndex..., in: s)) != nil }

    /// Someone else is at the screen, or nobody is: hands-free listening must not reach past the lock.
    static var locked: Bool {
        guard let s = CGSessionCopyCurrentDictionary() as? [String: Any] else { return true }
        return s["CGSSessionScreenIsLocked"] as? Bool == true || s[kCGSessionOnConsoleKey as String] as? Bool == false
    }

    /// Asks, and makes sure the answer still fits: up to half a minute later something else may be in front.
    private static func yes(_ question: String) throws -> Bool {
        func now() -> (pid_t, AXUIElement?) { let a = try? Elements.front(); return (a?.processIdentifier ?? 0, a.flatMap { Elements.window(of: $0) }) }
        let before = now()
        asked += 1
        guard ask(question) else { return false }
        let after = now()
        guard before.0 == after.0, before.1.flatMap({ b in after.1.map { CFEqual(b, $0) } }) ?? true else { throw Fail("Something else came to the front, so I didn't") }
        return true
    }

    private static func check(_ pid: pid_t) throws {
        if asking { throw Fail("Answer the question first") }
        if pid == getpid() { throw Fail("I can't answer my own questions") }
        guard let app = NSRunningApplication(processIdentifier: pid), let id = app.bundleIdentifier else { return }
        if offLimits.contains(id) { throw Fail("\(app.localizedName ?? "That") is off limits for voice. Use the keyboard or trackpad") }
        if settings.contains(id), let w = Elements.window(of: app) {
            // A sheet, such as the one for adding a user, has no title. What can't be recognised isn't touched.
            let title = Elements.attr(w, kAXTitleAttribute) as? String ?? ""
            if title.isEmpty || matches(lockedPages, title) { throw Fail("\(title.isEmpty ? "These" : "“\(title)”") settings are off limits for voice. Use the keyboard or trackpad") }
        }
    }

    /// The control that would receive a key press.
    private static func focused() -> AXUIElement? {
        let all = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(all, 0.4)
        return Elements.element(all, kAXFocusedUIElementAttribute)
    }

    /// Before anything is pressed or typed: who would receive it?
    static func input() throws {
        try check(Elements.front().processIdentifier)
        var pid: pid_t = 0
        if let f = focused(), AXUIElementGetPid(f, &pid) == .success { try check(pid) }
    }

    /// Before anything is clicked: what is there? Asks first when it says something like delete or pay.
    /// `known` is what the control was called when it was read, for apps where the point itself has no name.
    static func click(_ p: CGPoint, known: String = "") throws {
        try check(Elements.front().processIdentifier)
        let s = try at(p), before = asked
        try label(matches(risky, s) ? s : known.isEmpty ? s : known)
        // After a question the same thing must still be there; a menu, for one, may have closed.
        if asked != before, try at(p) != s { throw Fail("That changed while I was asking, so I didn't click") }
    }

    /// The name of what is at a point. Throws when it belongs to something off limits.
    private static func at(_ p: CGPoint) throws -> String {
        var hit: AXUIElement?, pid: pid_t = 0
        guard AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(p.x), Float(p.y), &hit) == .success, let hit else { return "" }
        if AXUIElementGetPid(hit, &pid) == .success { try check(pid) }
        return name(hit)
    }

    /// Before something is let go: dropping on the Trash or on a disk to erase is as final as a click.
    static func drop(_ p: CGPoint) throws {
        let s = try at(p)
        if matches(risky, s), try !yes("Drop it on “\(s.prefix(80))”?") { throw Fail("Okay, I didn't drop it there") }
    }

    static func label(_ s: String) throws {
        if s.range(of: #"^paste\b"#, options: [.regularExpression, .caseInsensitive]) != nil { try paste() }
        if matches(risky, s), try !yes("Click “\(s.prefix(80))”?") { throw Fail("Okay, I didn't click it") }
    }

    private static func terminal(_ app: NSRunningApplication) -> Bool {
        terminals.contains(app.bundleIdentifier ?? "") || (focused().flatMap { Elements.attr($0, kAXDescriptionAttribute) as? String } ?? "").range(of: #"^terminal\b"#, options: [.regularExpression, .caseInsensitive]) != nil
    }

    /// Several lines pasted into a terminal run at once, whether by key or from a menu.
    private static func paste() throws {
        guard NSPasteboard.general.string(forType: .string)?.contains(where: \.isNewline) == true, try terminal(Elements.front()) else { return }
        if try !yes("Paste several lines into the terminal? They may run at once") { throw Fail("Okay, I didn't paste") }
    }

    /// The name of the button around a point; the text inside a button is often a separate thing.
    private static func name(_ e: AXUIElement) -> String {
        var e = e
        for _ in 0 ..< 4 {
            let role = Elements.attr(e, kAXRoleAttribute) as? String ?? ""
            if ["AXButton", "AXLink", "AXMenuItem", "AXPopUpButton", "AXMenuButton", "AXDockItem", "AXStaticText"].contains(role),
               let s = [kAXTitleAttribute, kAXDescriptionAttribute, kAXValueAttribute].lazy.compactMap({ Elements.attr(e, $0) as? String }).first(where: { !$0.isEmpty }), s.count <= 80 { return s }
            guard let up = Elements.element(e, kAXParentAttribute) else { break }
            e = up
        }
        return ""
    }

    /// Before a key combination.
    static func keys(_ mods: Set<String>, _ key: String) throws {
        try input()
        let front = try Elements.front(), id = front.bundleIdentifier ?? ""
        if IsSecureEventInputEnabled(), !["escape", "tab"].contains(key) { throw Fail("A password field is active, so I won't press keys") }
        if key == "q", mods.isSuperset(of: ["cmd", "shift"]) {
            if mods.contains("alt") { throw Fail("I won't log you out without macOS asking first") }
            if try !yes("Log out?") { throw Fail("Okay, I didn't log out") }
        }
        if ["delete", "forward_delete"].contains(key), mods.contains("cmd") {
            if mods.isSuperset(of: ["shift", "alt"]) { throw Fail("I won't empty the Trash without macOS asking first") }
            if mods.contains("shift"), try !yes(id == "com.apple.finder" ? "Empty the Trash? This can't be undone" : "Press Command-Shift-Delete?") { throw Fail("Okay, I didn't") }
            if id == "com.apple.finder", !mods.contains("shift"), try !yes(mods.contains("alt") ? "Delete the selected files for good?" : "Move the selected files to the Trash?") { throw Fail("Okay, nothing was moved") }
            // In a "save changes?" sheet this is the key for Delete.
            if id != "com.apple.finder", !mods.contains("shift"), let w = Elements.window(of: front),
               Elements.attr(w, kAXSubroleAttribute) as? String == "AXDialog" || ((Elements.attr(w, kAXChildrenAttribute) as? [AXUIElement]) ?? []).contains(where: { Elements.attr($0, kAXRoleAttribute) as? String == "AXSheet" }),
               try !yes("Press Command-Delete here? It may throw the document away") { throw Fail("Okay, I didn't") }
        }
        let f = focused()
        let runs = key == "enter" || (mods.contains("ctrl") && ["j", "m", "o"].contains(key))
        if runs, terminal(front), try !yes("Run this command in the terminal?") { throw Fail("Okay, I didn't run it") }
        if key == "v", mods.contains("cmd") || mods.contains("ctrl") { try paste() }
        // Return presses a dialog's default button and Space the focused one, whatever they say.
        if key == "enter", let w = Elements.window(of: front), let b = Elements.element(w, kAXDefaultButtonAttribute) { try label(name(b)) }
        else if ["enter", "space"].contains(key), let f, Elements.attr(f, kAXRoleAttribute) as? String == "AXButton" { try label(name(f)) }
    }
}
