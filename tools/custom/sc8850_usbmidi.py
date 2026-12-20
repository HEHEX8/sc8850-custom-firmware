#!/usr/bin/env python3
"""SC-8850 のクラスコンプライアントの USB MIDI (改造ファーム): USB・MIDI の副 MCU のディスクリプター (descriptor) を変え、
音源を標準の USB-MIDI 機器 (Audio クラス、MIDIStreaming) として列挙させ、macOS・Windows・Linux で Roland のドライバーなしに
動かす。

ディスクリプターだけで済む訳: 副 MCU (三菱 M37640、起動時に SH がプログラム ROM 0x50674 から送るプログラム、
tools/firmware/m740_dis.py) は、もともと標準の USB-MIDI のイベントのパケット (4 バイト: cable / CIN、MIDI のバイトが最大 3 つ) を
バルクのエンドポイントと SH (Master CPU Bus Interface、DBB0 / DBB1) の間で運んでいる。Linux はずっとそのように扱ってきた
(snd-usb-audio: インターフェース 2 に QUIRK_MIDI_FIXED_ENDPOINT、6 ケーブル: Part A-D、MIDI 1、MIDI 2)。純正のディスクリプターは
インターフェース 2 に業者独自のクラス (FF / 00 / FF) を名乗るだけ (alt 0: バルク OUT 1 / IN 1、alt 1: 割り込み IN) なので、
Roland のドライバーが要る。IN のパケットは SOF ごとに 64 バイトまで 0 で埋める (副 MCU 0x0ea9) が、ホストはこれを無視する
(CIN 0)。

副 MCU の像で変えるもの (像の中の番地 = MCU の番地。ROM の位置 = 0x50674 + 番地):
  0x102f  デバイスディスクリプター (18 B): USB 1.10、クラス 0 (インターフェースの段で決める)、VID / PID 1209:0008、文字列 1 / 2、
          bcdDevice 2.00
  0x1100  新しいコード (文字列ディスクリプター)、新しいコンフィギュレーションディスクリプター、文字列ディスクリプターとその表
          (空き: 像は 0x108a から 0x7fef まで 0)
  GET_DESCRIPTOR (0x0830): コンフィギュレーションの分岐の大きさのリテラル 0x08b5 / 0x08b8 / 0x08c9 / 0x08cc と、源の
          ポインター 0x08dd / 0x08e0 を新しいディスクリプターへ向ける (送り手 0x0906 は 16 ビットで数えるので 255 B を超えてよい)。
          「ほかの種類 -> ストール」の末尾 0x08ed は文字列の処理への跳びにし、そこで種類 3 以外はすべてストールする
  0x0a1c  クラス固有の要求 (bmRequestType の種類 1) は、答えずに放っておく代わりにストールする
  0x7ffe  bcdDevice の上のバイト (起動時にデバイスディスクリプターへ写す、0x05a0): 1.00 -> 2.00

配置:
  clean (既定): インターフェース 0 = AudioControl、1 = MIDIStreaming、ほかはなし: どの OS のクラスドライバーも期待する形
          (Windows は隣り合う 2 つのオーディオのインターフェースを 1 つの機能にまとめる。不明な機器は出ない)。VID / PID は
          0582:0003 にしてはいけない。Linux に組み込みのその組の特例 (quirk) がインターフェース 0 / 1 を無視し、
          インターフェース 2 から MIDI を取るため。既定の 1209:0008 = pid.codes の試験用 PID (VID 1209 は pid.codes。0x0001-0x0010 は
          私用・試験用に空けてある。1209:8850 はほかの人のもの)。RP2040 の録音基板は CAFE:4932 で、ぶつからない。
  linux:  インターフェース 0 = AudioControl、1 = 業者独自の空き (エンドポイントなし)、2 = MIDIStreaming、--vid 0x0582 --pid 0x0003 と合わせる:
          純正の音源と同じく Linux の特例が効く。Windows はインターフェース 1 を不明な機器として出し、それをまたいで
          AC と MS をまとめないことがある。参考に残すだけ。
ケーブル (どちらの配置でも): 0-3 Part A-D、4-5 MIDI 1 / 2。Roland のドライバーと Linux の番号と同じ。ジャックの名前は文字列
ディスクリプターなので、それを読むホスト (macOS、Windows 10 以降、特例のない Linux) はポートの名前を出す。

ここのものはエミュでは試せない (エミュの副 MCU はふるまいの模型)。ディスクリプターは解釈の道具で確かめる
(--check)。実機で USB の側がだめでも、DIN の MIDI と MIDI のアップデーター (MIDI IN 2) には響かない。

    local/venv/bin/python tools/custom/sc8850_usbmidi.py --dump [--layout linux --vid 0x0582 --pid 0x0003]
    local/venv/bin/python tools/custom/sc8850_usbmidi.py IN.bin OUT.bin        (プログラム ROM の像)
    local/venv/bin/python tools/custom/sc8850_usbmidi.py --check IMAGE.bin    (当てたプログラム ROM を解釈して確かめる)
"""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401

