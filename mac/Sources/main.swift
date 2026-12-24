import AppKit
import AVFoundation
import LocalAuthentication

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private let core = Core(), mic = Mic(), hud = Hud(), speaker = AVSpeechSynthesizer()
    private var item: NSStatusItem!
    private var monitors: [Any] = []
    private var held = false, enrolled = false, ready = false, checks = true, learning = false
    private var handsFree = false, asked = Date.distantPast, talking = Date.distantPast, heardSinceAsk = false
    private var lesson: [Data]?
    private let phrases = ["Open Safari and go to GitHub", "Close this window please", "Search for the weather this weekend", "Put this window on the left half", "Turn the volume down a little", "Click the search field and type hello"]

    func applicationDidFinishLaunching(_ note: Notification) {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        item.button?.image = NSImage(systemSymbolName: "waveform", accessibilityDescription: "LayaDive")
        let menu = NSMenu()
        menu.delegate = self
        item.menu = menu
        mic.onLevel = { [weak self] v in if self?.held == true { self?.hud.level(v) } }
        mic.onPhrase = { [weak self] wav in self?.core.send(["event": "speech", "wav": wav.base64EncodedString(), "wake": true]) }
        core.onStatus = { [weak self] m in self?.status(m) }
        core.onExit = { [weak self] in self?.ready = false; self?.hud.show("xmark.octagon.fill", "LayaDive's core stopped", "Quit and open it again", color: .systemRed) }
        core.actions.confirm = { [weak self] q in self?.confirm(q) ?? false }
        // Right Command, watched but never swallowed. Any other key while it is down cancels, so shortcuts still work.
        let watch: (NSEvent) -> Void = { [weak self] e in self?.key(e) }
        monitors = [NSEvent.addGlobalMonitorForEvents(matching: [.flagsChanged, .keyDown], handler: watch) as Any,
                    NSEvent.addLocalMonitorForEvents(matching: [.flagsChanged, .keyDown]) { watch($0); return $0 } as Any]
        watchLock()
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
            DevChannel.spoke = { DispatchQueue.main.sync { self.heardSinceAsk = true } }
            DevChannel.open(self.core)
            #endif
        }
    }

    /// Hands-free listening stops while the screen is locked.
    private func watchLock() {
        for (name, locked) in [("com.apple.screenIsLocked", true), ("com.apple.screenIsUnlocked", false)] {
            DistributedNotificationCenter.default().addObserver(forName: .init(name), object: nil, queue: .main) { [weak self] _ in
                guard let self else { return }
                if locked { held = false; mic.stop(); hud.settle(false) } else { resumeHandsFree() }
            }
        }
    }

    func applicationWillTerminate(_ note: Notification) { mic.stop(); core.stop() }

    // Talking

    private func key(_ e: NSEvent) {
        if e.type == .keyDown {
            // LayaDive's own typing must not cancel what the user is saying, nor its own Escape the steps after it.
            if e.cgEvent?.getIntegerValueField(.eventSourceUnixProcessID) == Int64(getpid()) { return }
            if lesson != nil {
                held = false; mic.stop(); hud.steady()
                if e.keyCode == 53 { lesson = nil; hud.dismiss(); resumeHandsFree() } else { prompt() }
                return
            }
            if held { held = false; mic.stop(); hud.steady(); hud.dismiss(); resumeHandsFree() }
            if e.keyCode == 53 { core.send(["event": "cancel"]); hud.settle(false); DispatchQueue.global().async { Overlay.shared.hide() } }
            return
        }
        // Right Command. While a question is open there is nothing else to press it for, so left works too.
        guard e.keyCode == 54 || (e.keyCode == 55 && (hud.asking || held)) else { return }
        let down = e.modifierFlags.contains(.command) && e.modifierFlags.rawValue & (e.keyCode == 54 ? 0x10 : 0x08) != 0
        #if DEV
        DevChannel.log(["state": "key", "text": "\(e.keyCode) \(down ? "down" : "up")"])
        #endif
        if down, !held { begin() } else if !down, held { finish() }
    }

    private func begin() {
        guard ready || lesson != nil else { return }
        speaker.stopSpeaking(at: .immediate)
        do {
            try mic.start()
            held = true
            talking = Date()
            hud.note("Listening…")
            hud.show("mic.fill", lesson.map { "Say: “\(phrases[$0.count])”" } ?? "Listening", color: .systemRed)
        } catch { hud.show("mic.slash.fill", "\(error)", color: .systemRed, for: 3) }
    }

    private func finish() {
        held = false
        hud.steady()
        let wav = mic.stop()
        resumeHandsFree()
        #if DEV
        DevChannel.log(["state": "recorded", "text": "\(wav?.count ?? 0) bytes, loudest \(mic.loudest) of 32767, \(mic.source), first sound after \(mic.firstSound) ms, permission \(AVCaptureDevice.authorizationStatus(for: .audio).rawValue)"])
        #endif
        hud.note(wav == nil ? "That was too short. Keep ⌘ held while you say “yes, go ahead”" : "Checking…")
        if wav != nil, mic.loudest < 30 {
            hud.note("\(mic.source) gave only silence")
            hud.show("mic.slash.fill", "\(mic.source) gave only silence", "Check System Settings > Sound > Input", color: .systemOrange, for: 5)
            return
        }
        guard let wav else { hud.show("mic", lesson == nil ? "Hold right ⌘ while you speak" : "That was too short, try again", for: 2); return }
        if lesson != nil { learn(wav); return }
        heardSinceAsk = hud.asking && talking > asked // words begun before the question can't answer it
        core.send(["event": "speech", "wav": wav.base64EncodedString()])
    }

    private func resumeHandsFree() { if handsFree { try? mic.start(handsFree: true) } }

    // Learning the voice

    @objc private func teach() {
        guard enrolled || Vault.hasVoice else { return startLesson() }
        // Otherwise anyone at the keyboard could replace the owner's voice with their own.
        LAContext().evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "replace the voice LayaDive obeys") { ok, _ in
            DispatchQueue.main.async { if ok { self.startLesson() } }
        }
    }

    /// Turning the check on is free. Turning it off lets anyone holding the key give commands, so that takes the owner.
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
        if !checks, handsFree { toggleHandsFree() } // an open microphone is only for a voice we know
        if quietly { return }
        hud.show(checks ? "person.wave.2.fill" : "person.2.wave.2.fill", checks ? "I only obey your voice" : "I obey anyone who holds right ⌘", color: checks ? .systemGreen : .systemOrange, for: 3)
    }

    private func startLesson() {
        lesson = []
        prompt()
    }

    private func prompt() {
        guard let n = lesson?.count else { return }
        hud.show("person.wave.2.fill", "Hold right ⌘ and say:\n“\(phrases[n])”", "\(n + 1) of \(phrases.count) · Esc to stop", color: .systemBlue)
    }

    private func learn(_ wav: Data) {
        lesson!.append(wav)
        if lesson!.count < phrases.count {
            prompt()
        } else {
            hud.show("person.wave.2.fill", "Learning your voice…", color: .systemBlue)
            Vault.mayLearn = true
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
        if learning, ["ready", "error"].contains(m["state"] as? String) {
            learning = false
            if enrolled, m["state"] as? String == "ready" { setCheck(true, quietly: true) } // teaching it is asking for it
        }
        #if DEV
        DevChannel.log(m)
        #endif
        if held || lesson != nil { return }
        switch m["state"] as? String {
        case "starting": hud.show("hourglass", text)
        case "ready": ready = true; hud.show("checkmark.circle.fill", text, "Hold right ⌘ and speak", color: .systemGreen, for: 3)
        case "heard": hud.show("waveform", text)
        case "thinking", "working": hud.show("circle.dotted", text, small, color: .systemBlue)
        case "done": hud.show("checkmark.circle.fill", text, small, color: .systemGreen, for: text.count > 60 ? 9 : 2)
        case "error": hud.show("exclamationmark.triangle.fill", text, color: .systemOrange, for: 4)
        case "idle": text.isEmpty ? hud.dismiss() : hud.show("waveform", text, for: 1.2)
        case "unverified": hud.note(text)
        case "answer": if heardSinceAsk { hud.settle(m["ok"] as? Bool ?? false, by: "voice") } // only speech from after the question counts
        default: break
        }
        if m["say"] as? Bool == true, !text.isEmpty { speaker.speak(AVSpeechUtterance(string: String(text.prefix(400)))) }
    }

    /// Called off the main thread; waits for a click or a spoken answer.
    private func confirm(_ question: String) -> Bool {
        let done = DispatchSemaphore(value: 0)
        var ok = false
        Guard.asking = true
        defer { Guard.asking = false }
        core.send(["event": "confirming", "on": true])
        DispatchQueue.main.async {
            self.heardSinceAsk = false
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
        let head = menu.addItem(withTitle: ready ? "Hold right ⌘ and speak" : "Not ready yet", action: nil, keyEquivalent: "")
        head.isEnabled = false
        menu.addItem(.separator())
        let known = enrolled || Vault.hasVoice
        if known {
            let only = menu.addItem(withTitle: "Only Obey My Voice", action: #selector(toggleCheck), keyEquivalent: "")
            only.target = self
            only.state = checks ? .on : .off
            only.toolTip = "Off: anyone who holds right ⌘ can give commands."
        }
        menu.addItem(withTitle: known ? "Teach My Voice Again…" : "Teach My Voice (Optional)…", action: #selector(teach), keyEquivalent: "").target = self
        let free = menu.addItem(withTitle: "Hands-Free: Say “Computer, …”", action: enrolled && checks ? #selector(toggleHandsFree) : nil, keyEquivalent: "")
        free.target = self
        free.state = handsFree ? .on : .off
        free.toolTip = "Keeps the microphone on. Needs “Only Obey My Voice”, so your voice has to be taught first."
        if !Permissions.accessibility || !Permissions.screen || !Permissions.microphone {
            menu.addItem(withTitle: "Fix Permissions…", action: #selector(permissions), keyEquivalent: "").target = self
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit LayaDive", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    }

    @objc private func toggleHandsFree() {
        handsFree.toggle()
        if handsFree { do { try mic.start(handsFree: true) } catch { handsFree = false } } else { mic.stop() }
        item.button?.image = NSImage(systemSymbolName: handsFree ? "waveform.badge.mic" : "waveform", accessibilityDescription: "LayaDive")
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
