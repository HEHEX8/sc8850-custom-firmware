"""実機とエミュに共通の 1 つの刺激 (第 89 回: 比べるときは条件をそろえる)。

実機の側は tools/hwtest/sysexio.swift を通る。これは送ったメッセージごとに 50 ms 眠り、'wait:N' では N ms 眠る。
エミュの側は同じ並びを xptrace のスクリプトの行で受ける: メッセージごとに続けて 'wait 1600'
(32 kHz で 50 ms)、'wait:N' は 'wait N * 32'。並びは efx_tail() で 1 回作り、どちらへも渡す。

    seq = efx_tail(efx_type=0x1104, seed=0)          # sysexio の語: 16 進のメッセージと 'wait:N'
    emu_lines(seq)                                   # 同じものを xptrace の行で
"""
SR = 32000
MSG_GAP_MS = 50                 # sysexio: メッセージごとに Thread.sleep(0.05)

# 刺激の種類: (鍵, ベロシティー, 最後のノートオンのあと伸ばす ms)。0-3 は手作り、4-11 は生成
SEEDS = {0: ((48, 55, 60, 64, 67, 72), 0x7f, 1500), 1: ((43, 50, 59, 62, 71), 0x64, 1000),
         2: ((36, 52, 57, 64, 69, 76, 81), 0x7f, 2000), 3: ((55, 62, 67, 74), 0x50, 750)}


def _more_seeds():
    """種 4-11: 決まった生成器で作る和音 (36-84 の鍵を 3-7 個、ベロシティー 64-127、伸ばし 0.5-2.5 秒)。修正を
    手作りの 4 つより多くの履歴で確かめるため"""
    import random
    rng = random.Random(8850)
    out = {}
    for k in range(4, 12):
        keys = tuple(sorted(rng.sample(range(36, 85), rng.randint(3, 7))))
        out[k] = (keys, rng.randint(64, 127), rng.choice((500, 750, 1000, 1500, 2000, 2500)))
    return out


SEEDS.update(_more_seeds())


def _lspwrite(items):
    """[(ホストのアドレス, 24 ビットの語)] を書く LSPWRITE (30 0D) のメッセージ。1 つに 12 個"""
    def sept(v, n):
        return bytes((v >> (7 * k)) & 0x7f for k in reversed(range(n)))
    out = []
    for i in range(0, len(items), 12):
        body = bytes([0x30, 0x0d, 0x00]) + b''.join(sept(a, 2) + sept(w, 4) for a, w in items[i:i + 12])
        out.append(bytes([0xF0, 0x41, 0x10, 0x45, 0x12]) + body + bytes([(-sum(body)) & 0x7f, 0xF7]))
    return [m.hex(' ').upper() for m in out]


ERAM_CLEAR_MS = 2100             # 32 kHz で 65536 標本: 書く位置が ERAM のすべての番地を 1 回通る


def lsp_eram_clear():
    """標本ごとに書く位置の ERAM へ 0 を書くプログラム (base 0。位置は 1 標本に 1 つ進むので、
    ERAM_CLEAR_MS ののちに 64 Ki 語がすべて 0): A = 0、続いて純正の書きの形 (ERAM のビット 6 の始まりの語、アドレスの桁の
    語 0 を 6 つ、詰め物、eram.write A = c850 00、第 86/88 回)。プログラムの領域の残りは 0 にして、
    既定のエフェクトの語が並んで走らないようにする。ERAM はエフェクトをまたいで中身を保つ (第 86 回) ので、これがないと
    ディレイやリバーブのタイプの録りは、前の録りが残したものから始まる (第 90 回: 実機の 3D Delay / Gate Reverb /
    GTR Multi 3)。"""
    # ... さらに、どのエフェクトのプログラムとも同じく、毎周 R[79] / R[77] (枠組み / framework が読む出力) <- 0: 枠組みは
    # 毎周 R[79] に 128 を足すので、触らないプログラムだと最大まで振り切れる (大きなポップ、第 90 回)
    words = [0x200100, 0, 0, 0x060000, 0, 0, 0, 0, 0, 0, 0, 0xc85000, 0x087900, 0x087700]
    words += [0] * (0x170 - 0x0a - len(words))
    # LSP を止めて書く (config 0x1001 ... 0x0001): 書きかけのプログラムが古いリング・ERAM の上で走ると、
    # 実機では最大近くの破裂音が出る (第 90 回)
    return _lspwrite([(0x3fff, 0x1001)] + [(0x80 + 0x0a + k, w) for k, w in enumerate(words)] + [(0x3fff, 0x0001)])


