// CoreMIDI の送り先へ MIDI のメッセージ (SysEx を含む) を送り、名前の合う出口から返ってきたものをすべて出す。
// SC-8850 の返事 (RQ1 -> DT1) や、パネルが送るメッセージ ([DEC]+[INC]) が要る確かめに使う。
//
//   swiftc -O tools/hwtest/sysexio.swift -o local/bin/sysexio
//   local/bin/sysexio --list
//   local/bin/sysexio "Part A" "F0 41 10 42 11 40 11 14 00 00 01 1A F7" wait:300 "..." [listen:SECONDS]
//   local/bin/sysexio "Part A" listen:120            (聞くだけ: 本体のボタンを押す)
//   (送り始めはポートがつながってから 0.6 秒後: 下の 'settle' を見よ)
//
// メッセージの引数は 16 進のバイト (空白はあってもなくてもよい)。'rq1:aa aa aa:n' はチェックサム付きの Roland GS の RQ1
// (機器 10、モデル 42) を、'dt1:aa aa aa:dd ..' は DT1 を作る。'wait:ms' で待つ。返事は名前に "SC-8850" (または --from の後の文字)
// を含むすべての出口から受け、'IN <出口> <16 進>' の形で出す。Roland の DT1 は 'DT1 aa aa aa = dd ..' と読み解く。
import CoreMIDI
import Foundation

func name(_ e: MIDIEndpointRef) -> String {
    var n: Unmanaged<CFString>?
    MIDIObjectGetStringProperty(e, kMIDIPropertyDisplayName, &n)
    return (n?.takeRetainedValue() as String?) ?? "?"
}
let destinations = (0..<MIDIGetNumberOfDestinations()).map { MIDIGetDestination($0) }
let sources = (0..<MIDIGetNumberOfSources()).map { MIDIGetSource($0) }
var args = Array(CommandLine.arguments.dropFirst())
if args.isEmpty || args[0] == "--list" {
    print("destinations:"); destinations.forEach { print("  " + name($0)) }
    print("sources:"); sources.forEach { print("  " + name($0)) }
    exit(0)
}
var from = "SC-8850"
if let i = args.firstIndex(of: "--from"), i + 1 < args.count { from = args[i + 1]; args.removeSubrange(i...(i + 1)) }
guard let dest = destinations.first(where: { name($0).lowercased().contains(args[0].lowercased()) }) else {
    print("no destination matching \(args[0]); --list shows them"); exit(1)
}

func hex(_ s: String) -> [UInt8] {
    let t = s.replacingOccurrences(of: " ", with: "")
    return stride(from: 0, to: t.count, by: 2).map { i in
        UInt8(t[t.index(t.startIndex, offsetBy: i)..<t.index(t.startIndex, offsetBy: i + 2)], radix: 16)!
    }
}
func roland(_ cmd: UInt8, _ body: [UInt8]) -> [UInt8] {
    let sum = UInt8((128 - Int(body.reduce(0) { $0 + Int($1) }) % 128) % 128)
    return [0xF0, 0x41, 0x10, 0x42, cmd] + body + [sum, 0xF7]
}
func fmt(_ b: [UInt8]) -> String { b.map { String(format: "%02X", $0) }.joined(separator: " ") }

