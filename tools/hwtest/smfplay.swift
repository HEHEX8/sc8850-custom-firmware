// Plays a Standard MIDI File (format 0 / 1) to a CoreMIDI destination, e.g. the SC-8850's class-compliant USB ports
// (Build 0019 and later): "Part A" ... "Part D", "MIDI 1", "MIDI 2". SysEx goes out as is, with no DIN pacing.
//
//   swiftc -O tools/hwtest/smfplay.swift -o local/bin/smfplay
//   local/bin/smfplay --list
//   local/bin/smfplay "Part A" local/hwtest/SC8850_RX_PORT.mid [more.mid ...]
//   local/bin/smfplay "SC-8850 Part" local/hwtest/SC8850_64CH_DEMO.mid
//
// The destinations are those whose names contain the given text (case-insensitive), in name order; a track's SMF
// MIDI Port meta event (FF 21, port n) sends it to the n-th of them (the last one if there are fewer), so
// "SC-8850 Part" plays ports 0-3 on Part A-D. Files play one after another.
import CoreMIDI
import Foundation

struct Event { let tick: Int; let order: Int; let bytes: [UInt8]; let tempo: Int?; var port = 0 }

func readSMF(_ path: String) -> (division: Int, events: [Event]) {
    guard let d = FileManager.default.contents(atPath: path) else { fatalError("cannot read \(path)") }
    let b = [UInt8](d)
    func u32(_ i: Int) -> Int { Int(b[i]) << 24 | Int(b[i + 1]) << 16 | Int(b[i + 2]) << 8 | Int(b[i + 3]) }
    func u16(_ i: Int) -> Int { Int(b[i]) << 8 | Int(b[i + 1]) }
    precondition(b.count > 14 && String(bytes: b[0..<4], encoding: .ascii) == "MThd", "not an SMF")
    let ntrk = u16(10), division = u16(12)
    precondition(division & 0x8000 == 0, "SMPTE division not supported")
    var events: [Event] = [], pos = 8 + u32(4), order = 0
    for _ in 0..<ntrk {
        precondition(String(bytes: b[pos..<pos + 4], encoding: .ascii) == "MTrk", "bad track")
        let end = pos + 8 + u32(pos + 4)
        var i = pos + 8, tick = 0, status: UInt8 = 0, port = 0
        func vlq() -> Int { var v = 0; while true { let c = b[i]; i += 1; v = v << 7 | Int(c & 0x7f); if c & 0x80 == 0 { return v } } }
        while i < end {
            tick += vlq()
            var s = b[i]
            if s & 0x80 != 0 { i += 1 } else { s = status }
            if s == 0xff {
                let type = b[i]; i += 1
                let n = vlq()
                if type == 0x51 && n == 3 { events.append(Event(tick: tick, order: order, bytes: [], tempo: Int(b[i]) << 16 | Int(b[i + 1]) << 8 | Int(b[i + 2]))) }
                if type == 0x21 && n == 1 { port = Int(b[i]) }
                i += n
            } else if s == 0xf0 || s == 0xf7 {
                let n = vlq()
                events.append(Event(tick: tick, order: order, bytes: (s == 0xf0 ? [0xf0] : []) + Array(b[i..<i + n]), tempo: nil, port: port))
                i += n
            } else {
                status = s
                let len = (s & 0xf0 == 0xc0 || s & 0xf0 == 0xd0) ? 1 : 2
                events.append(Event(tick: tick, order: order, bytes: [s] + Array(b[i..<i + len]), tempo: nil, port: port))
                i += len
            }
            order += 1
        }
        pos = end
    }
    events.sort { ($0.tick, $0.order) < ($1.tick, $1.order) }
    return (division, events)
}

func destinations() -> [(MIDIEndpointRef, String)] {
    (0..<MIDIGetNumberOfDestinations()).map { i in
        let e = MIDIGetDestination(i)
        var name: Unmanaged<CFString>?
        MIDIObjectGetStringProperty(e, kMIDIPropertyDisplayName, &name)
        return (e, (name?.takeRetainedValue() as String?) ?? "?")
    }
}

let args = Array(CommandLine.arguments.dropFirst())
if args.isEmpty || args[0] == "--list" {
    for (_, n) in destinations() { print(n) }
    exit(0)
}
let dests = destinations().filter { $0.1.lowercased().contains(args[0].lowercased()) }.sorted { $0.1 < $1.1 }
guard !dests.isEmpty else { print("no destination matching \(args[0]); --list shows them"); exit(1) }
var client = MIDIClientRef(), port = MIDIPortRef()
MIDIClientCreate("smfplay" as CFString, nil, nil, &client)
MIDIOutputPortCreate(client, "out" as CFString, &port)

func send(_ bytes: [UInt8], to dest: MIDIEndpointRef, at time: MIDITimeStamp = 0) {
    let cap = MemoryLayout<MIDIPacketList>.size + bytes.count + 64
    let raw = UnsafeMutableRawPointer.allocate(byteCount: cap, alignment: 8)
    defer { raw.deallocate() }
    let pl = raw.bindMemory(to: MIDIPacketList.self, capacity: 1)
    var p = MIDIPacketListInit(pl)
    p = MIDIPacketListAdd(pl, cap, p, time, bytes.count, bytes)
    MIDISend(port, dest, pl)
}

// Events go out with CoreMIDI timestamps a little ahead (LOOKAHEAD), so the MIDI server and the driver send each at its
// time instead of whenever this thread wakes up (a late wake used to send everything due at once, in a burst).
// CoreMIDI holds a new client's traffic for about 0.45 s (the MIDI-CI discovery when ports connect): start after it.
var timebase = mach_timebase_info_data_t()
mach_timebase_info(&timebase)
func hostTicks(_ s: Double) -> UInt64 { UInt64(s * 1e9 * Double(timebase.denom) / Double(timebase.numer)) }
let LOOKAHEAD = 0.05
Thread.sleep(forTimeInterval: 0.6)
for path in args.dropFirst() {
    let (division, events) = readSMF(path)
    let ports = Set(events.map(\.port)).sorted()
    print("\(path): \(events.count) events -> " + ports.map { "port \($0): \(dests[min($0, dests.count - 1)].1)" }.joined(separator: ", "))
    var tempo = 500000, lastTick = 0, t = 0.0
    let start = Date(), host0 = mach_absolute_time() + hostTicks(LOOKAHEAD)
    for e in events {
        t += Double(e.tick - lastTick) * Double(tempo) / Double(division) / 1e6
        lastTick = e.tick
        if let nt = e.tempo { tempo = nt; continue }
        let wait = t - LOOKAHEAD - Date().timeIntervalSince(start)
        if wait > 0 { Thread.sleep(forTimeInterval: wait) }
        send(e.bytes, to: dests[min(e.port, dests.count - 1)].0, at: host0 + hostTicks(t))
    }
    Thread.sleep(forTimeInterval: 0.5 + LOOKAHEAD)
}
