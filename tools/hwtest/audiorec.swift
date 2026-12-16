// 音声の入力を CoreAudio の AudioQueue で直接録る (2026-10-22、第 112 回)。
// ffmpeg の avfoundation で EDIROL SD-90 を録ると、サンプルのかたまりが落ちて時間が約 15 % 詰まった (要求 6 秒で 5.0 秒しか録れない)。
// 機器の名前 (一部でよい) で選び、機器の今の速さ・2 チャンネルの float32 で受けて、WAV (32 ビット float) に書く。
//
//   local/bin/audiorec "EDIROL SD-90" 秒 OUT.wav
//
// 録り始めたら標準出力に "start" を出す (呼ぶ側はそれを待ってから刺激を流せる)。
import AudioToolbox
import CoreAudio
import Foundation

func deviceList() -> [(AudioDeviceID, String, String)] {
    var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices, mScope: kAudioObjectPropertyScopeGlobal,
                                          mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size)
    var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
    AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids)
    var out: [(AudioDeviceID, String, String)] = []
    for id in ids {
        func str(_ sel: AudioObjectPropertySelector) -> String {
            var a = AudioObjectPropertyAddress(mSelector: sel, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
            var s: Unmanaged<CFString>?
            var sz = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
            AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &s)
            return (s?.takeRetainedValue() as String?) ?? ""
        }
        // 入力のチャンネルがある機器だけ
        var a = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreams, mScope: kAudioDevicePropertyScopeInput,
                                           mElement: kAudioObjectPropertyElementMain)
        var sz: UInt32 = 0
        AudioObjectGetPropertyDataSize(id, &a, 0, nil, &sz)
        if sz > 0 { out.append((id, str(kAudioObjectPropertyName), str(kAudioDevicePropertyDeviceUID))) }
    }
    return out
}

func nominalRate(_ id: AudioDeviceID) -> Double {
    var a = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyNominalSampleRate, mScope: kAudioObjectPropertyScopeGlobal,
                                       mElement: kAudioObjectPropertyElementMain)
    var r: Float64 = 0
    var sz = UInt32(MemoryLayout<Float64>.size)
    AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &r)
    return r
}

let args = CommandLine.arguments
guard args.count == 4, let secs = Double(args[2]) else {
    FileHandle.standardError.write("使い方: audiorec 機器の名前 秒 OUT.wav\n".data(using: .utf8)!)
    exit(2)
}
guard let dev = deviceList().first(where: { $0.1.contains(args[1]) }) else {
    FileHandle.standardError.write("見つからない\n".data(using: .utf8)!)
    exit(1)
}
let rate = nominalRate(dev.0)
var fmt = AudioStreamBasicDescription(mSampleRate: rate, mFormatID: kAudioFormatLinearPCM,
                                      mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked,
                                      mBytesPerPacket: 8, mFramesPerPacket: 1, mBytesPerFrame: 8, mChannelsPerFrame: 2,
                                      mBitsPerChannel: 32, mReserved: 0)
final class Sink { var data = Data(); var frames = 0; var want = 0; var done = false }
let sink = Sink()
sink.want = Int(secs * rate)
let ctx = Unmanaged.passUnretained(sink).toOpaque()
var queue: AudioQueueRef?
let cb: AudioQueueInputCallback = { user, q, buf, _, _, _ in
    let s = Unmanaged<Sink>.fromOpaque(user!).takeUnretainedValue()
    if !s.done {
        s.data.append(buf.pointee.mAudioData.assumingMemoryBound(to: UInt8.self), count: Int(buf.pointee.mAudioDataByteSize))
        s.frames += Int(buf.pointee.mAudioDataByteSize) / 8
        if s.frames >= s.want { s.done = true }
    }
    AudioQueueEnqueueBuffer(q, buf, 0, nil)
}
var st = AudioQueueNewInput(&fmt, cb, ctx, nil, nil, 0, &queue)
guard st == 0, let q = queue else { print("失敗 \(st)"); exit(1) }
var uid = dev.2 as CFString
st = AudioQueueSetProperty(q, kAudioQueueProperty_CurrentDevice, &uid, UInt32(MemoryLayout<CFString>.size))
guard st == 0 else { print("失敗 \(st)"); exit(1) }
for _ in 0..<8 {
    var b: AudioQueueBufferRef?
    AudioQueueAllocateBuffer(q, UInt32(rate / 20) * 8, &b)   // 50 ms ずつ
    AudioQueueEnqueueBuffer(q, b!, 0, nil)
}
AudioQueueStart(q, nil)
print("start"); fflush(stdout)
while !sink.done { CFRunLoopRunInMode(.defaultMode, 0.05, false) }
AudioQueueStop(q, true)
let body = sink.data.prefix(sink.want * 8)
var wav = Data()
func u32(_ v: UInt32) { var x = v.littleEndian; wav.append(Data(bytes: &x, count: 4)) }
func u16(_ v: UInt16) { var x = v.littleEndian; wav.append(Data(bytes: &x, count: 2)) }
wav.append("RIFF".data(using: .ascii)!); u32(UInt32(36 + body.count)); wav.append("WAVE".data(using: .ascii)!)
wav.append("fmt ".data(using: .ascii)!); u32(16); u16(3); u16(2); u32(UInt32(rate)); u32(UInt32(rate) * 8); u16(8); u16(32)
wav.append("data".data(using: .ascii)!); u32(UInt32(body.count)); wav.append(body)
try! wav.write(to: URL(fileURLWithPath: args[3]))
print("\(Double(body.count / 8) / rate) s at \(Int(rate)) Hz")
