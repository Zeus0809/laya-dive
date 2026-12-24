import AppKit
import AVFoundation
import LocalAuthentication

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private let core = Core(), mic = Mic(), hud = Hud()
    private var item: NSStatusItem!
    private var monitors: [Any] = []
    private var enrolled = false, checks = true, learning = false
    private var ready = false, awake = false // awake: between the wake-up phrase and the closing one
    private var wakeName = "", closeName = ""
    private var fresh: Set<Int> = [], count = 0, asked = Date.distantPast // speech begun after the open question
    private var setup: Setup?
    private var lesson: [Data]?
    private let sentences = ["Open Safari and go to GitHub", "Close this window please", "Search for the weather this weekend", "Put this window on the left half", "Turn the volume down a little", "Click the search field and type hello"]

    func applicationDidFinishLaunching(_ note: Notification) {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        item.button?.image = NSImage(systemSymbolName: "waveform", accessibilityDescription: "LayaDive")
        let menu = NSMenu()
        menu.delegate = self
        item.menu = menu
        mic.onLevel = { [weak self] v in if self?.setup != nil || self?.lesson != nil { self?.hud.level(v) } }
        mic.onPhrase = { [weak self] wav, began in self?.hear(wav, began) }
        mic.onSilence = { [weak self] in
            guard let self else { return }
            hud.show("mic.slash.fill", "\(mic.source) gives only silence", "Check System Settings > Sound > Input", color: .systemOrange, for: 8)
        }
        core.onStatus = { [weak self] m in self?.status(m) }
        core.onExit = { [weak self] in self?.ready = false; self?.awake = false; self?.mic.stop(); self?.hud.show("xmark.octagon.fill", "LayaDive's core stopped", "Quit and open it again", color: .systemRed) }
        core.actions.confirm = { [weak self] q in self?.confirm(q) ?? false }
        // Escape, watched but never swallowed: it stops what is running.
        let watch: (NSEvent) -> Void = { [weak self] e in self?.key(e) }
        monitors = [NSEvent.addGlobalMonitorForEvents(matching: .keyDown, handler: watch) as Any,
                    NSEvent.addLocalMonitorForEvents(matching: .keyDown) { watch($0); return $0 } as Any]
        watchLock()
        watchMicrophone()
        // Browsers get ready to be read as soon as they come to the front, not when a click is waiting.
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: nil) { n in
            guard let a = n.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication, a.processIdentifier != getpid() else { return }
            DispatchQueue.global().async { Elements.wake(a) }
        }
        DispatchQueue.global().async {
            Permissions.record(folders: false)
            Permissions.requestAll()
            Permissions.record(folders: true)
            let checks = Vault.checksVoice
            DispatchQueue.main.sync { self.checks = checks }
            self.core.send(["event": "voice_check", "on": checks]) // waits in the pipe, so it is the first thing the core reads
            do { try self.core.start() } catch { DispatchQueue.main.async { self.hud.show("lock.trianglebadge.exclamationmark.fill", "\(error)", color: .systemRed) } }
            #if DEV
            DevChannel.hear = { d in DispatchQueue.main.async { self.hear(d, Date()) } }
            DevChannel.press = { name in DispatchQueue.main.async { ["wake": { self.record("wake") }, "close": { self.record("close") }, "both": { self.record("wake", "close") }, "voice": { self.startLesson() }][name]?() } }
            DevChannel.open(self.core)
            #endif
        }
    }

    /// The microphone stays open for hours, so it may be unplugged, or the Mac may sleep, in between.
    private func watchMicrophone() {
        let again: (Notification) -> Void = { [weak self] _ in DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self?.listen() } }
        for name in [Notification.Name.AVCaptureDeviceWasDisconnected, .AVCaptureSessionRuntimeError] { NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main, using: again) }
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main, using: again)
    }

    /// Nothing is listened to while the screen is locked, and the phrase is needed again afterwards.
    private func watchLock() {
        for (name, locked) in [("com.apple.screenIsLocked", true), ("com.apple.screenIsUnlocked", false)] {
            DistributedNotificationCenter.default().addObserver(forName: .init(name), object: nil, queue: .main) { [weak self] _ in
                guard let self else { return }
                if locked { mic.stop(); core.send(["event": "sleep"]); hud.settle(false) } else { listen() }
            }
        }
    }

    func applicationWillTerminate(_ note: Notification) { mic.stop(); core.stop() }

    // Talking

    private func key(_ e: NSEvent) {
        // LayaDive's own Escape must not cancel the steps after it.
        guard e.keyCode == 53, e.cgEvent?.getIntegerValueField(.eventSourceUnixProcessID) != Int64(getpid()) else { return }
        if lesson != nil || setup != nil { return stopTeaching() }
        core.send(["event": "cancel"])
        hud.settle(false)
        DispatchQueue.global().async { Overlay.shared.hide() }
    }

    /// The microphone is on from here until the screen locks or the app quits.
    private func listen() {
        guard ready || setup != nil || lesson != nil, !Guard.locked else { return }
        do { try mic.start() } catch { hud.show("mic.slash.fill", "\(error)", color: .systemRed, for: 5) }
    }

    /// One phrase from the microphone.
    private func hear(_ wav: Data, _ began: Date) {
        if lesson != nil { return learn(wav) }
        if var s = setup {
            // Sound from before the prompt was on screen isn't an answer to it.
            guard !s.waiting, began > s.asked else { return }
            core.send(["event": "phrase", "kind": s.kind, "wav": wav.base64EncodedString(), "restart": s.restart])
            s.waiting = true
            s.restart = false
            setup = s
            return
        }
        guard ready else { return }
        count += 1
        if hud.asking, began > asked { fresh.insert(count) } // words begun before the question can't answer it
        core.send(["event": "speech", "wav": wav.base64EncodedString(), "n": count])
    }

    // The two phrases

    private struct Setup {
        var kinds: [String] // still to record, the current one first
        var restart = true, waiting = false, asked = Date()
        var kind: String { kinds[0] }
    }

    private func record(_ kinds: String...) { record(kinds) }

    private func record(_ kinds: [String]) {
        guard !kinds.isEmpty else { return }
        hud.settle(false)
        lesson = nil
        setup = Setup(kinds: kinds)
        listen()
        askPhrase(left: 3)
    }

    private func askPhrase(left: Int, note: String = "", color: NSColor = .systemBlue) {
        guard let kind = setup?.kind else { return }
        setup?.waiting = false
        setup?.asked = Date()
        Vault.mayLearn.insert("phrases")
        let what = kind == "wake" ? "Say the phrase that should wake me up" : "Now say the phrase that should make me stop"
        let hint = kind == "wake" ? "Your choice, two to six words, ordinary words work best, like “Good morning, computer”" : "Your choice, two to six words, like “That's all for now”"
        hud.show(kind == "wake" ? "sunrise.fill" : "moon.zzz.fill", left == 3 ? what : "Say it again, the same way", "\(note.isEmpty ? hint : note) · \(4 - left) of 3", color: color)
    }

    private func phrase(_ m: [String: Any], _ text: String) {
        guard setup != nil, m["kind"] as? String == setup?.kind, let left = m["left"] as? Int else { return }
        guard m["ok"] as? Bool == true else { return askPhrase(left: left, note: text, color: .systemOrange) }
        if left > 0 { return askPhrase(left: left, note: "I heard “\(text)”") }
        setup?.kinds.removeFirst()
        if setup?.kinds.isEmpty == true { setup = nil; Vault.mayLearn.remove("phrases"); hud.steady() } else { setup?.restart = true; askPhrase(left: 3) }
    }

    private func stopTeaching() {
        lesson = nil
        setup = nil
        Vault.mayLearn = []
        if !ready { mic.stop() }
        hud.steady()
        if ready { hud.dismiss() } else { hud.show("waveform.badge.exclamationmark", "LayaDive needs both phrases before it can be used", "Choose “Record My Phrases…” from its menu", color: .systemOrange, for: 5) }
    }

    @objc private func recordWake() { record("wake") }
    @objc private func recordClose() { record("close") }
    @objc private func recordMissing() { record([("wake", wakeName), ("close", closeName)].filter { $0.1.isEmpty }.map(\.0)) }

    // Learning the voice

    @objc private func teach() {
        guard enrolled || Vault.hasVoice else { return startLesson() }
        // Otherwise anyone at the keyboard could replace the owner's voice with their own.
        LAContext().evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "replace the voice LayaDive obeys") { ok, _ in
            DispatchQueue.main.async { if ok { self.startLesson() } }
        }
    }

    /// Turning the check on is free. Turning it off lets anyone who knows the phrase give commands, so that takes the owner.
    @objc private func toggleCheck() {
        if !checks { return setCheck(true) }
        LAContext().evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "let LayaDive obey any voice") { ok, _ in
            DispatchQueue.main.async { if ok { self.setCheck(false) } }
        }
    }

    private func setCheck(_ on: Bool, quietly: Bool = false) {
        Vault.checksVoice = on
        checks = Vault.checksVoice // what was really saved
        core.send(["event": "voice_check", "on": checks])
        if quietly { return }
        hud.show(checks ? "person.wave.2.fill" : "person.2.wave.2.fill", checks ? "I only obey your voice" : "I obey anyone who says the wake-up phrase", color: checks ? .systemGreen : .systemOrange, for: 3)
    }

    private func startLesson() {
        setup = nil
        lesson = []
        listen()
        prompt()
    }

    private func prompt() {
        guard let n = lesson?.count else { return }
        hud.show("person.wave.2.fill", "Say:\n“\(sentences[n])”", "\(n + 1) of \(sentences.count) · Esc to stop", color: .systemBlue)
    }

    private func learn(_ wav: Data) {
        lesson!.append(wav)
        if lesson!.count < sentences.count {
            prompt()
        } else {
            hud.steady()
            hud.show("person.wave.2.fill", "Learning your voice…", color: .systemBlue)
            Vault.mayLearn.insert("voice")
            learning = true
            core.send(["event": "enroll", "wavs": lesson!.map { $0.base64EncodedString() }])
            lesson = nil
        }
    }

    // Status

    private func status(_ m: [String: Any]) {
        guard m["event"] as? String == "status" else { return }
        let text = m["text"] as? String ?? ""
        var small = (m["of"] as? Int).flatMap { $0 > 1 ? "Step \(m["step"] as? Int ?? 1) of \($0)" : nil } ?? ""
        if let ms = m["ms"] as? Int { small += (small.isEmpty ? "" : " · ") + (ms < 1000 ? "\(ms) ms" : String(format: "%.1f s", Double(ms) / 1000)) }
        if let e = m["enrolled"] as? Bool { enrolled = e }
        if learning, ["taught", "error"].contains(m["state"] as? String) {
            learning = false
            if enrolled, m["state"] as? String == "taught" { setCheck(true, quietly: true) } // teaching it is asking for it
        }
        #if DEV
        DevChannel.log(m)
        #endif
        if let w = m["wake"] as? String { wakeName = w }
        if let c = m["close"] as? String { closeName = c }
        let state = m["state"] as? String
        switch state { // these count whatever is on screen
        case "setup": ready = false; awake = false; if setup == nil, lesson == nil { record(m["missing"] as? [String] ?? []) }
        case "ready": ready = true; awake = false; listen()
        case "awake": awake = true
        case "asleep": awake = false; DispatchQueue.global().async { Overlay.shared.hide() }
        case "phrase": phrase(m, text)
        case "error": if setup?.waiting == true { askPhrase(left: 3, note: text, color: .systemOrange); setup?.restart = true }
        default: break
        }
        item.button?.image = NSImage(systemSymbolName: awake ? "waveform.circle.fill" : ready ? "waveform" : "waveform.badge.exclamationmark", accessibilityDescription: awake ? "LayaDive, listening for commands" : "LayaDive")
        if setup != nil || lesson != nil { return }
        switch state {
        case "starting": hud.show("hourglass", text)
        case "ready": hud.show("checkmark.circle.fill", text, "Say “\(wakeName)” to start", color: .systemGreen, for: 4)
        case "taught": hud.show("checkmark.circle.fill", text, color: .systemGreen, for: 3)
        case "awake": hud.show("waveform.circle.fill", text, "Say “\(closeName)” to stop", color: .systemGreen, for: 2.5)
        case "asleep": if m["quiet"] as? Bool != true { hud.show("moon.zzz.fill", text, "Say “\(wakeName)” to start again", for: 3) }
        case "heard": hud.show("waveform", text)
        case "thinking", "working": hud.show("circle.dotted", text, small, color: .systemBlue)
        case "done" where m["ok"] as? Bool == false: hud.show("questionmark.circle.fill", text, small, color: .systemOrange, for: 5)
        case "done": hud.show("checkmark.circle.fill", text, small, color: .systemGreen, for: text.count > 60 ? 9 : 2)
        case "error": hud.show("exclamationmark.triangle.fill", text, color: .systemOrange, for: 4)
        case "idle": text.isEmpty ? hud.dismiss() : hud.show("waveform", text, for: 1.2)
        case "unverified": hud.note(text)
        case "answer":
            // A no always counts. A yes only from speech that began after the question did.
            if m["ok"] as? Bool != true { hud.settle(false, by: "voice") } else if let n = m["n"] as? Int, fresh.contains(n) { hud.settle(true, by: "voice") }
        default: break
        }
    }

    /// Called off the main thread; waits for a click or a spoken answer.
    private func confirm(_ question: String) -> Bool {
        let done = DispatchSemaphore(value: 0)
        var ok = false
        Guard.asking = true
        defer { Guard.asking = false }
        core.send(["event": "confirming", "on": true])
        DispatchQueue.main.async {
            self.fresh = []
            self.asked = Date()
            self.hud.ask(question) { ok = $0; done.signal() }
            #if DEV
            DevChannel.log(["state": "asking", "text": question])
            #endif
        }
        if done.wait(timeout: .now() + 30) == .timedOut { DispatchQueue.main.sync { hud.settle(false) } }
        core.send(["event": "confirming", "on": false])
        return ok
    }

    // Menu

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        let head = menu.addItem(withTitle: awake ? "Listening. Say “\(closeName)” to stop" : ready ? "Say “\(wakeName)” to start" : "Not ready yet", action: nil, keyEquivalent: "")
        head.isEnabled = false
        menu.addItem(.separator())
        if wakeName.isEmpty || closeName.isEmpty {
            menu.addItem(withTitle: "Record My Phrases…", action: core.running ? #selector(recordMissing) : nil, keyEquivalent: "").target = self
        } else {
            menu.addItem(withTitle: "Change Wake-Up Phrase…", action: #selector(recordWake), keyEquivalent: "").target = self
            menu.addItem(withTitle: "Change Closing Phrase…", action: #selector(recordClose), keyEquivalent: "").target = self
        }
        menu.addItem(.separator())
        let known = enrolled || Vault.hasVoice
        if known {
            let only = menu.addItem(withTitle: "Only Obey My Voice", action: #selector(toggleCheck), keyEquivalent: "")
            only.target = self
            only.state = checks ? .on : .off
            only.toolTip = "Off: anyone who says the wake-up phrase can give commands, a video included."
        }
        menu.addItem(withTitle: known ? "Teach My Voice Again…" : "Teach My Voice (Optional)…", action: #selector(teach), keyEquivalent: "").target = self
        if !Permissions.accessibility || !Permissions.screen || !Permissions.microphone {
            menu.addItem(withTitle: "Fix Permissions…", action: #selector(permissions), keyEquivalent: "").target = self
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit LayaDive", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    }

    @objc private func permissions() { DispatchQueue.global().async { Permissions.requestAll() } }
}

#if DEV
if CommandLine.arguments.contains("--check-seal") { print(Core.sealIsIntact() ? "seal intact" : "SEAL BROKEN, would not start"); exit(0) }
#endif
let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
