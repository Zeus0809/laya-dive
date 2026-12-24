#if DEV
import AppKit

/// Development builds only (scripts/build-mac.sh --dev): lets tests send text or audio, and logs
/// every status. The normal build contains none of this, so nothing on the Mac can command it.
enum DevChannel {
    static let pipe = Permissions.logDir.appendingPathComponent("dev.fifo").path
    static let logURL = Permissions.logDir.appendingPathComponent("dev.jsonl")
    private static var file: FileHandle?
    static var hear: (Data) -> Void = { _ in } // takes the same way as the microphone
    static var press: (String) -> Void = { _ in } // a menu item, by name

    static func open(_ core: Core) {
        unlink(pipe)
        guard mkfifo(pipe, 0o600) == 0 else { return }
        FileManager.default.createFile(atPath: logURL.path, contents: nil, attributes: [.posixPermissions: 0o600])
        file = try? FileHandle(forWritingTo: logURL)
        Thread.detachNewThread {
            let fd = Darwin.open(pipe, O_RDWR)
            guard fd >= 0, let stream = fdopen(fd, "r") else { return }
            var line: UnsafeMutablePointer<CChar>?, size = 0
            while getline(&line, &size, stream) > 0 {
                guard let line, let m = try? JSONSerialization.jsonObject(with: Data(String(cString: line).utf8)) as? [String: Any] else { continue }
                if let path = m["wav"] as? String, let d = FileManager.default.contents(atPath: path) { hear(d) }
                else if let item = m["menu"] as? String { press(item) }
                else if let paths = m["enroll"] as? [String] { core.send(["event": "enroll", "wavs": paths.compactMap { FileManager.default.contents(atPath: $0)?.base64EncodedString() }]) }
                else if m["inspect"] != nil { inspect() }
                else { core.send(m) }
            }
        }
    }

    private static func tabTime(_ w: AXUIElement?) -> Int {
        let t = Date()
        _ = w.map(Elements.tabs)
        return Int(Date().timeIntervalSince(t) * 1000)
    }

    /// What is really in front, to check results against rather than trusting status messages.
    private static func inspect() {
        let start = Date()
        guard let app = try? Elements.front() else { log(["state": "inspect", "app": ""]); return }
        let w = Elements.window(of: app)
        let f = w.flatMap { Elements.frame(Elements.attr($0, "AXPosition"), Elements.attr($0, "AXSize")) } ?? .zero
        let all = (try? Elements.read()) ?? []
        log(["state": "inspect", "app": app.localizedName ?? "", "title": w.flatMap { Elements.attr($0, "AXTitle") as? String } ?? "",
             "window": [f.minX, f.minY, f.width, f.height].map { Int($0) }, "ms": Int(Date().timeIntervalSince(start) * 1000), "count": all.count, "tabs": w.map(Elements.tabs) ?? "", "tabs_ms": tabTime(w), "fullscreen": w.flatMap { Elements.attr($0, "AXFullScreen") as? Bool } ?? false,
             "elements": all.filter { $0.role != "menu" }.prefix(60).map { "\($0.role): \($0.label.prefix(60)) @\(Int($0.frame.minX)),\(Int($0.frame.minY))" }])
    }

    static func log(_ m: [String: Any]) {
        guard var d = try? JSONSerialization.data(withJSONObject: m, options: .sortedKeys) else { return }
        d.append(10)
        try? file?.write(contentsOf: d)
    }
}
#endif
