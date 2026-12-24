import AppKit
import Carbon.HIToolbox

/// Key presses. Every one goes through Guard first.
enum Keys {
    /// Plain-word shortcuts and the keys macOS uses for them. Several combinations are pressed one after another.
    private static let named: [String: [String]] = [
        "copy": ["cmd c"], "paste": ["cmd v"], "cut": ["cmd x"], "undo": ["cmd z"], "redo": ["cmd shift z"], "select_all": ["cmd a"], "save": ["cmd s"],
        "new_tab": ["cmd t"], "close_tab": ["cmd w"], "reopen_tab": ["cmd shift t"], "tab_1": ["cmd 1"], "tab_2": ["cmd 2"], "tab_3": ["cmd 3"], "tab_4": ["cmd 4"],
        "tab_5": ["cmd 5"], "tab_6": ["cmd 6"], "tab_7": ["cmd 7"], "tab_8": ["cmd 8"], "last_tab": ["cmd 9"], "next_tab": ["ctrl tab"], "previous_tab": ["ctrl shift tab"],
        "refresh": ["cmd r"], "new_window": ["cmd n"], "new": ["cmd n"], "find": ["cmd f"], "find_next": ["cmd g"], "print": ["cmd p"], "address_bar": ["cmd l"], "clear_address_bar": ["cmd l", "delete"],
        "zoom_in": ["cmd +"], "zoom_out": ["cmd -"], "zoom_reset": ["cmd 0"], "bold": ["cmd b"], "italic": ["cmd i"], "underline": ["cmd u"], "settings": ["cmd ,"],
        "back": ["cmd ["], "forward": ["cmd ]"], "enter": ["enter"], "escape": ["escape"], "space": ["space"], "tab": ["tab"], "delete": ["delete"],
        "line_start": ["cmd left"], "line_end": ["cmd right"], "text_start": ["cmd up"], "text_end": ["cmd down"], "word_left": ["alt left"], "word_right": ["alt right"],
        "select_word_left": ["alt shift left"], "select_word_right": ["alt shift right"], "select_to_line_start": ["cmd shift left"], "select_to_line_end": ["cmd shift right"],
        "select_to_start": ["cmd shift up"], "select_to_end": ["cmd shift down"], "select_line": ["cmd left", "cmd shift right"],
        "delete_word": ["alt delete"], "delete_line": ["cmd left", "cmd shift right", "delete"], "new_line": ["shift enter"],
        "hide_app": ["cmd h"], "hide_others": ["cmd alt h"], "switch_app": ["cmd tab"], "spotlight": ["cmd space"], "next_space": ["ctrl right"], "previous_space": ["ctrl left"],
        "emoji": ["ctrl cmd space"], "look_up": ["ctrl cmd d"], "force_quit_menu": ["cmd alt escape"],
        "new_folder": ["cmd shift n"], "get_info": ["cmd i"], "duplicate": ["cmd d"], "trash": ["cmd delete"], "empty_trash": ["cmd shift delete"], "folder_up": ["cmd up"], "hidden_files": ["cmd shift ."],
    ]
    private static let finder: Set<String> = ["new_folder", "get_info", "duplicate", "trash", "empty_trash", "folder_up", "hidden_files"]
    /// Arrows and the keys behind fn carry these flags on a real keyboard, and macOS ignores some shortcuts without them.
    private static let arrow: CGEventFlags = [.maskSecondaryFn, .maskNumericPad]
    private static let codes: [String: (Int, CGEventFlags)] = {
        var c: [String: (Int, CGEventFlags)] = [
            "enter": (kVK_Return, []), "escape": (kVK_Escape, []), "space": (kVK_Space, []), "tab": (kVK_Tab, []), "delete": (kVK_Delete, []),
            "left": (kVK_LeftArrow, arrow), "right": (kVK_RightArrow, arrow), "up": (kVK_UpArrow, arrow), "down": (kVK_DownArrow, arrow),
            "home": (kVK_Home, .maskSecondaryFn), "end": (kVK_End, .maskSecondaryFn), "page_up": (kVK_PageUp, .maskSecondaryFn), "page_down": (kVK_PageDown, .maskSecondaryFn),
            "forward_delete": (kVK_ForwardDelete, .maskSecondaryFn),
        ]
        for (i, k) in [kVK_F1, kVK_F2, kVK_F3, kVK_F4, kVK_F5, kVK_F6, kVK_F7, kVK_F8, kVK_F9, kVK_F10, kVK_F11, kVK_F12].enumerated() { c["f\(i + 1)"] = (k, .maskSecondaryFn) }
        return c
    }()

    static func shortcut(_ name: String, times: Int = 1) throws {
        guard let combos = named[name] else { throw Fail("I don't know that shortcut") }
        if finder.contains(name), try Elements.front().bundleIdentifier != "com.apple.finder" { throw Fail("Open Finder first") }
        for _ in 0 ..< max(1, min(times, 30)) {
            for c in combos {
                // Safari and Finder have no key for "back" on layouts without brackets; the arrow works everywhere.
                if name == "back" || name == "forward", keyCode(name == "back" ? "[" : "]") == nil { try combo(["cmd", name == "back" ? "left" : "right"]) }
                else { try combo(c.split(separator: " ").map(String.init)) }
            }
        }
    }

    /// Any combination, the key last: ["cmd", "shift", "t"].
    static func combo(_ keys: [String], times: Int = 1) throws {
        guard let key = keys.last, keys.count <= 5 else { throw Fail("No key") }
        let mods = Set(keys.dropLast())
        var flags = CGEventFlags(try mods.map { m in guard let f = Pointer.flags[m] else { throw Fail("I don't know the key \(m)") }; return f })
        let code: CGKeyCode
        if let (c, extra) = codes[key] { code = CGKeyCode(c); flags.formUnion(extra) }
        else if key.count == 1, let (c, extra) = keyCode(key) { code = c; flags.formUnion(extra) }
        else { throw Fail("Your keyboard has no key for that") }
        for i in 0 ..< max(1, min(times, 30)) {
            if i > 0 { usleep(25000) }
            let before = Guard.asked
            try Guard.keys(mods, key) // every time: the first press may have changed what is in front
            press(code, flags)
            if Guard.asked != before, i + 1 < times { throw Fail("Pressed once. One yes is for one press, so say it again for the next") }
        }
        usleep(8000)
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
        try Guard.input()
        // A line break would press Return, which sends messages and submits forms.
        let clean = text.unicodeScalars.map { CharacterSet.controlCharacters.contains($0) || CharacterSet.newlines.contains($0) ? " " : String($0) }.joined()
        let units = Array(String(clean.prefix(4000)).utf16)
        let source = CGEventSource(stateID: .privateState)
        let app = try Elements.front().processIdentifier
        var i = 0
        while i < units.count {
            // A password question can pop up halfway.
            if IsSecureEventInputEnabled() || (try? Elements.front().processIdentifier) != app { throw Fail("Something else came to the front, so I stopped typing") }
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
