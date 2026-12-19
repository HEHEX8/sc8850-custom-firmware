#!/usr/bin/python3
"""導入の動画を組む (1920x1080、30 fps、H.264 + AAC)。2026-12-16。

    /usr/bin/python3 local/analysis/install_video/render.py WORK OUT.mp4 [--from 秒 --to 秒] [--still 秒 PNG]

WORK (local/analysis/install_video/work) に要るもの:
  term.jsonl (rec.py の記録)、emu/ (emu_capture.py の液晶の絵)、manual/p-016.png・p-012.png (取扱説明書の頁)、bgm.wav
画面: 左に道具の端末、右に SC-8850 の液晶 (エミュレーター) と手順のメモ、下に字幕。場面の間に説明の札を挟む。
Pillow が要るので macOS の /usr/bin/python3 で動かす。
"""
import glob
import json
import os
import re
import subprocess
import sys
import unicodedata

from PIL import Image, ImageDraw, ImageFont

WORK, OUT = sys.argv[1], sys.argv[2]
FPS, W, H = 30, 1920, 1080

# ---- フォント ----
BIZ = glob.glob('/System/Library/AssetsV2/com_apple_MobileAsset_Font8/*/AssetData/BIZ_UDGothic.ttc')[0]
HIRA = '/System/Library/Fonts/ヒラギノ角ゴシック W%d.ttc'


def hira(w, size):
    return ImageFont.truetype(HIRA % w, size)


# ---- 色 ----
BG = (24, 26, 32)
TERM_BG, TERM_FG = (30, 31, 36), (216, 218, 222)
ANSI = {30: (40, 42, 48), 31: (255, 107, 107), 32: (76, 217, 100), 33: (255, 204, 77), 34: (90, 160, 255),
        35: (215, 124, 255), 36: (79, 214, 227), 37: (216, 218, 222), 97: (255, 255, 255)}
ANSI_BG = {42: (47, 191, 90), 44: (42, 111, 219), 100: (74, 77, 85)}
ACCENT = (79, 214, 227)
LCD_ON, LCD_OFF = (52, 22, 8), (255, 150, 52)          # SC-8850 の液晶: オレンジの背景に暗い点