IMG_OFF = 0x50674                 # プログラム ROM の中の副 MCU の像 (0x8000 バイト、起動時に 0x540000 へ送る)
IMG_LEN = 0x8000
DEV_DESC = 0x102f
NEW_AREA = 0x1100                 # コードとディスクリプターをここに置く
FREE_END = 0x7ff0                 # 末尾の "Roland SC-8850" 01 00

VID = 0x1209                      # pid.codes
PID = 0x0008                      # pid.codes の試験用 PID (私用)
LAYOUT = 'clean'
# 汎用版 (配布用、sc8850_build_custom.py --generic) は純正と同じ Roland の番号のまま: 試験用の pid.codes の PID は配布に使えず、
# 正式な PID はソースの公開が条件のため。構成は clean のまま (Windows に不明なデバイスを出さない)。
# 代わりに Linux では USB の MIDI が使えない (0582:0003 の決め打ちがインターフェイス 2 を探す、2026-10-12 にユーザーが承知)。
# Windows で Roland のドライバーが入っていると、番号の一致でそちらが選ばれる。
GENERIC_VID_PID = (0x0582, 0x0003)
# 2026-10-19: 開発版 (Build 系列・R 系列) も汎用版と同じこの番号にした (ユーザーの指示)。1209:0008 はこの道具の既定として残すだけ。
BCD_DEVICE = 0x0200
CABLES = ['Part A', 'Part B', 'Part C', 'Part D', 'MIDI 1', 'MIDI 2']
MANUFACTURER = 'Roland'
PRODUCT = 'SC-8850'

# パッチが頼る純正の像のバイト: 番地 -> 期待する中身
STOCK = {
    0x08b4: bytes.fromhex('a900'), 0x08b7: bytes.fromhex('a949'), 0x08c8: bytes.fromhex('3c49b3'),
    0x08cb: bytes.fromhex('3c00b4'), 0x08dc: bytes.fromhex('3c41b7'), 0x08df: bytes.fromhex('3c10b8'),
    0x08ed: bytes.fromhex('3c485960'), 0x08e2: bytes.fromhex('a5598d5501ad55014c0609'),
    0x0a1b: bytes.fromhex('4cb00a'), 0x0ab0: bytes.fromhex('60'),
    0x0902: bytes.fromhex('3c485960'), 0x7ff0: b'Roland SC-8850\x01\x00',
    DEV_DESC: bytes.fromhex('12010001ff00ff0882050300000000000001'),
    0x0475: bytes.fromhex('a2e02069054c0705'), 0x04ba: bytes.fromhex('3c63a03c05a13c'),
    0x05f7: bytes.fromhex('a00e0f053c2213'),
}

# 起動で変数を 0 にする (2026-10-18): 純正の起動列 0x0470 は JSR main → 無限ループで、その後ろの C ランタイムの初期化 0x047d
# ($a8-$cf と $015b-$01f5 を 0 に) に届かない。電源投入では困らないが、USB の書き換えや診断のリセットのウォッチドッグの再起動では
# サブ MCU の内蔵 RAM が前回の値のまま残り、USB の状態などが前回の値で始まって、3〜4 割の再起動で本体 → PC が通らなくなった
# (USB の On Line が来ない / 来ても IN が届かない、抜き差しで直る)。起動列を初期化へ飛ばし、0 にする 2 つのループの後ろ
# (0x04ba、届かない初期値のコピーの場所) に元の続き (LDX #$e0、JSR main、無限ループ) を置く。
# 実機 (Build 0072、2026-10-18) では 15 回中 5 回目で同じく失敗し、効き目は確かめられなかった: 既定では入れない (clear=True で入れる)。
CLEAR_PATCH = {0x0475: bytes.fromhex('4c7d04eaeaeaeaea'), 0x04ba: bytes.fromhex('a2e02069054c0705')}

