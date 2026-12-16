// CoreMIDI の接続を張ったまま、標準入力の 1 行 (16 進のバイト列) ごとに送り、受けた SysEx を 1 通ずつ標準出力へ書く。
// sysexio を命令ごとに起動し直すと SysEx が落ちる・0.45 s 待たされる (CoreMIDI と MIDI-CI) ので、長いやり取り
// (tools/firmware/sc8850_romdump_recv.py の ROM の吸い出し) はこれを 1 つ起動して使う。
//
//   swiftc -O tools/hwtest/midistream.swift -o local/bin/midistream
//   local/bin/midistream "Part A"          (標準入力: "F0 41 ... F7" を 1 行ずつ、"q" で終わり)
//
// 出力: 接続が落ち着いたら "READY"、受けた SysEx ごとに "IN <16 進>"。送り先は名前に引数を含むもの、
// 受け取りは名前に "SC-8850" (--from で変更) を含むすべての送り元。
import CoreMIDI
import Foundation

func name(_ e: MIDIEndpointRef) -> String {
    var n: Unmanaged<CFString>?
    MIDIObjectGetStringProperty(e, kMIDIPropertyDisplayName, &n)
    return (n?.takeRetainedValue() as String?) ?? "?"
}
var args = Array(CommandLine.arguments.dropFirst())
var from = "SC-8850"
if let i = args.firstIndex(of: "--from"), i + 1 < args.count { from = args[i + 1]; args.removeSubrange(i...(i + 1)) }
let destinations = (0..<MIDIGetNumberOfDestinations()).map { MIDIGetDestination($0) }
let sources = (0..<MIDIGetNumberOfSources()).map { MIDIGetSource($0) }
guard let want = args.first, let dest = destinations.first(where: { name($0).lowercased().contains(want.lowercased()) }) else {
    print("見つからない"); exit(1)
}

var client = MIDIClientRef(), out = MIDIPortRef(), inp = MIDIPortRef()
MIDIClientCreate("midistream" as CFString, nil, nil, &client)
MIDIOutputPortCreate(client, "out" as CFString, &out)
var pending: [MIDIEndpointRef: [UInt8]] = [:]
let lock = NSLock()
let hexDigits = Array("0123456789ABCDEF".utf8)

// 受けた SysEx を 1 行に (速さのため String(format:) を使わない)
func emit(_ b: [UInt8]) {
    var line = [UInt8]("IN ".utf8)
    line.reserveCapacity(3 + b.count * 2 + 1)
    for x in b { line.append(hexDigits[Int(x >> 4)]); line.append(hexDigits[Int(x & 15)]) }
    line.append(10)
    line.withUnsafeBufferPointer { p in _ = fwrite(p.baseAddress, 1, p.count, stdout) }
    fflush(stdout)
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

MIDIInputPortCreateWithBlock(client, "in" as CFString, &inp) { list, src in
    let s = MIDIEndpointRef(UInt(bitPattern: src))
    lock.lock()
    var buf = pending[s] ?? []
    forEachPacket(list) { raw in
        for b in raw {
            if b == 0xF0 { buf = [b]; continue }
            if buf.isEmpty { continue }                       // SysEx の外 (チャンネル・メッセージなど) は捨てる
            if b & 0x80 != 0 && b != 0xF7 { if b >= 0xF8 { continue }; buf = []; continue }
            buf.append(b)
            if b == 0xF7 { emit(buf); buf = [] }
        }
    }
    pending[s] = buf
    lock.unlock()
}
for s in sources where name(s).lowercased().contains(from.lowercased()) {
    MIDIPortConnectSource(inp, s, UnsafeMutableRawPointer(bitPattern: UInt(s)))
}

func send(_ bytes: [UInt8]) {
    let cap = MemoryLayout<MIDIPacketList>.size + bytes.count + 64
    let raw = UnsafeMutableRawPointer.allocate(byteCount: cap, alignment: 8)
    defer { raw.deallocate() }
    let pl = raw.bindMemory(to: MIDIPacketList.self, capacity: 1)
    var p = MIDIPacketListInit(pl)
    p = MIDIPacketListAdd(pl, cap, p, 0, bytes.count, bytes)
    MIDISend(out, dest, pl)
}

// MIDI-CI の保留 (接続直後の約 0.45 s) が明けるまで待ってから受け付ける
Thread.sleep(forTimeInterval: 0.6)
print("READY"); fflush(stdout)
Thread.detachNewThread {
    while let line = readLine() {
        let t = line.replacingOccurrences(of: " ", with: "")
        if t == "q" { exit(0) }
        if t.isEmpty || t.count % 2 != 0 { continue }
        var b: [UInt8] = []
        var i = t.startIndex
        while i < t.endIndex {
            let j = t.index(i, offsetBy: 2)
            if let v = UInt8(t[i..<j], radix: 16) { b.append(v) }
            i = j
        }
        send(b)
    }
    exit(0)
}
RunLoop.main.run()
