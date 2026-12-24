import AVFoundation
import CoreAudio // names of the transport types

/// Records speech as 16 kHz mono. The microphone is only on while a key is held, a phrase is being
/// taught, or hands-free listening is switched on. Audio stays in memory.
final class Mic: NSObject, AVCaptureAudioDataOutputSampleBufferDelegate {
    var onLevel: (Float) -> Void = { _ in }
    var onPhrase: (Data) -> Void = { _ in } // hands-free only
    private var session: AVCaptureSession?
    private let control = DispatchQueue(label: "dev.layadive.mic.control"), audio = DispatchQueue(label: "dev.layadive.mic.audio", qos: .userInteractive)
    private(set) var firstSound = 0 // ms from asking for the microphone to its first sample
    private var began = Date()
    private var samples: [Int16] = []
    private let lock = NSLock()
    private var handsFree = false
    private(set) var loudest = 0 // of the last recording: a true zero means the system gave us silence
    private(set) var source = "" // the microphone it came from
    private var floor: Float = 0.004, speaking = 0, quiet = 0

    func start(handsFree: Bool = false) throws {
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
        self.handsFree = handsFree
        began = Date()
        lock.lock(); samples = []; speaking = 0; quiet = 0; firstSound = 0; session = s; lock.unlock()
        control.async { s.startRunning() } // takes a moment, and the key handler must not wait for it
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput buffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard let block = CMSampleBufferGetDataBuffer(buffer) else { return }
        var new = [Int16](repeating: 0, count: CMBlockBufferGetDataLength(block) / 2)
        guard !new.isEmpty, CMBlockBufferCopyDataBytes(block, atOffset: 0, dataLength: new.count * 2, destination: &new) == noErr else { return }
        lock.lock()
        let current = session?.outputs.contains(output) == true // not a late buffer from a recording that has ended
        if current, firstSound == 0 { firstSound = Int(Date().timeIntervalSince(began) * 1000) }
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
        var energy: Float = 0
        for s in new { energy += Float(s) * Float(s) }
        let level: Float = (energy / Float(new.count)).squareRoot() / 32768
        var phrase: Data?
        lock.lock()
        samples += new
        if samples.count > 16000 * 60 { samples.removeFirst(samples.count - 16000 * 60) }
        if handsFree {
            let loud = level > max(0.008, floor * 3.2)
            if loud { speaking += new.count; quiet = 0 } else { quiet += new.count; floor = floor * 0.97 + level * 0.03 }
            if speaking == 0, samples.count > 6400 { samples.removeFirst(samples.count - 6400) } // 0.4 s of lead-in
            if speaking > 0, quiet > 8000 { // half a second of silence ends a phrase
                if speaking > 4000 { phrase = Self.wav(samples) }
                samples = []; speaking = 0; quiet = 0
            }
        }
        lock.unlock()
        DispatchQueue.main.async { self.onLevel(level); if let phrase { self.onPhrase(phrase) } }
    }

    /// Stops and returns what was recorded, or nil if it was too short to be speech.
    @discardableResult
    func stop() -> Data? {
        lock.lock()
        defer { samples = []; lock.unlock() }
        if let s = session { control.async { s.stopRunning() } }
        session = nil
        if !samples.isEmpty { loudest = samples.reduce(0) { max($0, abs(Int($1))) } }
        return samples.count > 4000 ? Self.wav(samples) : nil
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
