import AppKit

/// The small panel under the menu bar: what was heard, what is happening, and yes/no questions.
/// It never takes focus, so commands still reach the app the user is in.
final class Hud {
    private let panel: NSPanel
    private let icon = NSImageView(), label = NSTextField(wrappingLabelWithString: ""), detail = NSTextField(labelWithString: "")
    private let yes = NSButton(title: "Yes", target: nil, action: nil), no = NSButton(title: "No", target: nil, action: nil)
    private var hide: DispatchWorkItem?
    private var answer: ((Bool) -> Void)?

    init() {
        panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 420, height: 60), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        panel.level = .statusBar
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        let back = NSVisualEffectView()
        back.material = .hudWindow
        back.state = .active
        back.wantsLayer = true
        back.layer?.cornerRadius = 16
        back.layer?.masksToBounds = true
        label.font = .systemFont(ofSize: 15, weight: .medium)
        label.maximumNumberOfLines = 0 // a question must never be cut short
        label.preferredMaxLayoutWidth = 330
        detail.font = .monospacedDigitSystemFont(ofSize: 11, weight: .regular)
        detail.textColor = .secondaryLabelColor
        icon.symbolConfiguration = .init(pointSize: 20, weight: .medium)
        icon.setContentHuggingPriority(.required, for: .horizontal)
        for (b, value) in [(yes, 1), (no, 0)] { b.tag = value; b.target = self; b.action = #selector(clicked(_:)); b.bezelStyle = .rounded }
        let buttons = NSStackView(views: [no, yes])
        let text = NSStackView(views: [label, detail, buttons])
        text.orientation = .vertical
        text.alignment = .leading
        text.spacing = 4
        let row = NSStackView(views: [icon, text])
        row.spacing = 12
        row.edgeInsets = NSEdgeInsets(top: 12, left: 16, bottom: 12, right: 18)
        row.translatesAutoresizingMaskIntoConstraints = false
        back.addSubview(row)
        NSLayoutConstraint.activate([row.leadingAnchor.constraint(equalTo: back.leadingAnchor), row.trailingAnchor.constraint(equalTo: back.trailingAnchor), row.topAnchor.constraint(equalTo: back.topAnchor), row.bottomAnchor.constraint(equalTo: back.bottomAnchor)])
        panel.contentView = back
        show(nil, "", "")
        panel.orderOut(nil)
    }

    func show(_ symbol: String?, _ text: String, _ small: String = "", color: NSColor = .labelColor, for seconds: Double? = nil) {
        if answer != nil { return } // a question stays until it is answered
        layout(symbol, text, small, color, asking: false)
        hide?.cancel()
        if let seconds {
            let h = DispatchWorkItem { [weak self] in self?.panel.orderOut(nil) }
            hide = h
            DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: h)
        }
    }

    private func layout(_ symbol: String?, _ text: String, _ small: String, _ color: NSColor, asking: Bool) {
        icon.image = symbol.flatMap { NSImage(systemSymbolName: $0, accessibilityDescription: nil) }
        icon.contentTintColor = color
        label.stringValue = text
        detail.stringValue = small
        detail.isHidden = small.isEmpty
        yes.superview?.isHidden = !asking
        panel.contentView?.layoutSubtreeIfNeeded()
        let size = panel.contentView?.fittingSize ?? .zero
        guard let screen = NSScreen.main?.visibleFrame else { return }
        panel.setFrame(NSRect(x: screen.midX - size.width / 2, y: screen.maxY - size.height - 10, width: size.width, height: size.height), display: true)
        panel.orderFrontRegardless()
    }

    func level(_ v: Float) { icon.alphaValue = CGFloat(0.45 + min(0.55, v * 9)) }
    func steady() { icon.alphaValue = 1 }
    func dismiss() { if answer == nil { hide?.cancel(); panel.orderOut(nil) } }

    func ask(_ question: String, _ then: @escaping (Bool) -> Void) {
        answer?(false)
        answer = nil
        hide?.cancel()
        steady()
        layout("questionmark.circle.fill", question, "Hold right ⌘ and say “yes, go ahead” or “no”, or click", .systemOrange, asking: true)
        answer = then
    }

    var asking: Bool { answer != nil }

    /// Changes the small print under an open question.
    func note(_ text: String) { if answer != nil { detail.stringValue = text; detail.isHidden = false } }

    func settle(_ ok: Bool, by source: String = "cancel") {
        let a = answer
        #if DEV
        if a != nil { DevChannel.log(["state": "answered", "text": "\(ok ? "yes" : "no") by \(source)"]) }
        #endif
        answer = nil
        if a != nil { panel.orderOut(nil) }
        a?(ok)
    }

    @objc private func clicked(_ b: NSButton) {
        // Our own clicks never count as the user's answer.
        if NSApp.currentEvent?.cgEvent?.getIntegerValueField(.eventSourceUnixProcessID) == Int64(getpid()) { return }
        settle(b.tag == 1, by: "click")
    }
}
