import Foundation
import CoreMedia
import ScreenCaptureKit
import CoreGraphics
import AVFoundation

final class Output: NSObject, SCStreamOutput, @unchecked Sendable {
    let file: FileHandle
    var error: String?
    var samples = 0
    init(_ f: FileHandle) { file = f }
    func stream(_ stream: SCStream, didOutputSampleBuffer buffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .audio, buffer.isValid, buffer.numSamples > 0 else { return }
        do {
            try buffer.withAudioBufferList { list, _ in
                guard list.count == 2, list[0].mNumberChannels == 1, list[1].mNumberChannels == 1,
                      let l = list[0].mData, let r = list[1].mData,
                      list[0].mDataByteSize == buffer.numSamples*4, list[1].mDataByteSize == buffer.numSamples*4 else {
                    error = "Expected stereo planar float data"; return
                }
                var data = [Float](repeating:0,count:buffer.numSamples*2)
                for i in 0..<buffer.numSamples {
                    data[2*i] = l.load(fromByteOffset:i*4, as:Float.self)
                    data[2*i+1] = r.load(fromByteOffset:i*4, as:Float.self)
                }
                try data.withUnsafeBytes { try file.write(contentsOf:Data($0)) }
                samples += buffer.numSamples
            }
        } catch { self.error = String(describing:error) }
    }
}
@main struct Capture {
    static func fail(_ msg: String) -> Never {
        FileHandle.standardError.write(Data((msg+"\n").utf8));exit(1)
    }
    static func main() async {
        guard CommandLine.arguments.count == 4, let pid=Int32(CommandLine.arguments[1]),
              let timeout=Double(CommandLine.arguments[3]), timeout > 0, timeout <= 1805 else { fail("Invalid arguments") }
        guard CGPreflightScreenCaptureAccess() else { fail("Screen and system audio recording permission required") }
        do {
            let content = try await SCShareableContent.excludingDesktopWindows(true,onScreenWindowsOnly:false)
            let apps = content.applications.filter { $0.processID == pid && ["com.apple.logic10","com.apple.mobilelogic"].contains($0.bundleIdentifier) }
            guard apps.count == 1, let display=content.displays.first else { fail("No unique Logic process") }
            let filter=SCContentFilter(display:display,including:apps,exceptingWindows:[])
            let cfg=SCStreamConfiguration()
            cfg.capturesAudio=true;cfg.sampleRate=48000;cfg.channelCount=2
            cfg.width=16;cfg.height=16;cfg.minimumFrameInterval=CMTime(value:1,timescale:1);cfg.showsCursor=false
            let queue=DispatchQueue(label:"logic-audio")
            let stream=SCStream(filter:filter,configuration:cfg,delegate:nil)
            let sink=Output(try FileHandle(forWritingTo:URL(fileURLWithPath:CommandLine.arguments[2])))
            try stream.addStreamOutput(sink,type:.audio,sampleHandlerQueue:queue)
            try await stream.startCapture()
            print("READY");fflush(stdout)
            try await Task.sleep(nanoseconds:UInt64(timeout*1e9))
            try await stream.stopCapture()
            queue.sync {}
            try sink.file.close()
            if let error=sink.error { fail(error) }
            print(sink.samples)
        } catch { fail(String(describing:error)) }
    }
}