def lsp_clear():
    """改造ファームの LSPWRITE (30 0D、Build 0041 から): LSP を止め (config 0x1001)、リングを 0 にし (ホスト 0x00-0x7f)、
    走らせる (0x0001)。純正のファームはエフェクトを読むときにリングを消さないので、前のエフェクトが残したものが
    次へ流れ込む (切り替えでの破裂音や、後で履歴しだいで固まった状態になる、第 89 回)。
    どの録りも 0 のリングから始めれば、実機とエミュが同じ状態から始まる。消すのは
    既定のエフェクトのもとで (GS リセットのあと): プログラム自身が DC のずれを持つエフェクト (Distortion の
    整形器) を 0 のリングから始め直すと、それ自身の落ち着くまでの破裂音が出る。ERAM は消さない。"""
    return _lspwrite([(0x3fff, 0x1001)] + [(a, 0) for a in range(0x80)] + [(0x3fff, 0x0001)])


def gs(addr, data):
    body = [(addr >> 16) & 0x7f, (addr >> 8) & 0x7f, addr & 0x7f] + list(data)
    return bytes([0xF0, 0x41, 0x10, 0x42, 0x12] + body + [(-sum(body)) & 0x7f, 0xF7]).hex(' ').upper()


def efx_tail(efx_type=None, efx_params=(), seed=0, sys0=False, delay=None, chorus=None, notes=True, clear=True):
    """GS リセット、エフェクトの設定、パート 1 (プログラム 0、ボリューム 127、試すもの以外のセンドは 0)、和音、離鍵。
    efx_type: インサーションエフェクト (パート 1 を通す)。efx_params: (n, v) で EFX のパラメーター n (1-20) = v。
    EFX の代わりに delay = (マクロ, フィードバック または None) / chorus = (マクロ, フィードバック または None)。sys0: システムのエフェクトのレベルを 0。
    clear: GS リセット (既定の素通しのエフェクト) のあと、ERAM (lsp_eram_clear) と LSP のリング (lsp_clear) を 0 にする。
    どちらも改造ファームの 30 0D が要る"""
    keys, vel, hold = SEEDS[seed]
    seq = [gs(0x40007f, [0]), 'wait:300']                # GS リセット: 既定の (素通しの) エフェクトへ戻す
    if clear:                                             # その上で ERAM とリングを 0 にし、どの録りも同じに始める
        # ERAM の消去はファームの知らないうちにプログラムを置き換える。ファームはタイプが変わったときだけ読み直し、
        # GS の既定は Thru (00 00) なので、Stereo EQ (01 00) を経てもう一度リセットする: 既定のプログラムが戻る
        # (これがないと Thru の録りが無音のままだった、第 90 回)
        seq += lsp_eram_clear() + [f'wait:{ERAM_CLEAR_MS}', gs(0x400300, [0x01, 0x00]), 'wait:300',
                                   gs(0x40007f, [0]), 'wait:300'] + lsp_clear() + ['wait:300']
    cc = None
    if efx_type is not None:
        seq += [gs(0x400300, [efx_type >> 8, efx_type & 0xff]), 'wait:100', gs(0x404122, [1]), 'wait:200']
        for n, v in efx_params:
            seq += [gs(0x400302 + n, [v]), 'wait:50']
    elif delay is not None:
        seq += [gs(0x400150, [delay[0]]), gs(0x40015a, [0])] + ([gs(0x400159, [delay[1]])] if delay[1] is not None else [])
        cc = 0x5e
    elif chorus is not None:
        seq += [gs(0x400138, [chorus[0]]), gs(0x40013f, [0]), gs(0x400140, [0])] + \
               ([gs(0x40013b, [chorus[1]])] if chorus[1] is not None else [])
        cc = 0x5d
    if sys0:
        seq += [gs(0x400133, [0]), gs(0x40013a, [0]), gs(0x400158, [0])]
    seq += ['B0 5B 00', 'B0 5D 00', 'B0 5E 00'] + ([f'B0 {cc:02X} 7F'] if cc else []) + ['B0 07 7F', 'C0 00', 'wait:300']
    if notes:
        seq += [f'90 {n:02X} {vel:02X}' for n in keys] + [f'wait:{hold}'] + [f'80 {n:02X} 00' for n in keys]
    return seq


def emu_lines(seq, cmd='midi'):
    """sysexio の時刻で並べた xptrace のスクリプトの行 (命令は 'midi'、USB のポートなら 'midip 0')"""
    out = []
    for tok in seq:
        if tok.startswith('wait:'):
            out.append(f'wait {int(tok[5:]) * SR // 1000}')
        else:
            out += [f'{cmd} ' + tok.lower(), f'wait {MSG_GAP_MS * SR // 1000}']
    return out