# USB の立ち上げ順 (試し、2026-10-18): 純正の 0x05f5 は USBC ($13) を 0x22 (クロック) → 0x32 (+ DC-DC) → 0xf2 (+ FCU) の順に書く。データシート
# (4.6.2.1) の手順は DC-DC → (C+1) ms 待つ → クロック → 4 サイクル以上 → FCU で、「クロックと FCU を Ext Cap が落ち着く前に入れると偽の USB リセットを
# 検出したり、本物を取りこぼしたりする」。最初に書く値を 0x12 (DC-DC) にし、最初の待ちを 0x0e → 0x28 回に延ばす。
USBINIT_PATCH = {0x05f8: bytes.fromhex('28'), 0x05fc: bytes.fromhex('12')}   # LDY #$0e の回数 (0x05f7 の次の 1 バイト) と LDM #$22,$13 の値


def utf16_string_desc(s):
    d = s.encode('utf-16-le')
    return bytes([2 + len(d), 3]) + d


def device_descriptor(vid=VID, pid=PID):
    return struct.pack('<BBHBBBBHHHBBBB', 18, 1, 0x0110, 0, 0, 0, 8, vid, pid, BCD_DEVICE, 1, 2, 0, 1)


def config_descriptor(layout=LAYOUT, first_jack_string=3):
    """コンフィギュレーションディスクリプターと、それが使う文字列ディスクリプターの数 (番号 first_jack_string - 1 より後)。"""
    ms_if = 2 if layout == 'linux' else 1
    n_if = 3 if layout == 'linux' else 2
    jacks = b''
    out_ep_jacks, in_ep_jacks = [], []
    for k, _ in enumerate(CABLES):
        in_emb, in_ext, out_emb, out_ext = 1 + 4 * k, 2 + 4 * k, 3 + 4 * k, 4 + 4 * k
        name = first_jack_string + k
        jacks += bytes([6, 0x24, 2, 1, in_emb, name])                        # MIDI IN ジャック、内蔵 (embedded、ホスト -> 音源)
        jacks += bytes([6, 0x24, 2, 2, in_ext, 0])                           # MIDI IN ジャック、外部 (external)
        jacks += bytes([9, 0x24, 3, 1, out_emb, 1, in_ext, 1, name])         # MIDI OUT ジャック、内蔵 (音源 -> ホスト)
        jacks += bytes([9, 0x24, 3, 2, out_ext, 1, in_emb, 1, 0])            # MIDI OUT ジャック、外部
        out_ep_jacks.append(in_emb)
        in_ep_jacks.append(out_emb)
    eps = (bytes([9, 5, 0x01, 2, 64, 0, 0, 0, 0]) + bytes([4 + len(out_ep_jacks), 0x25, 1, len(out_ep_jacks)] + out_ep_jacks)
           + bytes([9, 5, 0x81, 2, 64, 0, 0, 0, 0]) + bytes([4 + len(in_ep_jacks), 0x25, 1, len(in_ep_jacks)] + in_ep_jacks))
    ms_total = 7 + len(jacks) + len(eps)                                    # USB MIDI 1.0 の例 (B.4.2) の数え方どおり
    ms = bytes([9, 4, ms_if, 0, 2, 1, 3, 0, 0]) + struct.pack('<BBBHH', 7, 0x24, 1, 0x0100, ms_total) + jacks + eps
    ac = bytes([9, 4, 0, 0, 0, 1, 1, 0, 0]) + struct.pack('<BBBHHBB', 9, 0x24, 1, 0x0100, 9, 1, ms_if)
    dummy = bytes([9, 4, 1, 0, 0, 0xff, 0, 0, 0]) if layout == 'linux' else b''
    body = ac + dummy + ms
    cfg = struct.pack('<BBHBBBBB', 9, 2, 9 + len(body), n_if, 1, 0, 0xc0, 0) + body
    return cfg, len(CABLES)


def string_descriptors():
    return [bytes([4, 3, 0x09, 0x04]), utf16_string_desc(MANUFACTURER), utf16_string_desc(PRODUCT)] + [utf16_string_desc(c) for c in CABLES]