# ---- 端末: 記録の流れを溜めて、ある時刻の画面を描く ----
class Term:
    COLS, ROWS = 96, 32
    CW, CH = 11, 24                                   # 1 桁の幅と行の高さ (BIZ UDゴシック 22 px: 半角 11 px、全角 22 px)

    def __init__(self, events):
        self.ev, self.k = events, 0
        self.lines = [[]]
        self.row = self.col = 0
        self.attr = {'fg': None, 'bg': None, 'bold': False, 'dim': False}
        self.esc = ''
        self.font = ImageFont.truetype(BIZ, 22)
        self.font_b = ImageFont.truetype(BIZ, 22, index=1)   # BIZ UDGothic Bold (等幅)
        self.img, self.img_k = None, -1

    def put(self, ch):
        wide = unicodedata.east_asian_width(ch) in 'WF'
        if self.col + (2 if wide else 1) > self.COLS:   # 行の端で折り返す (端末と同じ)
            self.row += 1
            self.col = 0
            if self.row >= len(self.lines):
                self.lines.append([])
        line = self.lines[self.row]
        while len(line) < self.col:
            line.append((' ', dict(self.attr)))
        cell = (ch, dict(self.attr))
        if self.col < len(line):
            line[self.col] = cell
        else:
            line.append(cell)
        self.col += 1
        if wide:
            if self.col < len(line):
                line[self.col] = ('', dict(self.attr))
            else:
                line.append(('', dict(self.attr)))
            self.col += 1

    def sgr(self, params):
        for p in [int(x) if x else 0 for x in params.split(';')]:
            if p == 0:
                self.attr = {'fg': None, 'bg': None, 'bold': False, 'dim': False}
            elif p == 1:
                self.attr['bold'] = True
            elif p == 2:
                self.attr['dim'] = True
            elif p in ANSI:
                self.attr['fg'] = p
            elif p in ANSI_BG:
                self.attr['bg'] = p

    def feed(self, s):
        for ch in s:
            if self.esc:
                self.esc += ch
                if ch.isalpha():
                    m = re.match(r'\x1b\[([0-9;]*)([A-Za-z])', self.esc)
                    if m and m.group(2) == 'm':
                        self.sgr(m.group(1))
                    elif m and m.group(2) == 'K':
                        del self.lines[self.row][self.col:]
                    self.esc = ''
                continue
            if ch == '\x1b':
                self.esc = ch
            elif ch == '\r':
                self.col = 0
            elif ch == '\n':
                self.row += 1
                self.col = 0
                if self.row >= len(self.lines):
                    self.lines.append([])
            elif ch >= ' ':
                self.put(ch)

    def advance(self, t):
        while self.k < len(self.ev) and self.ev[self.k]['t'] <= t:
            self.feed(self.ev[self.k]['d'])
            self.k += 1

    def render(self, cursor_on):
        key = (self.k, cursor_on)
        if key == self.img_k:
            return self.img
        w, h = self.COLS * self.CW + 40, self.ROWS * self.CH + 30
        im = Image.new('RGB', (w, h), TERM_BG)
        d = ImageDraw.Draw(im)
        top = max(0, len(self.lines) - self.ROWS)
        if self.lines and not self.lines[-1] and len(self.lines) - top > self.ROWS - 1:
            top = max(0, len(self.lines) - self.ROWS)
        rows = list(enumerate(self.lines[top:top + self.ROWS]))
        for r, line in rows:                           # 背景を先にまとめて塗る (全角の右半分を次の桁の塗りで消さないように)
            y = 15 + r * self.CH
            for c, (ch, a) in enumerate(line):
                if a['bg']:
                    x = 20 + c * self.CW
                    d.rectangle([x, y, x + self.CW - 1, y + self.CH - 1], fill=ANSI_BG[a['bg']])
        for r, line in rows:
            y = 15 + r * self.CH
            for c, (ch, a) in enumerate(line):
                if not ch or ch == ' ':
                    continue
                x = 20 + c * self.CW
                fg = ANSI.get(a['fg'], TERM_FG)
                if a['dim']:
                    fg = tuple(int(v * 0.55 + TERM_BG[i] * 0.45) for i, v in enumerate(fg))
                d.text((x, y + 1), ch, font=self.font_b if a['bold'] else self.font, fill=fg)
        if cursor_on:                                  # カーソル
            r = self.row - top
            if 0 <= r < self.ROWS:
                x = 20 + self.col * self.CW
                y = 15 + r * self.CH
                d.rectangle([x, y + 2, x + self.CW - 2, y + self.CH - 2], fill=(200, 200, 200))
        self.img, self.img_k = im, key
        return im


# ---- 液晶 ----
LCD_CACHE = {}


def lcd(path, scale=4):
    if path not in LCD_CACHE:
        L = open(path).read().split('\n')
        w, h = map(int, L[1].split())
        im = Image.new('RGB', (w, h), LCD_OFF)
        px = im.load()
        for y, row in enumerate(L[2:2 + h]):
            for x, c in enumerate(row[:w]):
                if c == '1':
                    px[x, y] = LCD_ON
        LCD_CACHE[path] = im.resize((w * scale, h * scale), Image.NEAREST)
    return LCD_CACHE[path]


def E(p):
    return os.path.join(WORK, 'emu', p)


def seq(files, fps_src=20):
    """液晶の絵の並びを、場面の中の時刻で選ぶ関数にする (fps_src 枚 / 秒)。最後の 1 枚で止める"""
    return lambda lt, dur: files[min(len(files) - 1, int(lt * fps_src))]


def spread(files):
    """場面の長さに、並びを均して割り振る"""
    return lambda lt, dur: files[min(len(files) - 1, int(lt / dur * len(files)))]


def still(f):
    return lambda lt, dur: f


BOOT = sorted(glob.glob(E('boot/*.pbm')))
UPD = sorted(glob.glob(E('upd/*.pbm')))
LOGO = BOOT[:63]


# ---- 文字の札 ----
def text_center(d, xy, s, font, fill, anchor='mm'):
    d.text(xy, s, font=font, fill=fill, anchor=anchor)


def wrap(s, font, width):
    """幅に収まるように折り返す (文字単位)"""
    out, cur = [], ''
    for ch in s:
        if font.getlength(cur + ch) > width:
            out.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out


SUB_CACHE = {}


