import AppKit
import Carbon.HIToolbox

/// Key presses. Only the named shortcuts below exist; nothing can ask for an arbitrary key.
enum Keys {
    private static let named: [String: (String, CGEventFlags)] = [
        "copy": ("c", .maskCommand), "paste": ("v", .maskCommand), "cut": ("x", .maskCommand), "undo": ("z", .maskCommand),
        "redo": ("z", [.maskCommand, .maskShift]), "select_all": ("a", .maskCommand), "save": ("s", .maskCommand),
        "new_tab": ("t", .maskCommand), "close_tab": ("w", .maskCommand), "reopen_tab": ("t", [.maskCommand, .maskShift]),
        "refresh": ("r", .maskCommand), "new_window": ("n", .maskCommand), "new": ("n", .maskCommand), "find": ("f", .maskCommand),
        "print": ("p", .maskCommand), "zoom_in": ("+", .maskCommand), "zoom_out": ("-", .maskCommand), "bold": ("b", .maskCommand),
        "back": ("[", .maskCommand), "forward": ("]", .maskCommand),
    ]
    private static let fixed: [String: (Int, CGEventFlags)] = [
        "enter": (kVK_Return, []), "escape": (kVK_Escape, []), "space": (kVK_Space, []), "tab": (kVK_Tab, []), "delete": (kVK_Delete, []),
        "next_tab": (kVK_Tab, .maskControl), "previous_tab": (kVK_Tab, [.maskControl, .maskShift]),
    ]

    static func shortcut(_ name: String) throws {
        if let (code, flags) = fixed[name] { press(CGKeyCode(code), flags); return }
        // Safari and Finder have no key for "back" on layouts without brackets; the arrow works everywhere.
        if name == "back" || name == "forward", named[name].flatMap({ keyCode($0.0) }) == nil {
            press(CGKeyCode(name == "back" ? kVK_LeftArrow : kVK_RightArrow), .maskCommand); return
        }
        guard let (char, flags) = named[name] else { throw Fail("I don't know that shortcut") }
        guard let (code, extra) = keyCode(char) else { throw Fail("Your keyboard layout has no key for that") }
        press(code, flags.union(extra))
    }

    static func press(_ code: CGKeyCode, _ flags: CGEventFlags) {
        let source = CGEventSource(stateID: .privateState)
        for down in [true, false] {
            let e = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: down)
            e?.flags = flags
            e?.post(tap: .cghidEventTap)
        }
    }

    /// Finds the key that types `char` on the current layout: Z and Y swap places on German keyboards.
    private static func keyCode(_ char: String) -> (CGKeyCode, CGEventFlags)? {
        guard let source = TISCopyCurrentASCIICapableKeyboardLayoutInputSource()?.takeRetainedValue(),
              let raw = TISGetInputSourceProperty(source, kTISPropertyUnicodeKeyLayoutData) else { return nil }
        let data = Unmanaged<CFData>.fromOpaque(raw).takeUnretainedValue() as Data
        return data.withUnsafeBytes { buf -> (CGKeyCode, CGEventFlags)? in
            guard let layout = buf.bindMemory(to: UCKeyboardLayout.self).baseAddress else { return nil }
            for (mods, flags) in [(UInt32(0), CGEventFlags()), (UInt32(shiftKey >> 8), CGEventFlags.maskShift)] {
                for code in UInt16(0) ..< 51 {
                    var dead: UInt32 = 0, length = 0
                    var out = [UniChar](repeating: 0, count: 4)
                    UCKeyTranslate(layout, code, UInt16(kUCKeyActionDown), mods, UInt32(LMGetKbdType()),
                                   OptionBits(kUCKeyTranslateNoDeadKeysMask), &dead, 4, &length, &out)
                    if length > 0, String(utf16CodeUnits: out, count: length) == char { return (code, flags) }
                }
            }
            return nil
        }
    }

    static func type(_ text: String) throws {
        if IsSecureEventInputEnabled() { throw Fail("A password field is active, so I won't type") }
        // A line break would press Return, which sends messages and submits forms.
        let clean = text.unicodeScalars.map { CharacterSet.controlCharacters.contains($0) || CharacterSet.newlines.contains($0) ? " " : String($0) }.joined()
        let units = Array(String(clean.prefix(4000)).utf16)
        let source = CGEventSource(stateID: .privateState)
        var i = 0
        while i < units.count {
            var end = min(i + 16, units.count)
            if end < units.count, UTF16.isLeadSurrogate(units[end - 1]) { end -= 1 }
            let part = Array(units[i ..< end])
            for down in [true, false] {
                let e = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: down)
                e?.flags = []
                e?.keyboardSetUnicodeString(stringLength: part.count, unicodeString: part)
                e?.post(tap: .cghidEventTap)
            }
            i = end
            usleep(2000)
        }
    }

    /// The media and brightness keys on the keyboard's top row.
    static func special(_ key: Int32) {
        DispatchQueue.main.sync {
            for state in [0xA, 0xB] {
                NSEvent.otherEvent(with: .systemDefined, location: .zero, modifierFlags: NSEvent.ModifierFlags(rawValue: UInt(state << 8)), timestamp: 0,
                                   windowNumber: 0, context: nil, subtype: 8, data1: Int(key) << 16 | state << 8, data2: -1)?.cgEvent?.post(tap: .cghidEventTap)
            }
        }
    }
}

struct Fail: Error, CustomStringConvertible {
    let description: String
    init(_ s: String) { description = s }
}
