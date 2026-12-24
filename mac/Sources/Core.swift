import AppKit
import Security

/// Runs the shared Python core from inside this app's sealed bundle and answers its calls.
final class Core {
    var onStatus: ([String: Any]) -> Void = { _ in }
    var onExit: () -> Void = {}
    let actions = Actions()
    private var process: Process?
    var running: Bool { process != nil }
    private let input = Pipe(), output = Pipe()
    private let writeLock = NSLock()
    private let work = DispatchQueue(label: "dev.layadive.calls", attributes: .concurrent)

    /// Refuses to start if any file in the bundle changed since it was signed.
    static func sealIsIntact() -> Bool {
        var me: SecCode?, still: SecStaticCode?
        guard SecCodeCopySelf([], &me) == errSecSuccess, let me, SecCodeCopyStaticCode(me, [], &still) == errSecSuccess, let still else { return false }
        return SecStaticCodeCheckValidity(still, SecCSFlags(rawValue: kSecCSStrictValidate | kSecCSCheckAllArchitectures), nil) == errSecSuccess
    }

    func start() throws {
        guard Self.sealIsIntact() else { throw Fail("LayaDive's files were changed after it was built, so it won't run. Rebuild it.") }
        let r = Bundle.main.resourceURL!
        let p = Process()
        p.executableURL = r.appendingPathComponent("python/bin/python3.12")
        // -I ignores the environment and the user's own packages; -B keeps the sealed bundle unchanged.
        p.arguments = ["-I", "-B", r.appendingPathComponent("core/run.py").path, r.appendingPathComponent("engines").path, r.appendingPathComponent("models").path]
        #if DEV
        p.arguments!.append("--dev")
        #endif
        let env = ProcessInfo.processInfo.environment
        p.environment = ["HOME": env["HOME"] ?? NSHomeDirectory(), "PATH": "/usr/bin:/bin", "TMPDIR": env["TMPDIR"] ?? NSTemporaryDirectory(), "LANG": "en_US.UTF-8"]
        p.currentDirectoryURL = r
        p.standardInput = input
        p.standardOutput = output
        #if DEV
        let log = Permissions.logDir.appendingPathComponent("core.log")
        FileManager.default.createFile(atPath: log.path, contents: nil)
        p.standardError = try FileHandle(forWritingTo: log)
        #else
        p.standardError = FileHandle.nullDevice
        #endif
        p.terminationHandler = { [weak self] _ in DispatchQueue.main.async { self?.onExit() } }
        try p.run()
        process = p
        Thread.detachNewThread { [weak self] in self?.listen() }
    }

    func stop() {
        send(["event": "quit"])
        let p = process
        process?.terminationHandler = nil
        process = nil
        let end = Date().addingTimeInterval(3)
        while p?.isRunning == true, Date() < end { usleep(50000) }
        if p?.isRunning == true { p?.terminate() }
    }

    func send(_ message: [String: Any]) {
        guard var data = try? JSONSerialization.data(withJSONObject: message) else { return }
        data.append(10)
        writeLock.lock()
        defer { writeLock.unlock() }
        try? input.fileHandleForWriting.write(contentsOf: data)
    }

    private func listen() {
        var buffer = Data()
        while true {
            let chunk = output.fileHandleForReading.availableData
            if chunk.isEmpty { return }
            buffer.append(chunk)
            while let i = buffer.firstIndex(of: 10) {
                let line = buffer[buffer.startIndex ..< i]
                buffer = Data(buffer[buffer.index(after: i)...])
                guard let m = try? JSONSerialization.jsonObject(with: line) as? [String: Any] else { continue }
                if let call = m["call"] as? String, let id = m["id"] as? Int {
                    work.async { self.answer(call, id, m["args"] as? [String: Any] ?? [:]) }
                } else {
                    DispatchQueue.main.async { self.onStatus(m) }
                }
            }
        }
    }

    private func answer(_ call: String, _ id: Int, _ args: [String: Any]) {
        do { send(["reply": id, "result": try actions.perform(call, args)]) }
        catch { send(["reply": id, "error": "\(error)"]) }
    }
}
