// Sends MIDI messages (SysEx included) to a CoreMIDI destination and prints everything the matching sources send back,
// for checks that need the SC-8850's replies (RQ1 -> DT1) or the messages its panel sends ([DEC]+[INC]).
//
//   swiftc -O tools/hwtest/sysexio.swift -o local/bin/sysexio
//   local/bin/sysexio --list
//   local/bin/sysexio "Part A" "F0 41 10 42 11 40 11 14 00 00 01 1A F7" wait:300 "..." [listen:SECONDS]
//   local/bin/sysexio "Part A" listen:120            (only listen: press buttons on the module)
//   (sending starts 0.6 s after the ports connect: see 'settle' below)
//
// A message argument is hex bytes (spaces optional); 'rq1:aa aa aa:n' builds a Roland GS RQ1 (device 10, model 42) with
// the checksum, 'dt1:aa aa aa:dd ..' a DT1. 'wait:ms' pauses. Replies come from every source whose name contains "SC-8850"
// (or the text after --from), printed as 'IN <source> <hex>' with Roland DT1 decoded as 'DT1 aa aa aa = dd ..'.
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
            if b == 0xF8 || b == 0xFE { continue }               // clock / active sensing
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
    MIDIPortConnectSource(inp, s, UnsafeMutableRawPointer(bitPattern: UInt(s)))   // the source as the refCon: named in the output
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
// CoreMIDI holds a new client's traffic for about 0.45 s (the MIDI-CI discovery macOS sends to every destination when
// ports connect): input arrives late, and output sent then can be dropped when the process ends before it goes out.
// Wait that out before sending ('settle:SECONDS' first changes it; settle:0 sends at once).
var settle = 0.6
if let a = args.dropFirst().first, a.hasPrefix("settle:") { settle = Double(a.dropFirst(7))! }
Thread.sleep(forTimeInterval: settle)
for a in args.dropFirst() {
    if a.hasPrefix("settle:") { continue }
    if a.hasPrefix("wait:") { Thread.sleep(forTimeInterval: Double(a.dropFirst(5))! / 1000); continue }
    if a.hasPrefix("listen:") { listen = Double(a.dropFirst(7))!; continue }
    if a.hasPrefix("#") { print(a); continue }                     // a comment to the log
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