def string_handler(strtab, nstr):
    """デバイス・コンフィギュレーション以外の種類の GET_DESCRIPTOR を扱う 740 のコード (0x08ed から A = 種類、
    $ac = 番号、$b0/$b1 = wLength で入る): strtab の表 (nstr 個のポインター) から文字列ディスクリプターを返し、ほかはストール。
    転送は純正の分岐と同じやり方で純正の送り手へ渡す ($b2 = 1 で送信中、$b3/$b4 = 長さ、$b5/$b6 = 送った量、
    $b7/$b8 = 源、$ba = 1 は wLength がディスクリプターより長いとき)。"""
    code, labels, fix = [], {}, []

    def emit(*xs):
        code.extend(xs)

    def rel(name):
        fix.append((len(code), name)); code.append(0)

    emit(0xc9, 0x03)                    # CMP #3 (STRING)
    emit(0xd0); rel('stall')            # BNE stall
    emit(0x3c, 0x40, 0x59)              # LDM #$40,IN0CSR  (SERVICED_OUT_PKT_RDY)
    emit(0xa5, 0xac)                    # LDA $ac  (番号)
    emit(0xc9, nstr)                    # CMP #nstr
    emit(0xb0); rel('stall')            # BCS stall
    emit(0x0a, 0xa8)                    # ASL A; TAY
    emit(0xb9, strtab & 0xff, strtab >> 8)            # LDA strtab,Y
    emit(0x85, 0xb7)                                   # STA $b7
    emit(0xb9, (strtab + 1) & 0xff, (strtab + 1) >> 8)  # LDA strtab+1,Y
    emit(0x85, 0xb8)                                   # STA $b8
    emit(0xa0, 0x00)                    # LDY #0
    emit(0xb1, 0xb7)                    # LDA ($b7),Y  = bLength
    emit(0x85, 0xb3)                    # STA $b3
    emit(0xa5, 0xb1)                    # LDA $b1 (wLength の上)
    emit(0xd0); rel('full')             # BNE full
    emit(0xa5, 0xb0)                    # LDA $b0 (wLength の下)
    emit(0xc5, 0xb3)                    # CMP $b3
    emit(0xf0); rel('exact')            # BEQ exact
    emit(0xb0); rel('full')             # BCS full (wLength > size)
    labels['exact'] = len(code)
    emit(0xa5, 0xb0, 0x85, 0xb3)        # LDA $b0; STA $b3  (wLength バイト送る)
    emit(0x3c, 0x00, 0xba)              # LDM #0,$ba
    emit(0x80); rel('go')               # BRA go
    labels['full'] = len(code)
    emit(0x3c, 0x01, 0xba)              # LDM #1,$ba  (ディスクリプターを送り、続いて長さ 0 のパケット)
    labels['go'] = len(code)
    emit(0x3c, 0x00, 0xb4)              # LDM #0,$b4
    emit(0x3c, 0x01, 0xb2)              # LDM #1,$b2
    emit(0x3c, 0x00, 0xb5)              # LDM #0,$b5
    emit(0x3c, 0x00, 0xb6)              # LDM #0,$b6
    emit(0x4c, 0xe2, 0x08)              # JMP $08e2  (純正: IN0CSR を読み、送り手 $0906 へ JMP)
    labels['stall'] = len(code)
    emit(0x3c, 0x48, 0x59)              # LDM #$48,IN0CSR  (SEND_STALL | SERVICED_OUT_PKT_RDY)
    emit(0x60)                          # RTS
    for pos, name in fix:
        d = labels[name] - (pos + 1)
        assert -128 <= d < 128
        code[pos] = d & 0xff
    return bytes(code)


def build(layout=LAYOUT):
    """(NEW_AREA に置く塊, cfg の番地, cfg のバイト, 文字列の処理の番地, strtab の番地, 文字列)"""
    cfg, _ = config_descriptor(layout)
    strings = string_descriptors()
    # 塊の配置: コード、cfg、文字列、表
    code_len = len(string_handler(0, len(strings)))
    cfg_at = NEW_AREA + code_len
    str_at = cfg_at + len(cfg)
    ptrs, p = [], str_at
    for s in strings:
        ptrs.append(p); p += len(s)
    strtab = p
    code = string_handler(strtab, len(strings))
    assert len(code) == code_len
    blob = code + cfg + b''.join(strings) + b''.join(struct.pack('<H', x) for x in ptrs)
    assert NEW_AREA + len(blob) <= FREE_END
    return blob, cfg_at, cfg, NEW_AREA, strtab, strings