def subtitle(s):
    if s not in SUB_CACHE:
        f = hira(6, 38)
        lines = wrap(s, f, 1640)
        h = 30 + 54 * len(lines)
        im = Image.new('RGBA', (W, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for i, l in enumerate(lines):
            y = 15 + i * 54 + 27
            for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-2, -2), (2, 2), (-2, 2), (2, -2)):
                d.text((W // 2 + dx, y + dy), l, font=f, fill=(0, 0, 0, 255), anchor='mm')
            d.text((W // 2, y), l, font=f, fill=(255, 255, 255, 255), anchor='mm')
        SUB_CACHE[s] = im
    return SUB_CACHE[s]


def header(img, chapter):
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 54], fill=(16, 17, 22))
    d.text((40, 27), 'SC-8850 カスタム・ファームウェア G0007  導入ガイド (純正から)', font=hira(6, 24), fill=(230, 232, 236), anchor='lm')
    steps = ['1 DIN で書き込む', '2 USB に切り替える', '3 ROM の吸い出し', '4 データ ROM']
    x = W - 40
    for i, s in reversed(list(enumerate(steps))):
        f = hira(6 if i + 1 == chapter else 3, 20)
        w = f.getlength(s) + 28
        on = i + 1 == chapter
        d.rounded_rectangle([x - w, 12, x, 42], radius=14, fill=ACCENT if on else (40, 43, 52))
        d.text((x - w / 2, 27), s, font=f, fill=(10, 20, 30) if on else (150, 155, 165), anchor='mm')
        x -= w + 10


BASE = None


def base_main():
    global BASE
    if BASE is None:
        im = Image.new('RGB', (W, H), BG)
        d = ImageDraw.Draw(im)
        tw, th = Term.COLS * Term.CW + 40, Term.ROWS * Term.CH + 30
        d.rounded_rectangle([36, 76, 36 + tw + 8, 76 + th + 44], radius=12, fill=(48, 50, 58))
        for i, c in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
            d.ellipse([54 + i * 24, 90, 68 + i * 24, 104], fill=c)
        d.text((36 + (tw + 8) / 2, 97), '道具の画面 (sc8850_g0007)', font=hira(3, 18), fill=(190, 192, 198), anchor='mm')
        # 右: 液晶
        x0 = 1190
        d.text((x0, 96), 'SC-8850 の液晶 (エミュレーター)', font=hira(6, 22), fill=(200, 203, 210), anchor='lm')
        d.rounded_rectangle([x0 - 6, 118, x0 + 640 + 26, 118 + 256 + 32], radius=10, fill=(12, 13, 16))
        BASE = im
    return BASE


def main_frame(term, scene, lt):
    img = base_main().copy()
    header(img, scene.get('chapter', 1))
    tim = term.render(cursor_on=(int(lt * 2) % 2 == 0))
    img.paste(tim, (40, 120))
    pbm = scene['lcd'](lt, scene['dur'])
    img.paste(lcd(pbm), (1200, 134))
    d = ImageDraw.Draw(img)
    if scene.get('memo'):                              # 手順のメモ
        y = 440
        d.text((1190, y), scene['memo'][0], font=hira(6, 26), fill=ACCENT, anchor='lm')
        for i, s in enumerate(scene['memo'][1:]):
            for j, l in enumerate(wrap(s, hira(4, 24), 640)):
                d.text((1190, y + 46 + j * 36), l, font=hira(4, 24), fill=(225, 228, 233), anchor='lm')
            y += 36 * len(wrap(s, hira(4, 24), 640)) + 10
    if scene.get('ff'):                                # 早送りの印
        f = hira(7, 30)
        s = scene['ff']
        w = f.getlength(s) + 100
        d.rounded_rectangle([1190, 820, 1190 + w, 872], radius=10, fill=(255, 204, 77))
        for k in range(2):                            # 早送りの印 (三角 2 つ)
            x = 1210 + k * 22
            d.polygon([(x, 832), (x, 860), (x + 20, 846)], fill=(30, 30, 30))
        d.text((1270, 846), s, font=f, fill=(30, 30, 30), anchor='lm')
    sub = scene_sub(scene, lt)
    if sub:
        s = subtitle(sub)
        img.paste(s, (0, H - s.height - 18), s)
    return img


def scene_sub(scene, lt):
    subs = scene.get('sub', [])
    cur = None
    for t0, s in subs:
        if lt >= t0:
            cur = s
    return cur


# ---- 札 (全画面) ----
def card_title():
    im = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(im)
    d.text((W / 2, 390), 'SC-8850', font=hira(8, 120), fill=(255, 255, 255), anchor='mm')
    d.text((W / 2, 510), 'カスタム・ファームウェア G0007', font=hira(6, 64), fill=ACCENT, anchor='mm')
    d.text((W / 2, 610), '導入ガイド (純正の本体から)', font=hira(4, 44), fill=(225, 228, 233), anchor='mm')
    d.text((W / 2, 860), '画面の SC-8850 の液晶はエミュレーターのものです。道具の画面は実際の道具の出力です。', font=hira(3, 26), fill=(150, 155, 165), anchor='mm')
    d.text((W / 2, 905), '非公式の改造です。Roland とは関係がなく、動作の保証はありません。書き込みは自己責任でお願いします。', font=hira(3, 26), fill=(150, 155, 165), anchor='mm')
    return im


def card_list(title, items, note=None):
    im = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(im)
    d.text((160, 170), title, font=hira(7, 60), fill=(255, 255, 255), anchor='lm')
    d.line([160, 225, 1760, 225], fill=ACCENT, width=4)
    y = 300
    for head, body in items:
        d.ellipse([168, y - 10, 188, y + 10], fill=ACCENT)
        d.text((215, y), head, font=hira(6, 40), fill=(255, 255, 255), anchor='lm')
        for l in wrap(body, hira(3, 30), 1500):
            y += 48
            d.text((215, y), l, font=hira(3, 30), fill=(190, 194, 202), anchor='lm')
        y += 80
    if note:
        d.text((W / 2, 980), note, font=hira(3, 26), fill=(150, 155, 165), anchor='mm')
    return im


def manual_fig(page, box):
    a = Image.open(os.path.join(WORK, 'manual', page))
    w, h = a.size
    return a.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h))).convert('RGB')


