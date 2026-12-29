// Render timestamped channel messages through Apple's General MIDI synth, offline.
import AVFoundation

struct Score: Decodable {
    let frames: Int
    let events: [[Int]]
}

func render() throws {
    let score = try JSONDecoder().decode(Score.self, from: FileHandle.standardInput.readDataToEndOfFile())
    let engine = AVAudioEngine()
    let synth = AVAudioUnitMIDIInstrument(audioComponentDescription: AudioComponentDescription(
        componentType: kAudioUnitType_MusicDevice, componentSubType: kAudioUnitSubType_DLSSynth,
        componentManufacturer: kAudioUnitManufacturer_Apple, componentFlags: 0, componentFlagsMask: 0))
    engine.attach(synth)
    let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!
    engine.connect(synth, to: engine.mainMixerNode, format: format)
    try engine.enableManualRenderingMode(.offline, format: format, maximumFrameCount: 4096)
    let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 4096)!
    let output = try AVAudioFile(forWriting: URL(fileURLWithPath: CommandLine.arguments[1]),
                                 settings: format.settings)
    try engine.start()
    defer { engine.stop() }
    var cursor = 0
    for event in score.events + [[score.frames]] {
        while cursor < event[0] {
            let count = AVAudioFrameCount(min(4096, event[0] - cursor))
            guard try engine.renderOffline(count, to: buffer) == .success,
                  buffer.frameLength == count else { throw CocoaError(.fileWriteUnknown) }
            try output.write(from: buffer)
            cursor += Int(count)
        }
        if event.count > 1 {
            let status = MusicDeviceMIDIEvent(synth.audioUnit, UInt32(event[1]), UInt32(event[2]),
                                              event.count == 4 ? UInt32(event[3]) : 0, 0)
            guard status == noErr else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(status)) }
        }
    }
}
do { try render() } catch {
    FileHandle.standardError.write(Data(String(describing: error).utf8))
    exit(1)
}
