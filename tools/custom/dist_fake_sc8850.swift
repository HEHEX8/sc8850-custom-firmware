// 配布の道具 (sc8850_gNNNN.py / .exe の --dump と --din) を Mac で試すための偽の SC-8850。CoreMIDI の仮想ポートを作る:
//   送り先 "SC-8850 Part A" と送り元 "SC-8850 Part A": 吸い出しの命令 30 10 に、手元の ROM (改造ファームと同じ形) で答える
//   送り先 "Fake DIN": 届いた SysEx を "D <秒> <16 進>" で標準出力へ (起動 ROM の書き換えモードの代わり)
//
//   swiftc -O tools/custom/dist_fake_sc8850.swift -o local/bin/dist_fake_sc8850
//   local/bin/dist_fake_sc8850 BOOT.bin DATA.bin WAVE_DECODED.bin [--drop 0.05]     (標準入力が閉じると終わる)
// --drop: 返す通をこの割合で捨てる (取り直しの試験)、--gap: 通の間の µs (既定 300、実機は約 5000)
import CoreMIDI
import Foundation

var args = Array(CommandLine.arguments.dropFirst())
var drop = 0.0
var gap: UInt32 = 300
let verbose = ProcessInfo.processInfo.environment["FAKE_VERBOSE"] != nil
// 実機がつながっているときは FAKE_PART_NAME で名前を変える (道具の --port で選ぶ)
let partName = ProcessInfo.processInfo.environment["FAKE_PART_NAME"] ?? "SC-8850 Part A"
if let i = args.firstIndex(of: "--gap"), i + 1 < args.count { gap = UInt32(args[i + 1])!; args.removeSubrange(i...(i + 1)) }
if let i = args.firstIndex(of: "--drop"), i + 1 < args.count { drop = Double(args[i + 1])!; args.removeSubrange(i...(i + 1)) }
guard args.count == 3 else { print("引数"); exit(1) }
let boot = [UInt8](FileManager.default.contents(atPath: args[0])!)
let data = [UInt8](FileManager.default.contents(atPath: args[1])!)
let wave = [UInt8](FileManager.default.contents(atPath: args[2])!)
let start = Date()
var rng = SystemRandomNumberGenerator()

func busRead(_ a: Int) -> UInt8 {
    if a < boot.count { return boot[a] }
    if a >= 0xd00000 && a < 0xd00000 + data.count { return data[a - 0xd00000] }
    return 0xff
}

func sept(_ v: Int, _ n: Int) -> [UInt8] { (0..<n).reversed().map { UInt8((v >> (7 * $0)) & 0x7f) } }
func unsept(_ b: ArraySlice<UInt8>) -> Int { b.reduce(0) { $0 << 7 | Int($1) } }
func pack(_ d: [UInt8]) -> [UInt8] {
    var out: [UInt8] = []
    var i = 0
    while i < d.count {
        let g = d[i..<min(i + 7, d.count)]
        var h: UInt8 = 0
        for (k, x) in g.enumerated() { h |= ((x >> 7) & 1) << UInt8(k) }
        out.append(h)
        out += g.map { $0 & 0x7f }
        i += 7
    }
    return out
}
func reply(_ body: [UInt8]) -> [UInt8] {
    let core: [UInt8] = [0x30, 0x7f, 0x10] + body
    let sum = UInt8((128 - core.reduce(0) { $0 + Int($1) } % 128) % 128)
    return [0xf0, 0x41, 0x10, 0x45, 0x12] + core + [sum, 0xf7]
}

var client = MIDIClientRef(), src = MIDIEndpointRef(), dst = MIDIEndpointRef(), din = MIDIEndpointRef()
MIDIClientCreate("fake8850" as CFString, nil, nil, &client)
MIDISourceCreate(client, partName as CFString, &src)

func emit(_ msg: [UInt8]) {
    // 1 通を 1 つのパケットで (CoreMIDI の仮想の送り元は、SysEx を MIDIReceived の呼び出しをまたいで分けると捨てる)
    let raw = UnsafeMutableRawPointer.allocate(byteCount: msg.count + 64, alignment: 8)
    let pl = raw.bindMemory(to: MIDIPacketList.self, capacity: 1)
    let p = MIDIPacketListInit(pl)
    // 仮想の送り元では時刻 0 は「今」ではない (MIDIReceived の約束): 今の時刻を入れる
    if MIDIPacketListAdd(pl, msg.count + 64, p, mach_absolute_time(), msg.count, msg) == nil { fatalError("入らない") }
    MIDIReceived(src, pl)
    raw.deallocate()
}

