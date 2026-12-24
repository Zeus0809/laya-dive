import AppKit
import Carbon.HIToolbox

/// What voice must never do, and what it may do only after a yes. Checked here, in the program that
/// presses the keys, so no mistake in the core or the models can get past it.
enum Guard {
    static var ask: (String) -> Bool = { _ in false }
    static let risky = try! NSRegularExpression(pattern: #"\b(send|delete|remove|erase|buy|pay|purchase|order|checkout|submit|post|publish|transfer|merge|approve|unsubscribe|sign out|log out|empty|discard|reset|uninstall|confirm|deactivate|tweet|donate|withdraw|allow|grant|shut down|restart|trash)\b"#, options: .caseInsensitive)
    /// Passwords, disks and macOS's own permission questions. Only hands may work these.
    private static let offLimits: Set<String> = [
        "com.apple.Passwords", "com.apple.keychainaccess", "com.1password.1password", "com.agilebits.onepassword7", "com.bitwarden.desktop", "com.lastpass.LastPass", "com.dashlane.dashlanephonefinal",
        "com.apple.DiskUtility", "com.apple.MigrateAssistant", "com.apple.DirectoryUtility", "com.apple.SecurityAgent", "com.apple.LocalAuthentication.UIAgent",
        "com.apple.UserNotificationCenter", "com.apple.CoreServicesUIAgent", "com.apple.accessibility.universalAccessAuthWarn", "com.apple.loginwindow", "com.apple.installer",
    ]
    private static let settings: Set<String> = ["com.apple.systempreferences", "com.apple.SystemSettings"]
    private static let locked = try! NSRegularExpression(pattern: #"privacy|security|password|passkey|touch id|users|groups|login|filevault|firewall|lock screen|profile|device management|startup disk|sharing|remote|transfer or reset|family|apple account|wallet|screen time|vpn"#, options: .caseInsensitive)
    private static let terminals: Set<String> = [
        "com.apple.Terminal", "com.googlecode.iterm2", "dev.warp.Warp-Stable", "com.mitchellh.ghostty", "net.kovidgoyal.kitty", "org.alacritty", "io.alacritty", "com.github.wez.wezterm", "co.zeit.hyper",
    ]

    static func matches(_ r: NSRegularExpression, _ s: String) -> Bool { r.firstMatch(in: s, range: NSRange(s.startIndex..., in: s)) != nil }

    private static func check(_ pid: pid_t) throws {
        if pid == getpid() { throw Fail("I can't answer my own questions") }
        guard let app = NSRunningApplication(processIdentifier: pid), let id = app.bundleIdentifier else { return }
        if offLimits.contains(id) { throw Fail("\(app.localizedName ?? "That") is off limits for voice. Use the keyboard or trackpad") }
        if settings.contains(id), let w = Elements.window(of: app) {
            // A sheet, such as the one for adding a user, has no title. What can't be recognised isn't touched.
            let title = Elements.attr(w, kAXTitleAttribute) as? String ?? ""
            if title.isEmpty || matches(locked, title) { throw Fail("\(title.isEmpty ? "These" : "“\(title)”") settings are off limits for voice. Use the keyboard or trackpad") }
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
    static func click(_ p: CGPoint) throws {
        try check(Elements.front().processIdentifier)
        var hit: AXUIElement?, pid: pid_t = 0
        guard AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(p.x), Float(p.y), &hit) == .success, let hit else { return }
        if AXUIElementGetPid(hit, &pid) == .success { try check(pid) }
        try label(name(hit))
    }

    /// Before something is let go: dropping on the Trash or on a disk to erase is as final as a click.
    static func drop(_ p: CGPoint) throws {
        var hit: AXUIElement?, pid: pid_t = 0
        guard AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(p.x), Float(p.y), &hit) == .success, let hit else { return }
        if AXUIElementGetPid(hit, &pid) == .success { try check(pid) }
        let s = name(hit)
        if matches(risky, s), !ask("Drop it on “\(s.prefix(80))”?") { throw Fail("Okay, I didn't drop it there") }
    }

    static func label(_ s: String) throws {
        if matches(risky, s), !ask("Click “\(s.prefix(80))”?") { throw Fail("Okay, I didn't click it") }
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
            if !ask("Log out?") { throw Fail("Okay, I didn't log out") }
        }
        if ["delete", "forward_delete"].contains(key), mods.contains("cmd") {
            if mods.isSuperset(of: ["shift", "alt"]) { throw Fail("I won't empty the Trash without macOS asking first") }
            if mods.contains("shift"), !ask(id == "com.apple.finder" ? "Empty the Trash? This can't be undone" : "Press Command-Shift-Delete?") { throw Fail("Okay, I didn't") }
            if id == "com.apple.finder", !mods.contains("shift"), !ask(mods.contains("alt") ? "Delete the selected files for good?" : "Move the selected files to the Trash?") { throw Fail("Okay, nothing was moved") }
        }
        let f = focused()
        let terminal = terminals.contains(id) || (f.flatMap { Elements.attr($0, kAXDescriptionAttribute) as? String } ?? "").range(of: #"^terminal\b"#, options: [.regularExpression, .caseInsensitive]) != nil
        let runs = key == "enter" || (mods.contains("ctrl") && ["j", "m", "o"].contains(key))
        if terminal, runs, !ask("Run this command in the terminal?") { throw Fail("Okay, I didn't run it") }
        if terminal, key == "v", mods.contains("cmd") || mods.contains("ctrl"), NSPasteboard.general.string(forType: .string)?.contains(where: \.isNewline) == true,
           !ask("Paste several lines into the terminal? They may run at once") { throw Fail("Okay, I didn't paste") }
        // Return presses a dialog's default button and Space the focused one, whatever they say.
        if key == "enter", let w = Elements.window(of: front), let b = Elements.element(w, kAXDefaultButtonAttribute) { try label(name(b)) }
        else if ["enter", "space"].contains(key), let f, Elements.attr(f, kAXRoleAttribute) as? String == "AXButton" { try label(name(f)) }
    }
}