def image_patches(img, layout=LAYOUT, vid=VID, pid=PID, clear=False, usbinit=False):
    """純正のプログラム ROM の像に当てる (ROM の位置, バイト) (確かめつき)。"""
    sub = bytes(img[IMG_OFF:IMG_OFF + IMG_LEN])
    for a, d in STOCK.items():
        assert sub[a:a + len(d)] == d, f'副 MCU の像が {a:04x} で純正と違う'
    blob, cfg_at, cfg, code_at, strtab, strings = build(layout)
    assert all(x == 0 for x in sub[NEW_AREA:NEW_AREA + len(blob)]), '新しい置き場が空いていない'
    n = len(cfg)
    out = [
        (DEV_DESC, device_descriptor(vid, pid)),
        (0x08b5, bytes([n >> 8])), (0x08b8, bytes([n & 0xff])),
        (0x08c9, bytes([n & 0xff])), (0x08cc, bytes([n >> 8])),
        (0x08dd, bytes([cfg_at & 0xff])), (0x08e0, bytes([cfg_at >> 8])),
        (0x08ed, bytes([0x4c, code_at & 0xff, code_at >> 8])),
        (0x0a1c, bytes([0x02, 0x09])),
        (0x7ffe, bytes([BCD_DEVICE >> 8])),
        (NEW_AREA, blob),
    ] + (list(CLEAR_PATCH.items()) if clear else []) + (list(USBINIT_PATCH.items()) if usbinit else [])
    return [(IMG_OFF + a, d) for a, d in out]


def apply(img, layout=LAYOUT, vid=VID, pid=PID):
    img = bytearray(img)
    for o, d in image_patches(img, layout, vid, pid):
        img[o:o + len(d)] = d
    return bytes(img)


# ---------------------------------------------------------------- 確かめ

def parse_descriptors(blob):
    out, i = [], 0
    while i < len(blob):
        n = blob[i]
        assert n >= 2 and i + n <= len(blob), f'{i} の bLength がおかしい'
        out.append(blob[i:i + n]); i += n
    return out