var client = MIDIClientRef(), out = MIDIPortRef(), inp = MIDIPortRef()
MIDIClientCreate("sysexio" as CFString, nil, nil, &client)
MIDIOutputPortCreate(client, "out" as CFString, &out)
let start = Date()
var pending: [MIDIEndpointRef: [UInt8]] = [:]
let lock = NSLock()
MIDIInputPortCreateWithBlock(client, "in" as CFString, &inp) { list, src in
    let s = MIDIEndpointRef(UInt(bitPattern: src))
    var p = list.pointee.packet
    for _ in 0..<list.pointee.numPackets {
        let bytes = withUnsafeBytes(of: p.data) { Array($0.prefix(Int(p.length))) }
        lock.lock()
        var buf = pending[s] ?? []
        for b in bytes {
            if b == 0xF8 || b == 0xFE { continue }               // クロック / アクティブ・センシング
            if b & 0x80 != 0 && b != 0xF7 && !buf.isEmpty && buf[0] != 0xF0 { emit(s, buf); buf = [] }
            if b == 0xF0 && !buf.isEmpty { emit(s, buf); buf = [] }
            buf.append(b)
            if b == 0xF7 { emit(s, buf); buf = [] }
            else if buf[0] != 0xF0 {
                let st = buf[0] & 0xF0
                let len = (st == 0xC0 || st == 0xD0) ? 2 : 3
                if buf.count >= len { emit(s, buf); buf = [] }
            }
        }
        pending[s] = buf
        lock.unlock()
        p = MIDIPacketNext(&p).pointee
    }
}
func emit(_ s: MIDIEndpointRef, _ b: [UInt8]) {
    var line = String(format: "%7.3f IN %@  %@", Date().timeIntervalSince(start), name(s), fmt(b))
    if b.count >= 11, b[0] == 0xF0, b[1] == 0x41, b[3] == 0x42, b[4] == 0x12 {
        line += "   DT1 " + fmt(Array(b[5..<8])) + " = " + fmt(Array(b[8..<(b.count - 2)]))
    }
    print(line); fflush(stdout)
}
for s in sources where name(s).lowercased().contains(from.lowercased()) {
    MIDIPortConnectSource(inp, s, UnsafeMutableRawPointer(bitPattern: UInt(s)))   // 出口を refCon に: 出力に名前を出すため
    print("listening: " + name(s))
}
print("sending to: " + name(dest))

func send(_ bytes: [UInt8]) {
    let cap = MemoryLayout<MIDIPacketList>.size + bytes.count + 64
    let raw = UnsafeMutableRawPointer.allocate(byteCount: cap, alignment: 8)
    defer { raw.deallocate() }
    let pl = raw.bindMemory(to: MIDIPacketList.self, capacity: 1)
    var p = MIDIPacketListInit(pl)
    p = MIDIPacketListAdd(pl, cap, p, 0, bytes.count, bytes)
    MIDISend(out, dest, pl)
    print(String(format: "%7.3f OUT %@", Date().timeIntervalSince(start), fmt(bytes))); fflush(stdout)
}

var listen = 1.0
// CoreMIDI は新しいクライアントの通信を約 0.45 秒止める (ポートがつながると macOS がすべての送り先へ送る MIDI-CI の探索):
// 入力は遅れて届き、その間に送った出力は、出ていく前にプロセスが終わると落ちることがある。
// 送る前にその分を待つ ('settle:秒' を最初に置くと変わる。settle:0 ならすぐ送る)。
var settle = 0.6
if let a = args.dropFirst().first, a.hasPrefix("settle:") { settle = Double(a.dropFirst(7))! }
Thread.sleep(forTimeInterval: settle)
for a in args.dropFirst() {
    if a.hasPrefix("settle:") { continue }
    if a.hasPrefix("wait:") { Thread.sleep(forTimeInterval: Double(a.dropFirst(5))! / 1000); continue }
    if a.hasPrefix("listen:") { listen = Double(a.dropFirst(7))!; continue }
    if a.hasPrefix("#") { print(a); continue }                     // 記録へのコメント
    if a.hasPrefix("rq1:") || a.hasPrefix("dt1:") {
        let f = a.split(separator: ":").map(String.init)
        let addr = hex(f[1])
        if a.hasPrefix("rq1:") {
            let n = Int(f[2])!
            send(roland(0x11, addr + [UInt8(n >> 14 & 0x7f), UInt8(n >> 7 & 0x7f), UInt8(n & 0x7f)]))
        } else {
            send(roland(0x12, addr + hex(f[2])))
        }
        Thread.sleep(forTimeInterval: 0.05)
        continue
    }
    send(hex(a))
    Thread.sleep(forTimeInterval: 0.05)
}
RunLoop.main.run(until: Date().addingTimeInterval(listen))