func answer(_ m: [UInt8]) {
    // F0 41 10 45 12 30 10 00 src a(5) n(4) [d(2)] sum F7
    guard m.count >= 20, m[0..<8] == [0xf0, 0x41, 0x10, 0x45, 0x12, 0x30, 0x10, 0x00] else { return }
    let s = Int(m[8]), a = unsept(m[9..<14]), n = unsept(m[14..<18])
    if verbose { FileHandle.standardError.write(String(format: "Q %.3f %d %x %d\n", Date().timeIntervalSince(start), s, a, n).data(using: .utf8)!) }
    for i in 0..<n {
        var d = [UInt8](repeating: 0, count: 256)
        if s == 0 {
            for k in 0..<256 { d[k] = busRead(a + 256 * i + k) }
        } else {
            let bank = a >> 10, page = (a & 0x3ff) + i / 4
            let off = (bank >> 4) * 0x400000 + (bank & 3) * 0x100000 + page * 1024 + (i % 4) * 256   // 実機の割り当て
            for k in 0..<256 { d[k] = off + k < wave.count ? wave[off + k] : 0 }
        }
        if Double.random(in: 0..<1, using: &rng) < drop { continue }
        emit(reply([UInt8(s)] + sept(a, 5) + sept(i, 4) + pack(d) + sept(d.reduce(0) { $0 + Int($1) } & 0xffffffff, 5)))
        usleep(gap)                  // 通の間 (µs、--gap。実機は 1 通 約 5 ms)
    }
    emit(reply([0x7f] + sept(n, 4) + [0]))
    if verbose { FileHandle.standardError.write(String(format: "E %.3f\n", Date().timeIntervalSince(start)).data(using: .utf8)!) }
}

// パケット・リストの各パケットの中身 (256 バイトを超えるパケットもある: MIDIPacket を写すと data の 256 バイトで切れるので、ポインターで読む)
func forEachPacket(_ list: UnsafePointer<MIDIPacketList>, _ body: (UnsafeRawBufferPointer) -> Void) {
    let dataOffset = MemoryLayout<MIDIPacket>.offset(of: \MIDIPacket.data)!
    var p = UnsafeMutableRawPointer(mutating: list) + MemoryLayout<MIDIPacketList>.offset(of: \MIDIPacketList.packet)!
    for _ in 0..<list.pointee.numPackets {
        let pk = p.assumingMemoryBound(to: MIDIPacket.self)
        body(UnsafeRawBufferPointer(start: p + dataOffset, count: Int(pk.pointee.length)))
        p = UnsafeMutableRawPointer(MIDIPacketNext(pk))
    }
}

var pending: [UInt8] = []
var pendingDin: [UInt8] = []
func assemble(_ buf: inout [UInt8], _ bytes: UnsafeRawBufferPointer, _ done: ([UInt8]) -> Void) {
    for b in bytes {
        if b == 0xf0 { buf = [b]; continue }
        if buf.isEmpty { continue }
        buf.append(b)
        if b == 0xf7 { done(buf); buf = [] }
    }
}
MIDIDestinationCreateWithBlock(client, partName as CFString, &dst) { list, _ in
    forEachPacket(list) { raw in
        assemble(&pending, raw) { m in DispatchQueue.global().async { answer(m) } }
    }
}
MIDIDestinationCreateWithBlock(client, (ProcessInfo.processInfo.environment["FAKE_DIN_NAME"] ?? "Fake DIN") as CFString, &din) { list, _ in
    forEachPacket(list) { raw in
        assemble(&pendingDin, raw) { m in
            print(String(format: "D %.4f ", Date().timeIntervalSince(start)) + m.map { String(format: "%02X", $0) }.joined())
            fflush(stdout)
        }
    }
}
print("READY"); fflush(stdout)
Thread.detachNewThread {
    while readLine() != nil {}
    exit(0)
}
RunLoop.main.run()