def validate(dev, cfg, strings, layout):
    """デバイスとコンフィギュレーションのディスクリプターの組を、ホストが解釈するのと同じように確かめる。見つけたものの並び (空 =
    よし) と、人が読む要約を返す。"""
    bad, lines = [], []
    assert len(dev) == 18 and dev[1] == 1
    bcd, cls, mps0, vid, pid, bcdd, i_m, i_p, i_s, ncfg = struct.unpack('<HBxxBHHHBBBB', dev[2:18])
    lines.append(f'device: USB {bcd >> 8}.{bcd & 0xff:02x} class {cls} maxp0 {mps0} VID {vid:04x} PID {pid:04x} '
                 f'rev {bcdd:04x} strings {i_m}/{i_p}/{i_s} configs {ncfg}')
    if cls != 0:
        bad.append('複合クラスの機器ではデバイスのクラスは 0 でなければならない')
    ds = parse_descriptors(cfg)
    assert ds[0][1] == 2
    total, n_if, cfg_val, i_cfg, attr, power = struct.unpack('<HBBBBB', ds[0][2:9])
    if total != len(cfg):
        bad.append(f'wTotalLength {total} != {len(cfg)}')
    lines.append(f'config: {total} B, {n_if} interfaces, value {cfg_val}, attributes {attr:02x}, power {power * 2} mA')
    ifs, cur, ac_list, ms_total, ms_start, jacks, eps = {}, None, None, None, None, {}, []
    ms_if = None
    for k, d in enumerate(ds[1:], 1):
        t = d[1]
        if t == 4:
            num, alt, nep, c, sc, pr, i_s = d[2:9]
            cur = (num, alt)
            ifs[cur] = dict(cls=c, sub=sc, proto=pr, neps=nep, eps=[])
            lines.append(f'  interface {num} alt {alt}: class {c:02x}/{sc:02x}/{pr:02x}, {nep} endpoints, string {i_s}')
            if c == 1 and sc == 3:
                ms_if = num; ms_start = sum(len(x) for x in ds[:k + 1])
        elif t == 0x24 and ifs[cur]['cls'] == 1 and ifs[cur]['sub'] == 1 and d[2] == 1:
            bcdadc, tl, n_coll = struct.unpack('<HHB', d[3:8]); ac_list = list(d[8:8 + n_coll])
            lines.append(f'    AC header: ADC {bcdadc:04x}, total {tl}, streaming interfaces {ac_list}')
            if tl != len(d):
                bad.append('AC ヘッダーの wTotalLength はヘッダーだけを覆うはず (ユニットなし)')
        elif t == 0x24 and ifs[cur]['cls'] == 1 and ifs[cur]['sub'] == 3:
            st = d[2]
            if st == 1:
                bcdms, ms_total = struct.unpack('<HH', d[3:7]); lines.append(f'    MS header: {bcdms:04x}, total {ms_total}')
            elif st == 2:
                jt, jid, i_s = d[3:6]; jacks[jid] = ('IN', jt, i_s); lines.append(f'    MIDI IN jack {jid} {"embedded" if jt == 1 else "external"} string {i_s}')
            elif st == 3:
                jt, jid, npins = d[3:6]; src = [(d[6 + 2 * i], d[7 + 2 * i]) for i in range(npins)]; i_s = d[6 + 2 * npins]
                jacks[jid] = ('OUT', jt, i_s, src)
                lines.append(f'    MIDI OUT jack {jid} {"embedded" if jt == 1 else "external"} from {src} string {i_s}')
                if len(d) != 7 + 2 * npins:
                    bad.append(f'OUT ジャック {jid} の長さ')
            else:
                bad.append(f'知らない MS CS の副種類 {st}')
        elif t == 5:
            addr, attr, mps = d[2], d[3], struct.unpack('<H', d[4:6])[0]
            eps.append([cur, addr, attr, mps, None]); ifs[cur]['eps'].append(addr)
            lines.append(f'    endpoint {addr:02x} type {attr & 3} maxp {mps} ({len(d)} B)')
        elif t == 0x25:
            n = d[3]; ids = list(d[4:4 + n]); eps[-1][4] = ids
            lines.append(f'      cables -> jacks {ids}')
            if len(d) != 4 + n:
                bad.append('CS エンドポイントの長さ')
        else:
            bad.append(f'{k} に思わぬディスクリプターの種類 {t:02x}')
    nums = sorted({n for n, a in ifs})
    if nums != list(range(n_if)):
        bad.append(f'インターフェース {nums} が 0..{n_if - 1} でない')
    for key, f in ifs.items():
        if len(f['eps']) != f['neps']:
            bad.append(f'インターフェース {key} はエンドポイント {f["neps"]} 個と名乗るが、{len(f["eps"])} 個ある')
    if ac_list != [ms_if]:
        bad.append(f'AC ヘッダーの並びは {ac_list}、MS のインターフェースは {ms_if}')
    if ms_total is not None and ms_start is not None:
        actual = len(cfg) - ms_start
        if ms_total != actual:
            bad.append(f'MS ヘッダーの合計 {ms_total} != {actual} (ヘッダー + ジャック + エンドポイント)')
    for cur, addr, attr, mps, ids in eps:
        if ids is None:
            bad.append(f'エンドポイント {addr:02x} に CS エンドポイントのディスクリプターがない'); continue
        want = 'IN' if addr < 0x80 else 'OUT'                 # ホストの OUT エンドポイント <-> 内蔵の MIDI IN ジャック
        for j in ids:
            if j not in jacks or jacks[j][0] != want or jacks[j][1] != 1:
                bad.append(f'エンドポイント {addr:02x} のケーブルのジャック {j} が内蔵の MIDI {want} ジャックでない')
        if (attr & 3) != 2:
            bad.append(f'エンドポイント {addr:02x} がバルクでない')
    for jid, j in jacks.items():
        if j[0] == 'OUT':
            for sid, pin in j[3]:
                if sid not in jacks or jacks[sid][0] != 'IN':
                    bad.append(f'OUT ジャック {jid} の源 {sid} が IN ジャックでない')
    for idx in [i_m, i_p] + [j[2] for j in jacks.values() if j[1] == 1]:
        if idx and idx >= len(strings):
            bad.append(f'文字列の番号 {idx} が {len(strings)} 個のディスクリプターを超える')
    for k, s in enumerate(strings):
        if s[0] != len(s) or s[1] != 3:
            bad.append(f'文字列 {k} のヘッダー')
        lines.append(f'string {k}: ' + (f'lang {struct.unpack("<H", s[2:4])[0]:04x}' if k == 0 else s[2:].decode('utf-16-le')))
    if layout == 'linux' and ms_if != 2:
        bad.append('linux の配置では MIDIStreaming のインターフェースが 2 に要る (0582:0003 向けの snd-usb-audio の特例)')
    if layout == 'clean' and (vid, pid) == (0x0582, 0x0003):     # 汎用版 (GENERIC_VID_PID) は承知の上で Linux を捨てる
        lines.append('注意: clean の配置で 0582:0003: Linux の特例はインターフェース 2 に MIDI を探す (Linux では USB MIDI が使えない)')
    if any(f['cls'] == 0xff for f in ifs.values()):
        lines.append('注意: 業者独自のインターフェースは Windows で不明な機器として出る')
    return bad, lines