def card_figure(title, fig, source, notes, mark=None):
    """取扱説明書の図の引用 (枠で囲み、出典を添える) と、右に補足"""
    im = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(im)
    d.text((100, 110), title, font=hira(7, 52), fill=(255, 255, 255), anchor='lm')
    d.line([100, 160, 1820, 160], fill=ACCENT, width=4)
    s = min(1060 / fig.width, 760 / fig.height)
    f2 = fig.resize((int(fig.width * s), int(fig.height * s)), Image.LANCZOS)
    x0, y0 = 100, 200
    d.rectangle([x0 - 4, y0 - 4, x0 + f2.width + 24, y0 + f2.height + 24], fill=(255, 255, 255))
    im.paste(f2, (x0 + 10, y0 + 10))
    d.text((x0, y0 + f2.height + 50), source, font=hira(3, 22), fill=(170, 175, 185), anchor='lm')
    if mark:                                           # 補足の印 (引用の図の上に重ねる輪。補足であることは右に書く)
        mx, my, mr = mark
        cx, cy = x0 + 10 + mx * s, y0 + 10 + my * s
        d.ellipse([cx - mr * s, cy - mr * s, cx + mr * s, cy + mr * s], outline=(255, 90, 90), width=7)
    xr = x0 + f2.width + 90
    y = 230
    for head, body, color in notes:
        d.text((xr, y), head, font=hira(7, 34), fill=color, anchor='lm')
        for l in wrap(body, hira(4, 28), W - xr - 80):
            y += 44
            d.text((xr, y), l, font=hira(4, 28), fill=(225, 228, 233), anchor='lm')
        y += 80
    return im


def card_end():
    im = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(im)
    d.text((W / 2, 360), '導入は以上です', font=hira(7, 72), fill=(255, 255, 255), anchor='mm')
    d.text((W / 2, 480), '道具と説明書・解析の記録', font=hira(4, 36), fill=(200, 203, 210), anchor='mm')
    d.text((W / 2, 550), 'github.com/HEHEX8/sc8850-custom-firmware', font=hira(6, 48), fill=ACCENT, anchor='mm')
    d.text((W / 2, 700), '純正に戻すときは、Roland の純正のアップデーターを純正の手順 (DIN) で書き込んでください。', font=hira(3, 28), fill=(190, 194, 202), anchor='mm')
    d.text((W / 2, 760), '非公式の改造です。Roland とは関係がなく、動作の保証はありません。', font=hira(3, 28), fill=(190, 194, 202), anchor='mm')
    d.text((W / 2, 960), '図の引用: Roland SC-8850 取扱説明書 p.12・p.16 (© Roland Corporation)   BGM: この動画のための自作曲を、改造版の SC-8850 (エミュレーター) で演奏', font=hira(3, 22), fill=(140, 145, 155), anchor='mm')
    return im


