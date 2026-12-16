// SC-8850 の中の USB ハブ (開発機の改造、BSH4U25BK をもとにしたもの、名前 "USB2.0 HUB") を Mac から立ち上げ直させる。
// ウォッチドッグの再起動の後、サブ MCU がハブの下で認識されないことがあり (local/builds/build75 / 78 の README)、抜き差し (= ハブごと立ち上げ直す) で
// 必ず直るため、同じことをソフトでする試み。IOUSBHost の IOUSBHostDevice.reset() (ポートのリセット → つなぎ直し)。
//
//   swiftc -O tools/hwtest/usbhubreset.swift -o local/bin/usbhubreset
//   local/bin/usbhubreset [名前]        (既定 "USB2.0 HUB"、大文字小文字を区別して完全一致)
import Foundation
import IOKit
import IOUSBHost

let want = CommandLine.arguments.dropFirst().first(where: { !$0.hasPrefix("--") }) ?? "USB2.0 HUB"
var it: io_iterator_t = 0
guard IOServiceGetMatchingServices(kIOMainPortDefault, IOServiceMatching("IOUSBHostDevice"), &it) == KERN_SUCCESS else { print("見つからない"); exit(2) }
var found: io_service_t = 0
while case let s = IOIteratorNext(it), s != 0 {
    let name = IORegistryEntryCreateCFProperty(s, "USB Product Name" as CFString, kCFAllocatorDefault, 0)?.takeRetainedValue() as? String
    if name == want { found = s; break }
    IOObjectRelease(s)
}
guard found != 0 else { print("見つからない"); exit(2) }
do {
    let capture = CommandLine.arguments.contains("--capture")
    let dev = try IOUSBHostDevice(__ioService: found, options: capture ? [.deviceCapture] : [], queue: nil, interestHandler: nil)
    try dev.reset()
    print("成功")
} catch {
    print("失敗 \(error)")
    exit(1)
}