def check_image(img, layout=LAYOUT):
    """当てたプログラム ROM から、MCU と同じように処理のリテラルを通してディスクリプターを読み戻す。"""
    sub = bytes(img[IMG_OFF:IMG_OFF + IMG_LEN])
    dev = sub[DEV_DESC:DEV_DESC + 18]
    dev = dev[:12] + bytes([sub[0x7fff], sub[0x7ffe]]) + dev[14:]            # bcdDevice は末尾から (0x05a0)
    assert sub[0x08b4] == 0xa9 and sub[0x08b7] == 0xa9 and sub[0x08b5] == sub[0x08cc] and sub[0x08b8] == sub[0x08c9]
    n = sub[0x08b5] << 8 | sub[0x08b8]
    cfg_at = sub[0x08e0] << 8 | sub[0x08dd]
    cfg = sub[cfg_at:cfg_at + n]
    assert sub[0x08ed] == 0x4c, '文字列の処理がつながっていない'
    code_at = sub[0x08ef] << 8 | sub[0x08ee]
    import m740_dis as D
    seen, _ = D.explore(sub, 0, [code_at])
    text = [f'{pc:04x}  {sub[pc:pc + seen[pc][1]].hex(" "):9}  {seen[pc][0]}' for pc in sorted(seen) if pc >= NEW_AREA]
    # 表と数はコードから: LDA strtab,Y が最初の B9
    assert sub[code_at + 7:code_at + 10] == bytes([0xa5, 0xac, 0xc9]), '文字列の処理の形が違う'
    nstr = sub[code_at + 10]
    strtab = None
    for pc in sorted(seen):
        if sub[pc] == 0xb9 and pc >= code_at:
            strtab = sub[pc + 2] << 8 | sub[pc + 1]; break
    strings = []
    for k in range(nstr):
        p = sub[strtab + 2 * k] | sub[strtab + 2 * k + 1] << 8
        strings.append(sub[p:p + sub[p]])
    bad, lines = validate(dev, cfg, strings, layout)
    if sub[0x0a1b:0x0a1e] != bytes([0x4c, 0x02, 0x09]):
        bad.append('クラスの要求がストールしない')
    return bad, lines, text, dev, cfg


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('inp', nargs='?')
    ap.add_argument('out', nargs='?')
    ap.add_argument('--dump', action='store_true')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--layout', choices=['linux', 'clean'], default=LAYOUT)
    ap.add_argument('--vid', default=f'0x{VID:04x}')
    ap.add_argument('--pid', default=f'0x{PID:04x}')
    a = ap.parse_args()
    vid, pid = int(a.vid, 16), int(a.pid, 16)
    if a.dump:
        blob, cfg_at, cfg, code_at, strtab, strings = build(a.layout)
        print(f'blob {len(blob)} B at {NEW_AREA:04x}: code {code_at:04x} ({cfg_at - code_at} B), config {cfg_at:04x} ({len(cfg)} B), '
              f'strings {cfg_at + len(cfg):04x}, table {strtab:04x}')
        print('device:', device_descriptor(vid, pid).hex())
        print('config:', cfg.hex())
        bad, lines = validate(device_descriptor(vid, pid), cfg, strings, a.layout)
        print('\n'.join(lines))
        print('問題:', bad or 'なし')
    elif a.check:
        img = open(a.inp, 'rb').read()
        bad, lines, text, dev, cfg = check_image(img, a.layout)
        print('\n'.join(text)); print()
        print('\n'.join(lines))
        print('問題:', bad or 'なし')
        sys.exit(1 if bad else 0)
    else:
        img = open(a.inp, 'rb').read()
        open(a.out, 'wb').write(apply(img, a.layout, vid, pid))
        print(a.out)