# ---- 場面 ----
# main の場面: dur (秒)、term (端末の時刻の始め, 終わり: 場面の中で一様に進める)、lcd、sub [(場面の中の秒, 字幕)]、memo、ff、chapter
FIG_MIDI = (0.19, 0.244, 0.678, 0.478)
FIG_USB = (0.2, 0.497, 0.665, 0.866)


def scenes():
    stock_idle = still(E('stock_idle/000.pbm'))
    ver_stock = sorted(glob.glob(E('ver_stock/*.pbm')))
    ver_new = sorted(glob.glob(E('ver_g0007/*.pbm')))
    custom = BOOT[63:86]
    return [
        dict(kind='card', dur=5.5, card=card_title()),
        dict(kind='card', dur=11, card=card_list('用意するもの', [
            ('パソコン', 'Windows (sc8850_g0007.exe)、Mac (Apple シリコン、sc8850_g0007_mac)、そのほかは Python 3 (sc8850_g0007.py)'),
            ('SC-8850 以外の DIN の MIDI の送り口 (初回の書き込みだけ)', 'USB-MIDI インターフェースなど、パソコンから DIN の MIDI OUT を出せるもの。2 回目以降は SC-8850 の USB だけで済みます'),
            ('USB ケーブル', 'G0007 を書いたあとの確かめ、ROM の吸い出し、データ ROM の書き換えに使います'),
            ('インターネットへの接続 (初回だけ)', 'Roland 公式のアップデーター (SC8850_MIDI.exe) を、道具が自動で取得します')])),
        dict(kind='card', dur=7, card=card_list('道具を取ってきて開く', [
            ('github.com/HEHEX8/sc8850-custom-firmware の Releases', 'SC8850_G0007.zip を取得して解きます (純正のプログラムは入っていません)'),
            ('道具を開く', 'Windows は sc8850_g0007.exe、Mac は sc8850_g0007_mac をダブルクリック、ほかは python3 sc8850_g0007.py'),
            ('あとは道具の案内どおりに', 'はい / いいえは Enter (はい) か n (いいえ) で答えます')])),
        dict(kind='main', dur=5.5, term=(0, 2.3), lcd=stock_idle, chapter=1,
             sub=[(0, '道具が USB で本体を調べます。純正の本体は書き込み部が答えないので、DIN で書き込みます')],
             memo=['いまの本体', '純正 (Version 0113 / Build 0029)']),
        dict(kind='main', dur=6, term=(2.3, 4.8), lcd=stock_idle, chapter=1,
             sub=[(0, '純正のアップデーターを Roland の配布元から自動で取得し、改造版のアップデーターを作ります')],
             memo=['いまの本体', '純正 (Version 0113 / Build 0029)']),
        dict(kind='main', dur=9, term=(4.8, 9.6), lcd=lambda lt, dur: (LOGO + ver_stock)[min(len(LOGO) + len(ver_stock) - 1, int(lt * 20))],
             chapter=1, sub=[(0, '[F3] + PART [◀] + [DEC] を押したまま電源を入れ、版の画面の Version と Build を打ちます')],
             memo=['押したまま電源を入れる', '[F3] + PART [◀] + [DEC]', '画面の Version 0113 / Build 0029 を打つ (違えば書き込みません)']),
        dict(kind='main', dur=7, term=(9.6, 13.9), lcd=still(ver_stock[-1]), chapter=1,
             sub=[(0, '背面のシリアル No. を打ち、DIN で送る MIDI の出力 (インターフェース) を選びます')],
             memo=['シリアル No.', '本体の背面に書いてあります']),
        dict(kind='card', dur=11, card=card_figure('つなぎ方 (初回の書き込みだけ)', manual_fig('p-016.png', FIG_MIDI),
             '引用: Roland SC-8850 取扱説明書 p.16「MIDI コネクターを使った接続」',
             [('MIDI インターフェースの MIDI OUT', '→ SC-8850 背面の MIDI IN 2 につなぎます', (255, 255, 255)),
              ('補足 (赤い輪)', 'アップデーターは MIDI IN 2 で受けます。図の IN 1 ではなく IN 2 につないでください', (255, 110, 110)),
              ('コンピューター・スイッチ', '[MIDI] にします (図のとおり)。切り替えは電源を切ってから', (255, 255, 255))],
             mark=(225, 684, 62))),
        dict(kind='main', dur=7, term=(13.9, 15.45), lcd=still(UPD[0]), chapter=1,
             sub=[(0, '[F2][EDIT][EXIT][MUTE] を押したまま電源を入れ、Program Updater の画面になったら Enter を押します')],
             memo=['押したまま電源を入れる', '[F2] + [EDIT] + [EXIT] + [MUTE]', 'Program Updater の画面になったら Enter']),
        dict(kind='main', dur=15, term=(15.45, 33.5), lcd=spread(UPD[1:]), chapter=1, ff='早送り (実際は約 9 分半)',
             sub=[(0, '書き込みが始まります。終わるまで電源を切ったり、ケーブルを抜いたりしないでください'),
                  (7.5, '道具が送り終えるまで待ちます')],
             memo=['書き込み中', '電源を切らない・ケーブルを抜かない']),
        dict(kind='main', dur=5, term=(33.5, 33.5), lcd=still(UPD[-1]), chapter=1,
             sub=[(0, '本体に「Update complete!」と出て、書き込みが終わりました')],
             memo=['書き込み完了', '本体の画面: * Update complete! *']),
        dict(kind='card', dur=13, card=card_figure('USB に切り替える', manual_fig('p-012.png', FIG_USB),
             '引用: Roland SC-8850 取扱説明書 p.12「USB コネクターを使った接続」',
             [('1. 電源を切る', '', (255, 255, 255)),
              ('2. コンピューター・スイッチを [USB] に', '', (255, 255, 255)),
              ('3. USB ケーブルでパソコンにつなぐ', 'MIDI インターフェースはもう要りません', (255, 255, 255)),
              ('4. 電源を入れる', '', (255, 255, 255)),
              ('音を聞くには', 'SC-8850 の USB は MIDI だけで、音は出ません。背面の OUTPUT をスピーカーかオーディオ・インターフェースにつなぎます', (255, 204, 77))])),
        dict(kind='main', dur=10, term=(33.5, 35.1), lcd=seq(BOOT), chapter=2,
             sub=[(0, '電源を入れると、起動のロゴのあとにカスタム・ファームウェアの画面が出ます'),
                  (6, '立ち上がったら Enter を押します')],
             memo=['起動の画面', 'SC-8850 / CUSTOM FIRMWARE', '演奏画面に規格の表示 (GS など) が出ます']),
        dict(kind='main', dur=6, term=(35.1, 37.3), lcd=still(BOOT[-1]), chapter=3,
             sub=[(0, 'G0007 が入ったことを確かめ、ROM の吸い出しに進みます')],
             memo=['いまの本体', 'G0007 (Version 113A / Build 0007)']),
        dict(kind='main', dur=13, term=(37.3, 56.4), lcd=still(BOOT[-1]), chapter=3, ff='早送り (実際は約 8 分)',
             sub=[(0, 'CPU の内蔵 ROM・データ ROM・波形 ROM を 1 つずつ吸い出し、SC8850_ROM フォルダーに保存します')],
             memo=['ROM の吸い出し', '量はバイトで、残りの時間も出ます']),
        dict(kind='main', dur=7, term=(56.4, 58.4), lcd=still(BOOT[-1]), chapter=4,
             sub=[(0, 'データ ROM が純正のままなら、書き換えを勧めます (推奨)。XG の音色の選び方と大きさの補いが働きます')],
             memo=['データ ROM の書き換え', 'USB で約 1 分']),
        dict(kind='main', dur=7, term=(58.4, 61.05), lcd=still(BOOT[-1]), chapter=4,
             sub=[(0, '本体に「Update complete!」と出たら電源を入れ直し、立ち上がったら Enter を押します')],
             memo=['データ ROM の書き換え', '書き終えると本体は止まります。電源を入れ直してください']),
        dict(kind='main', dur=7, term=(61.05, 61.3), lcd=still(ver_new[-1]), chapter=4,
             sub=[(0, '「もう何もすることはありません。」と出たら、導入は完了です')],
             memo=['版の画面 ([F3] + PART [◀] + [DEC] で電源)', 'Version 113A / Build 0007']),
        dict(kind='card', dur=8, card=card_end()),
    ]


