import AVFoundation
import CoreAudio // names of the transport types

/// Listens at 16 kHz mono for as long as the app runs and the Mac is unlocked, and cuts what it hears
/// into phrases. Audio stays in memory, and everything but the phrase being spoken is dropped at once.
final class Mic: NSObject, AVCaptureAudioDataOutputSampleBufferDelegate {
    var onLevel: (Float) -> Void = { _ in }
    var onPhrase: (Data, Date) -> Void = { _, _ in } // the sound, and when it began
    var onSilence: () -> Void = {} // the microphone is on but gives nothing at all
    private var session: AVCaptureSession?
    private let control = DispatchQueue(label: "dev.layadive.mic.control"), audio = DispatchQueue(label: "dev.layadive.mic.audio", qos: .userInteractive)
    private var samples: [Int16] = []
    private let lock = NSLock()
    private(set) var source = "" // the microphone it comes from
    private var speaking = 0, recent: [Bool] = [], began = Date()
    private var levels: [Float] = [], heard = 0, dead = true // `dead`: not one sample above zero yet
    private var pending: [Int16] = [], peak: Float = 0
    private static let frame = 640 // 40 ms
    private static let pause = 12 // frames
    private static let longest = 750 // 30 s

    func start() throws {
        stop()
        guard let device = Self.preferred(), let input = try? AVCaptureDeviceInput(device: device) else { throw Fail("No microphone found") }
        let s = AVCaptureSession(), out = AVCaptureAudioDataOutput()
        out.audioSettings = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 16000, AVNumberOfChannelsKey: 1, AVLinearPCMBitDepthKey: 16,
                             AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false, AVLinearPCMIsNonInterleaved: false]
        out.setSampleBufferDelegate(self, queue: audio)
        guard s.canAddInput(input), s.canAddOutput(out) else { throw Fail("\(device.localizedName) is not available") }
        s.addInput(input)
        s.addOutput(out)
        source = device.localizedName
        lock.lock(); samples = []; speaking = 0; levels = []; pending = []; heard = 0; dead = true; session = s; lock.unlock()
        control.async { s.startRunning() }
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput buffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard let block = CMSampleBufferGetDataBuffer(buffer) else { return }
        var new = [Int16](repeating: 0, count: CMBlockBufferGetDataLength(block) / 2)
        guard !new.isEmpty, CMBlockBufferCopyDataBytes(block, atOffset: 0, dataLength: new.count * 2, destination: &new) == noErr else { return }
        lock.lock()
        let current = session?.outputs.contains(output) == true // not a late buffer from before a restart
        lock.unlock()
        if current { take(new) }
    }

    /// The system's microphone, unless that is a Bluetooth headset. Opening one of those takes a second,
    /// drops its music to call quality, and yields silence while a phone is using it.
    static func preferred() -> AVCaptureDevice? {
        let current = AVCaptureDevice.default(for: .audio)
        let wireless = [kAudioDeviceTransportTypeBluetooth, kAudioDeviceTransportTypeBluetoothLE].map { Int32(bitPattern: $0) }
        guard let current, wireless.contains(current.transportType) else { return current }
        let all = AVCaptureDevice.DiscoverySession(deviceTypes: [.microphone], mediaType: .audio, position: .unspecified).devices
        return all.first { $0.transportType == Int32(bitPattern: kAudioDeviceTransportTypeBuiltIn) } ?? current
    }

    private func take(_ new: [Int16]) {
        var level: Float = 0, phrases: [(Data, Date)] = [], silent = false
        lock.lock()
        heard += new.count
        if new.contains(where: { $0 != 0 }) { dead = false } else if dead, heard > 16000 * 4 { silent = true; dead = false }
        pending += new
        while pending.count >= Self.frame {
            let f = Array(pending.prefix(Self.frame))
            pending.removeFirst(Self.frame)
            var energy: Float = 0
            for s in f { energy += Float(s) * Float(s) }
            level = (energy / Float(f.count)).squareRoot() / 32768
            if let phrase = add(f, level) { phrases.append((phrase, began)) }
        }
        lock.unlock()
        DispatchQueue.main.async {
            if level > 0 { self.onLevel(level) }
            for (wav, start) in phrases { self.onPhrase(wav, start) }
            if silent { self.onSilence() }
        }
    }

    /// Takes 40 ms of sound, and returns a phrase when this ends one. The numbers were tuned on recorded levels:
    /// quiet and loud speakers, a fan, steady music and speech with short gaps.
    private func add(_ f: [Int16], _ level: Float) -> Data? {
        // The room is the quietest fifth of a second in the last six. Speech has gaps, so it doesn't raise this; steady music does.
        levels.append(level)
        if levels.count > 150 { levels.removeFirst(levels.count - 150) }
        var room = Float.infinity
        for i in stride(from: 0, through: levels.count - 5, by: 5) { room = min(room, levels[i..<i + 5].reduce(0, +) / 5) }
        var cut = max(0.0025, (room.isFinite ? room : 0) * 3)
        if speaking > 0 { cut = max(cut * 0.8, peak * 0.15) } // a phrase also ends when it gets far quieter than it was
        samples += f
        let loud = level > cut
        if loud {
            if speaking == 0 { began = Date(); peak = 0; recent = [] }
            speaking += 1
            peak = max(peak, level)
        }
        guard speaking > 0 else { return lead() }
        recent.append(loud)
        // Half a second of quiet ends it. A click or a creak in there doesn't count as speech.
        guard recent.count >= Self.pause, recent.suffix(Self.pause).filter({ $0 }).count <= 2 || recent.count > Self.longest else { return nil }
        defer { speaking = 0; _ = lead() }
        return speaking > 3 ? Self.wav(samples) : nil
    }

    /// Keeps the last 0.4 s, so the first sound of a word isn't cut off.
    private func lead() -> Data? {
        if samples.count > 6400 { samples.removeFirst(samples.count - 6400) }
        return nil
    }

    func stop() {
        lock.lock()
        if let s = session { control.async { s.stopRunning() } }
        session = nil; samples = []; pending = []; speaking = 0
        lock.unlock()
    }

    static func wav(_ s: [Int16]) -> Data {
        var d = Data()
        func u32(_ v: Int) { withUnsafeBytes(of: UInt32(v).littleEndian) { d.append(contentsOf: $0) } }
        func u16(_ v: Int) { withUnsafeBytes(of: UInt16(v).littleEndian) { d.append(contentsOf: $0) } }
        d.append(contentsOf: "RIFF".utf8); u32(36 + s.count * 2); d.append(contentsOf: "WAVEfmt ".utf8)
        u32(16); u16(1); u16(1); u32(16000); u32(32000); u16(2); u16(16)
        d.append(contentsOf: "data".utf8); u32(s.count * 2)
        s.withUnsafeBytes { d.append(contentsOf: $0) }
        return d
    }
}
