import AppKit
import ApplicationServices
import AVFoundation

/// Every macOS permission LayaDive uses, asked for once and recorded where a developer can read it.
enum Permissions {
    static let logDir = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Logs/LayaDive")

    static let automationTargets = [
        ("finder", "com.apple.finder"),
        ("systemEvents", "com.apple.systemevents"),
        ("chrome", "com.google.Chrome"),
    ]

    static var accessibility: Bool { AXIsProcessTrusted() }
    static var screen: Bool { CGPreflightScreenCaptureAccess() }
    static var microphone: Bool { AVCaptureDevice.authorizationStatus(for: .audio) == .authorized }

    /// noErr = allowed, -1743 = denied, -1744 = not asked yet, -600 = the app is not running.
    static func automation(_ bundleID: String, ask: Bool) -> OSStatus {
        let target = NSAppleEventDescriptor(bundleIdentifier: bundleID)
        return AEDeterminePermissionToAutomateTarget(target.aeDesc, typeWildCard, typeWildCard, ask)
    }

    static func canRead(_ folder: String) -> Bool {
        let url = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(folder)
        return (try? FileManager.default.contentsOfDirectory(atPath: url.path)) != nil
    }

    /// Blocks on each dialog in turn, so call it off the main thread.
    static func requestAll() {
        let mic = DispatchSemaphore(value: 0)
        AVCaptureDevice.requestAccess(for: .audio) { _ in mic.signal() }
        mic.wait()
        for folder in ["Desktop", "Documents", "Downloads"] { _ = canRead(folder) }
        launchHidden("/System/Library/CoreServices/System Events.app")
        for (_, id) in automationTargets { _ = automation(id, ask: true) }
        if !screen { CGRequestScreenCaptureAccess() }
        if !accessibility {
            let key = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
            _ = AXIsProcessTrustedWithOptions([key: true] as CFDictionary)
        }
    }

    private static func launchHidden(_ path: String) {
        let config = NSWorkspace.OpenConfiguration()
        config.activates = false
        config.addsToRecentItems = false
        let done = DispatchSemaphore(value: 0)
        NSWorkspace.shared.openApplication(at: URL(fileURLWithPath: path), configuration: config) { _, _ in done.signal() }
        _ = done.wait(timeout: .now() + 5)
    }

    /// Never prompts. Folder access is only checked once `requestAll` has asked for it.
    static func status(folders: Bool) -> [String: Any] {
        var out: [String: Any] = ["accessibility": accessibility, "screen": screen, "microphone": microphone]
        for (name, id) in automationTargets { out["automation.\(name)"] = Int(automation(id, ask: false)) }
        if folders { for f in ["Desktop", "Documents", "Downloads"] { out["folder.\(f)"] = canRead(f) } }
        return out
    }

    static func record(folders: Bool) {
        try? FileManager.default.createDirectory(at: logDir, withIntermediateDirectories: true)
        var s = status(folders: folders)
        s["time"] = ISO8601DateFormatter().string(from: Date())
        s["pid"] = Int(ProcessInfo.processInfo.processIdentifier)
        if let d = try? JSONSerialization.data(withJSONObject: s, options: [.prettyPrinted, .sortedKeys]) {
            try? d.write(to: logDir.appendingPathComponent("permissions.json"))
        }
    }
}