def main():
    ev = [json.loads(l) for l in open(os.path.join(WORK, 'term.jsonl'))]
    term = Term(ev)
    sc = scenes()
    total = sum(s['dur'] for s in sc)
    lo, hi = 0.0, total
    if '--from' in sys.argv:
        lo = float(sys.argv[sys.argv.index('--from') + 1])
        hi = float(sys.argv[sys.argv.index('--to') + 1])
    still_at = None
    if '--still' in sys.argv:
        i = sys.argv.index('--still')
        still_at, still_png = [float(x) for x in sys.argv[i + 1].split(',')], sys.argv[i + 2]

    XFADE = 0.3
    LAST = {'i': None, 'img': None, 'from': None}

    def frame_at(t):
        acc = 0.0
        for s in sc:
            if t < acc + s['dur']:
                lt = t - acc
                if s['kind'] == 'card':
                    img = s['card']
                else:
                    a, b = s['term']
                    term.advance(a + (b - a) * min(1.0, lt / s['dur']))
                    img = main_frame(term, s, lt)
                i = sc.index(s)
                if LAST['i'] != i:                      # 場面が変わった: 札と画面が入れ替わるときだけ、前の場面の最後の絵から重ねる
                    LAST['from'] = LAST['img'] if LAST['i'] is not None and sc[LAST['i']]['kind'] != s['kind'] else None
                    LAST['i'] = i
                if LAST['from'] is not None and lt < XFADE:
                    img = Image.blend(LAST['from'], img, lt / XFADE)
                LAST['img'] = img
                fade = 1.0                               # 黒からの入りと黒への終わりは、動画の最初と最後だけ
                if i == 0:
                    fade = min(fade, lt / 0.5)
                if i == len(sc) - 1:
                    fade = min(fade, (s['dur'] - lt) / 0.8)
                if fade < 1.0:
                    img = Image.blend(Image.new('RGB', (W, H), (0, 0, 0)), img, max(0.0, fade))
                return img
            acc += s['dur']
            if s['kind'] == 'main':                     # 場面を飛ばしても端末は進めておく
                term.advance(s['term'][1])
        return sc[-1]['card']

    if still_at is not None:                           # 確かめ用: 指定の時刻の絵を並べて PNG に
        k = int(os.environ.get('STILL_DIV', '3'))       # 縮める割合 (1 で原寸)
        ims = [frame_at(t).resize((W // k, H // k)) for t in still_at]
        cols = 3 if k > 1 else 1
        rows = (len(ims) + cols - 1) // cols
        o = Image.new('RGB', (cols * W // k, rows * H // k))
        for i, im in enumerate(ims):
            o.paste(im, ((i % cols) * W // k, (i // cols) * H // k))
        o.save(still_png)
        print(f'全体 {total:.1f} 秒')
        return

    dur = hi - lo
    bgm = os.path.join(WORK, 'bgm.wav')
    # BGM: 1 小節目 (準備) を除いた 16 小節を繰り返し、頭と終わりをなめらかに
    bar = 60 / 92 * 4
    af = (f'[1:a]atrim={bar:.4f}:{bar + 16 * bar:.4f},asetpts=N/SR/TB,aloop=loop=-1:size=2e9,atrim=0:{dur:.3f},'
          f'loudnorm=I=-20:TP=-2,afade=t=in:d=1.5,afade=t=out:st={max(0, dur - 3):.3f}:d=3[a]')
    cmd = ['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
           '-i', bgm, '-filter_complex', af, '-map', '0:v', '-map', '[a]', '-c:v', 'libx264', '-preset', 'medium',
           '-crf', '18', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-shortest', OUT]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = int(dur * FPS)
    for i in range(n):
        p.stdin.write(frame_at(lo + i / FPS).tobytes())
        if i % 300 == 0:
            print(f'{i}/{n}', flush=True)
    p.stdin.close()
    p.wait()
    print(f'{OUT}: {dur:.1f} 秒')


if __name__ == '__main__':
    main()
