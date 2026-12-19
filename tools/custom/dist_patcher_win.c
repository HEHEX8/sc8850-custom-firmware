/*
 * SC-8850 改造ファームウェアを Roland 純正のプログラム・アップデーターから作る道具 (Windows 版)。
 * tools/custom/dist_patcher_template.py (Python 版) と同じ処理: Roland の配布の SC8850_MIDI.exe (LHA の自己解凍。実行せず、
 * 中の -lh5- を自前で展開する) か、それを解いた p0000.mid 〜 p0015.mid を読んで 1 MiB の像に戻し、SHA-256 で純正と確かめ、
 * 差分を当て、結果も SHA-256 で確かめてから、改造版のアップデーターを書き出し、読み戻してもう一度確かめる。
 *
 * C ランタイムを使わない (kernel32 / shell32 だけ) ので、Windows XP 以降で単体で動く。差分と照合値は
 * tools/custom/sc8850_dist.py が書き出す patch_data.h (PATCH_NAME、STOCK_SHA256、RESULT_SHA256、patch_blob) から。
 *
 *   使い方: SC8850_MIDI.exe をこの exe と同じフォルダーに置いて、この exe を開く → 選択肢 (1 アップデーターを作る、2 DIN で書き込む、
 *           3 USB で吸い出す) から番号で選ぶ。1 なら同じフォルダーに SC8850_GNNNN ができる。
 *           SC8850_MIDI.exe や解いたフォルダーをドラッグ & ドロップしてもよい (解いたフォルダーなら、その隣に作る)。
 *           コマンドライン: sc8850_gNNNN.exe [SC8850_MIDI.exe か純正のフォルダー] [出力フォルダー] [--skip-ff] [--bin]
 *           sc8850_gNNNN.exe --ports                  MIDI の出力ポートの一覧
 *           sc8850_gNNNN.exe --din PORT [--skip-ff]   作った改造版を、MIDI 出力ポート PORT (番号か名前の一部) から DIN で本体へ流す
 *                                                      (本体は [F2][EDIT][EXIT][MUTE] を押したまま電源、背面スイッチ MIDI、MIDI IN 2)
 *           sc8850_gNNNN.exe --data [FILE] [--port NAME]  吸い出したデータ ROM (純正、省くと SC8850_ROM\sc8850_data.bin) に差分を当て、本体へ USB で書く
 *           sc8850_gNNNN.exe --usb [--port NAME]           同じ系統の改造版が入った本体へ、USB で違う所だけを書く
 *           sc8850_gNNNN.exe --dump [DIR] [--port NAME]   この改造版が入った本体から USB で ROM を吸い出し、DIR (省くと SC8850_ROM) へ
 *                     sc8850_boot.bin・sc8850_data.bin・sc8850_wave.bin (XP から見た並び)。隣に純正があれば sc8850_program.bin も (更新データから)
 *
 * C ランタイムの代わりに kernel32 / shell32 / winmm だけを使う。
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#include <mmsystem.h>
#include <wininet.h>
#include <stddef.h>

#include "patch_data.h"

#define SIZE 0x100000u
#define BASE 0x200000u

/* ---- C ランタイムの代わり ---------------------------------------------------------------------------------- */
/* gcc がループを memcpy / memset の呼び出しに置き換えないよう、-fno-builtin -fno-tree-loop-distribute-patterns で作る */
void *memcpy(void *d, const void *s, size_t n) { unsigned char *a = d; const unsigned char *b = s; while (n--) *a++ = *b++; return d; }
void *memset(void *d, int v, size_t n) { unsigned char *a = d; while (n--) *a++ = (unsigned char)v; return d; }
int memcmp(const void *x, const void *y, size_t n)
{
    const unsigned char *a = x, *b = y;
    for (; n; n--, a++, b++)
        if (*a != *b) return *a - *b;
    return 0;
}

static void *alloc(unsigned n) { return HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, n); }
static void release(void *p) { if (p) HeapFree(GetProcessHeap(), 0, p); }

static unsigned wlen(const WCHAR *s) { unsigned n = 0; while (s[n]) n++; return n; }
static void wcat(WCHAR *d, const WCHAR *s) { d += wlen(d); while ((*d++ = *s++)) ; }
static void wcpy(WCHAR *d, const WCHAR *s) { while ((*d++ = *s++)) ; }
static int weq(const WCHAR *a, const WCHAR *b) { while (*a && *a == *b) a++, b++; return *a == *b; }

/* ---- 表示 (コンソールなら UTF-16 のまま、リダイレクト先には UTF-8) -------------------------------------------- */
static void say(const WCHAR *s)
{
    HANDLE h = GetStdHandle(STD_OUTPUT_HANDLE);
    DWORD mode, n;
    if (GetConsoleMode(h, &mode)) {
        WriteConsoleW(h, s, wlen(s), &n, 0);
    } else {
        char buf[2048];
        int k = WideCharToMultiByte(CP_UTF8, 0, s, -1, buf, sizeof buf, 0, 0);
        if (k > 1) WriteFile(h, buf, k - 1, &n, 0);
    }
}

static int own_console;           /* ダブルクリック / ドラッグ & ドロップで開いたコンソール: 閉じる前に待つ */
static int prog_line;             /* 進み具合の行を出している: 次の行の前に改行する */
static int in_eof;                /* 入力が尽きた (リダイレクト) */
static void say_num(unsigned v);

/* ---- 色 (コンソールのときだけ)。値は Windows の文字の属性 (前景 = 下位 4 ビット、背景 = 上位 4 ビット)。
   Mac 版の層は SetConsoleTextAttribute を ANSI の色に置き換える ---- */
#define C_DIM 8
#define C_GREEN 10
#define C_CYAN 11
#define C_RED 12
#define C_MAGENTA 13
#define C_YELLOW 14
#define C_WHITE 15
#define C_TITLE 0x1f              /* 青地に白 */
#define C_DONE 0x20               /* 緑地に黒 */
#define C_BAR_ON 0x20             /* 進み具合の済んだ所: 緑地 */
#define C_BAR_OFF 0x80            /* まだの所: 灰地 */
static int use_color;
static WORD def_attr = 7;

static void color_init(void)
{
    CONSOLE_SCREEN_BUFFER_INFO ci;
    if (GetConsoleScreenBufferInfo(GetStdHandle(STD_OUTPUT_HANDLE), &ci)) use_color = 1, def_attr = ci.wAttributes;
}

static void tint(WORD a)          /* 0 = 元の色。前景だけの指定なら、背景は元のまま */
{
    if (!use_color) return;
    if (!a) a = def_attr;
    else if (a < 0x10) a = (WORD)(a | (def_attr & 0xf0));
    SetConsoleTextAttribute(GetStdHandle(STD_OUTPUT_HANDLE), a);
}

static void line_end(void) { if (prog_line) say(L"\r\n"), prog_line = 0; }

static void close_wait(void)
{
    if (own_console) {
        WCHAR c[4];
        DWORD n;
        say(L"\r\n  Enter で閉じます");
        ReadConsoleW(GetStdHandle(STD_INPUT_HANDLE), c, 1, &n, 0);
    }
}

/* 結果 (成功 / 失敗 / 見つからない / 不一致 / 中止) と、あればその理由を出して終わる。自分で開いた窓なら閉じる前に待つ */
static void finish_why(const WCHAR *word, int code, const WCHAR *why)
{
    static const WCHAR *const text[5] = {L"完了しました", L"失敗しました", L"見つかりませんでした", L"終わりましたが、照合が合いません", L"中止しました"};
    line_end();
    say(L"\r\n  ");
    tint(code == 0 ? C_GREEN : code == 1 ? C_RED : C_YELLOW);
    say(L"["), say(word), say(L"]");
    tint(0);
    say(L" "), say(text[code]);
    if (why) say(L" ("), say(why), say(L")");
    say(L"\r\n");
    close_wait();
    ExitProcess(code);
}

static void finish(const WCHAR *word, int code) { finish_why(word, code, 0); }
static void fail(const WCHAR *why) { finish_why(L"失敗", 1, why); }
static void not_found(const WCHAR *why) { finish_why(L"見つからない", 2, why); }

/* ---- 画面の部品: 題、手順の番号、OK / 注意 / 失敗の行、問い ---- */
static unsigned step_no;

static void ui_title(void)
{
    say(L"\r\n  ");
    tint(C_TITLE);
    say(L" SC-8850 カスタム・ファームウェア " PATCH_NAME_W L" ");
    tint(0);
    say(L"\r\n  ");
    tint(C_CYAN);
    say(L"================================================");
    tint(0);
    say(L"\r\n");
}

static void ui_step(const WCHAR *t)
{
    line_end();
    say(L"\r\n  ");
    tint(C_CYAN);
    say(L"["), say_num(++step_no), say(L"]");
    tint(0);
    say(L" ");
    tint(C_WHITE);
    say(t);
    tint(0);
    say(L"\r\n");
}

static void ui_mark(const WCHAR *mark, WORD c, const WCHAR *t)
{
    line_end();
    say(L"      ");
    tint(c);
    say(mark);
    tint(0);
    say(t);
}

static void ui_ok(const WCHAR *t) { ui_mark(L"OK  ", C_GREEN, t), say(L"\r\n"); }
static void ui_info(const WCHAR *t) { ui_mark(L"-   ", C_CYAN, t), say(L"\r\n"); }
static void ui_warn(const WCHAR *t) { ui_mark(L"注意 ", C_YELLOW, t), say(L"\r\n"); }
static void ui_err(const WCHAR *t) { ui_mark(L"失敗 ", C_RED, t), say(L"\r\n"); }
static void read_line(WCHAR *b, unsigned cap);

static void ui_input(const WCHAR *q, WCHAR *b, unsigned cap)
{
    ui_mark(L"？   ", C_MAGENTA, q);
    say(L": ");
    read_line(b, cap);
}

static int ui_ask(const WCHAR *q, int yes)     /* はい / いいえ。Enter だけなら yes、入力が尽きたら いいえ */
{
    WCHAR b[8];
    ui_mark(L"？   ", C_MAGENTA, q);
    say(yes ? L" [Y/n]: " : L" [y/N]: ");
    read_line(b, 8);
    if (in_eof) return say(L"\r\n"), 0;
    if (!b[0]) return yes;
    return (b[0] == L'y' || b[0] == L'Y') && (!b[1] || ((b[1] == L'e' || b[1] == L'E') && (b[2] == L's' || b[2] == L'S') && !b[3]));
}

static void ui_enter(const WCHAR *q)
{
    WCHAR b[4];
    ui_mark(L"→   ", C_MAGENTA, q);
    say(L" (Enter): ");
    read_line(b, 4);
    if (in_eof) say(L"\r\n"), Sleep(30000);
}

/* ---- ファイル ---------------------------------------------------------------------------------------------- */
static unsigned char *read_file(const WCHAR *path, unsigned *size)
{
    HANDLE h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, 0, OPEN_EXISTING, 0, 0);
    DWORD n, got;
    unsigned char *b;
    if (h == INVALID_HANDLE_VALUE) return 0;
    n = GetFileSize(h, 0);
    if (n == INVALID_FILE_SIZE || n > 64u << 20) { CloseHandle(h); return 0; }
    b = alloc(n + 1);
    if (!ReadFile(h, b, n, &got, 0) || got != n) { CloseHandle(h); release(b); return 0; }
    CloseHandle(h);
    *size = n;
    return b;
}

static int write_file(const WCHAR *path, const unsigned char *d, unsigned n)
{
    HANDLE h = CreateFileW(path, GENERIC_WRITE, 0, 0, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, 0);
    DWORD put;
    int ok;
    if (h == INVALID_HANDLE_VALUE) return 0;
    ok = WriteFile(h, d, n, &put, 0) && put == n;
    return CloseHandle(h) && ok;
}

static int is_dir(const WCHAR *p)
{
    DWORD a = GetFileAttributesW(p);
    return a != INVALID_FILE_ATTRIBUTES && (a & FILE_ATTRIBUTE_DIRECTORY);
}

static void join(WCHAR *out, const WCHAR *dir, const WCHAR *name)
{
    unsigned n;
    wcpy(out, dir);
    n = wlen(out);
    if (n && out[n - 1] != L'\\' && out[n - 1] != L'/') wcat(out, L"\\");
    wcat(out, name);
}

static void parent(WCHAR *p)      /* p の最後の区切りから後ろを落とす (区切りがなければ ".") */
{
    int i = (int)wlen(p) - 1;
    while (i >= 0 && (p[i] == L'\\' || p[i] == L'/')) p[i--] = 0;
    while (i >= 0 && p[i] != L'\\' && p[i] != L'/') i--;
    if (i < 0) wcpy(p, L".");
    else if (i == 0 || p[i - 1] == L':') p[i + 1] = 0;
    else p[i] = 0;
}

/* ---- SHA-256 ----------------------------------------------------------------------------------------------- */
static const unsigned K256[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01,
    0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc,
    0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08,
    0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
#define ROR(x, n) (((x) >> (n)) | ((x) << (32 - (n))))

static void sha_block(unsigned h[8], const unsigned char *p)
{
    unsigned w[64], a, b, c, d, e, f, g, k, i, t1, t2;
    for (i = 0; i < 16; i++) w[i] = (unsigned)p[4 * i] << 24 | (unsigned)p[4 * i + 1] << 16 | (unsigned)p[4 * i + 2] << 8 | p[4 * i + 3];
    for (; i < 64; i++)
        w[i] = w[i - 16] + (ROR(w[i - 15], 7) ^ ROR(w[i - 15], 18) ^ (w[i - 15] >> 3)) + w[i - 7] +
               (ROR(w[i - 2], 17) ^ ROR(w[i - 2], 19) ^ (w[i - 2] >> 10));
    a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], k = h[7];
    for (i = 0; i < 64; i++) {
        t1 = k + (ROR(e, 6) ^ ROR(e, 11) ^ ROR(e, 25)) + ((e & f) ^ (~e & g)) + K256[i] + w[i];
        t2 = (ROR(a, 2) ^ ROR(a, 13) ^ ROR(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
        k = g, g = f, f = e, e = d + t1, d = c, c = b, b = a, a = t1 + t2;
    }
    h[0] += a, h[1] += b, h[2] += c, h[3] += d, h[4] += e, h[5] += f, h[6] += g, h[7] += k;
}

static void sha256(const unsigned char *d, unsigned n, unsigned char out[32])
{
    unsigned h[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    unsigned char last[128];
    unsigned i, r = n % 64, tail = r < 56 ? 64 : 128;
    for (i = 0; i + 64 <= n; i += 64) sha_block(h, d + i);
    memset(last, 0, sizeof last);
    memcpy(last, d + i, r);
    last[r] = 0x80;
    last[tail - 5] = (unsigned char)(n >> 29);
    last[tail - 4] = (unsigned char)(n >> 21), last[tail - 3] = (unsigned char)(n >> 13);
    last[tail - 2] = (unsigned char)(n >> 5), last[tail - 1] = (unsigned char)(n << 3);
    for (i = 0; i < tail; i += 64) sha_block(h, last + i);
    for (i = 0; i < 32; i++) out[i] = (unsigned char)(h[i / 4] >> (24 - 8 * (i % 4)));
}

static int hex_eq(const unsigned char d[32], const char *hex)
{
    int i;
    for (i = 0; i < 32; i++) {
        int hi = hex[2 * i] <= '9' ? hex[2 * i] - '0' : hex[2 * i] - 'a' + 10;
        int lo = hex[2 * i + 1] <= '9' ? hex[2 * i + 1] - '0' : hex[2 * i + 1] - 'a' + 10;
        if (d[i] != (hi << 4 | lo)) return 0;
    }
    return 1;
}

/* ---- 純正アップデーターの読み込み ------------------------------------------------------------------------------ */
static unsigned vlq_read(const unsigned char *b, unsigned n, unsigned *q)
{
    unsigned v = 0;
    while (*q < n) {
        unsigned char x = b[(*q)++];
        v = v << 7 | (x & 0x7f);
        if (!(x & 0x80)) break;
    }
    return v;
}

/* SysEx の本体 (F0 の後ろ、F7 まで) を 1 つずつ渡す。0 = SMF が壊れている */
static int each_sysex(const unsigned char *d, unsigned n, unsigned char *img, unsigned *count, int *bad)
{
    unsigned p, ntr, t;
    if (n < 14 || memcmp(d, "MThd", 4)) return 0;
    ntr = d[10] << 8 | d[11];
    p = 8 + ((unsigned)d[4] << 24 | d[5] << 16 | d[6] << 8 | d[7]);
    for (t = 0; t < ntr; t++) {
        unsigned len, q = 0, rs = 0;
        const unsigned char *b;
        if (p + 8 > n || memcmp(d + p, "MTrk", 4)) return 0;
        len = (unsigned)d[p + 4] << 24 | d[p + 5] << 16 | d[p + 6] << 8 | d[p + 7];
        b = d + p + 8;
        p += 8 + len;
        if (p > n) return 0;
        while (q < len) {
            unsigned s;
            vlq_read(b, len, &q);
            if (q >= len) return 0;
            s = b[q];
            if (s == 0xff) {
                unsigned typ, m;
                if (q + 2 > len) return 0;
                typ = b[q + 1];
                q += 2;
                m = vlq_read(b, len, &q);
                q += m;
                if (typ == 0x2f) break;
            } else if (s == 0xf0 || s == 0xf7) {
                unsigned m, a, i, k, j;
                const unsigned char *x;
                q++;
                m = vlq_read(b, len, &q);
                if (q + m > len) return 0;
                x = b + q;              /* x = F0 の後ろ: 41 00 45 00 12 a3 a2 a1 a0 データ 和 F7 */
                q += m;
                if (s != 0xf0 || m < 13 || x[0] != 0x41 || x[1] != 0 || x[2] != 0x45 || x[3] != 0 || x[4] != 0x12 || x[m - 1] != 0xf7)
                    continue;
                for (i = 5, k = 0; i < m - 1; i++) k += x[i];
                if (k & 0x7f) { (*bad)++; continue; }
                a = ((unsigned)x[5] << 21 | x[6] << 14 | x[7] << 7 | x[8]) - BASE;
                for (i = 9, j = 0; i < m - 2; i += 8) {       /* 8 バイトごと: 上位ビットの束 + 7 バイト */
                    unsigned h = x[i], g;
                    for (g = 1; g < 8 && i + g < m - 2; g++, j++) {
                        if (a + j >= SIZE) return 0;
                        img[a + j] = (unsigned char)(x[i + g] | ((h >> (g - 1)) & 1) << 7);
                    }
                }
                (*count)++;
            } else {
                if (s & 0x80) rs = s, q++;
                q += ((rs & 0xf0) == 0xc0 || (rs & 0xf0) == 0xd0) ? 1 : 2;
            }
        }
    }
    return 1;
}

/* ---- 差分 ---------------------------------------------------------------------------------------------------- */
static unsigned be32(const unsigned char *p) { return (unsigned)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }

static int apply_patch(const unsigned char *stock, unsigned char *img)
{
    const unsigned char *p = patch_blob, *end = patch_blob + sizeof patch_blob;
    memcpy(img, stock, SIZE);
    if (memcmp(p, "SC8850P1", 8) || !hex_eq(p + 8, STOCK_SHA256) || !hex_eq(p + 40, RESULT_SHA256)) return 0;
    p += 72;
    while (p < end) {
        if (*p == 'C' && p + 13 <= end) {
            unsigned dst = be32(p + 1), src = be32(p + 5), n = be32(p + 9);
            if (dst + n > SIZE || src + n > SIZE) return 0;
            memcpy(img + dst, stock + src, n);
            p += 13;
        } else if (*p == 'D' && p + 9 <= end) {
            unsigned dst = be32(p + 1), n = be32(p + 5);
            if (dst + n > SIZE || p + 9 + n > end) return 0;
            memcpy(img + dst, p + 9, n);
            p += 9 + n;
        } else {
            return *p == 'E';
        }
    }
    return 0;
}

/* ---- 改造版の MIDI アップデーター (純正と同じ形: 64 KiB ごとに 1 本、1 メッセージ 224 バイト、125 ms 間隔) --------- */
static unsigned char *o;          /* 書き出し中のトラック */

static void put(unsigned char x) { *o++ = x; }
static void puts_(const unsigned char *s, unsigned n) { while (n--) *o++ = *s++; }
static void vlq(unsigned v)
{
    unsigned char t[5];
    int k = 0;
    t[k++] = v & 0x7f;
    while (v >>= 7) t[k++] = 0x80 | (v & 0x7f);
    while (k) put(t[--k]);
}

static void text(const char *s)
{
    unsigned n = 0;
    while (s[n]) n++;
    put(0xff), put(0x01), vlq(n), puts_((const unsigned char *)s, n);
}

static int write_smf(const WCHAR *path, unsigned char *trk, unsigned div)
{
    unsigned n = (unsigned)(o - trk);
    unsigned char *f = alloc(n + 22);
    static const unsigned char head[] = {'M', 'T', 'h', 'd', 0, 0, 0, 6, 0, 0, 0, 1};
    int ok;
    memcpy(f, head, 12);
    f[12] = (unsigned char)(div >> 8), f[13] = (unsigned char)div;
    memcpy(f + 14, "MTrk", 4);
    f[18] = (unsigned char)(n >> 24), f[19] = (unsigned char)(n >> 16), f[20] = (unsigned char)(n >> 8), f[21] = (unsigned char)n;
    memcpy(f + 22, trk, n);
    ok = write_file(path, f, n + 22);
    release(f);
    return ok;
}

/* 1 通 (F0 の後ろから F7 まで): DT1 デバイス 00 モデル 45 00、番地 = バス番地、7 バイトごとに上位ビットを集めた詰め方 */
static unsigned updater_msg(const unsigned char *img, unsigned off, unsigned n, unsigned char *m)
{
    unsigned a = BASE + off, k, sum;
    unsigned char *q = m;
    *q++ = 0x41, *q++ = 0x00, *q++ = 0x45, *q++ = 0x00, *q++ = 0x12;
    *q++ = (a >> 21) & 0x7f, *q++ = (a >> 14) & 0x7f, *q++ = (a >> 7) & 0x7f, *q++ = a & 0x7f;
    for (k = 0; k < n; k += 7) {
        unsigned g, h = 0, gn = n - k < 7 ? n - k : 7;
        for (g = 0; g < gn; g++) h |= ((img[off + k + g] >> 7) & 1u) << g;
        *q++ = (unsigned char)h;
        for (g = 0; g < gn; g++) *q++ = img[off + k + g] & 0x7f;
    }
    for (sum = 0, k = 5; k < (unsigned)(q - m); k++) sum += m[k];
    *q++ = (unsigned char)((0x80 - (sum & 0x7f)) & 0x7f);
    *q++ = 0xf7;
    return (unsigned)(q - m);
}

static int write_updater(const unsigned char *img, const WCHAR *dir, int skip_ff)
{
    static const unsigned char ts[] = {0xff, 0x58, 0x04, 0x04, 0x02, 0x18, 0x08};
    static const unsigned char tempo[] = {0xff, 0x51, 0x03, 0x2d, 0xc6, 0xc0};          /* 4 分音符 3 秒、24 tick: 125 ms */
    static const unsigned char unlock[] = {0xf0, 0x41, 0x10, 0x45, 0x00, 0x12, 0x7f, 0x01, 0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x7f, 0xf7};
    unsigned char *trk = alloc(0x40000);
    WCHAR path[1024], name[16];
    unsigned blk;
    for (blk = 0; blk < SIZE / 0x10000; blk++) {
        unsigned off, s = 0, i;
        char t[24] = "BLOCK", c[] = "CHECK SUM = 0000";
        o = trk;
        put(0), puts_(ts, sizeof ts), put(0), puts_(tempo, sizeof tempo), put(0);
        i = 5;
        if (blk >= 10) t[i++] = (char)('0' + blk / 10);
        t[i++] = (char)('0' + blk % 10);
        memcpy(t + i, " LODING", 8);
        text(t);
        for (off = blk * 0x10000; off < (blk + 1) * 0x10000; off += 224) {
            unsigned n = (blk + 1) * 0x10000 - off < 224 ? (blk + 1) * 0x10000 - off : 224, k, plen;
            unsigned char m[300];
            /* 起動 ROM は先にフラッシュ全体を消し、最後の番地で終わるメッセージの後で止まるので、FF だけのメッセージ (最後以外) は省いてよい */
            if (skip_ff && off + n < SIZE) {
                for (k = 0; k < n && img[off + k] == 0xff; k++) ;
                if (k == n) continue;
            }
            plen = updater_msg(img, off, n, m);
            put(1), put(0xf0), vlq(plen), puts_(m, plen);
        }
        for (i = blk * 0x10000; i < (blk + 1) * 0x10000; i += 2) s += (unsigned)img[i] << 8 | img[i + 1];
        for (i = 0; i < 4; i++) c[12 + i] = "0123456789ABCDEF"[(s >> (12 - 4 * i)) & 15];
        put(1), text(c);
        put(0), put(0xff), put(0x2f), put(0);
        wcpy(name, L"p0000.mid");
        name[3] = (WCHAR)(L'0' + blk / 10), name[4] = (WCHAR)(L'0' + blk % 10);
        join(path, dir, name);
        if (!write_smf(path, trk, 24)) { release(trk); return 0; }
    }
    o = trk;
    put(0), puts_(ts, sizeof ts), put(0), put(0xff), put(0x51), put(0x03), put(0x07), put(0xa1), put(0x20);
    put(24), put(0xf0), vlq(sizeof unlock - 1), puts_(unlock + 1, sizeof unlock - 1);
    put(0), put(0xff), put(0x2f), put(0);
    join(path, dir, L"erase.mid");
    if (!write_smf(path, trk, 96)) { release(trk); return 0; }
    release(trk);
    return 1;
}

/* ---- LHA (-lh0- / -lh5-、見出し level 0〜2) の展開: 純正の配布の自己解凍ファイル (SC8850_MIDI.exe) を開かずに読む ------ */
#define NC 510
#define NT 19
#define NP 14
#define CBIT 9
#define TBIT 5
#define PBIT 4

struct bits { const unsigned char *d; unsigned n, p, buf; int cnt; };

static unsigned peekb(struct bits *b, int k)
{
    while (b->cnt < k) {
        b->buf = (b->buf << 8) | (b->p < b->n ? b->d[b->p] : 0);
        b->p++, b->cnt += 8;
    }
    return (b->buf >> (b->cnt - k)) & ((1u << k) - 1);
}

static unsigned getb(struct bits *b, int k)
{
    unsigned v;
    if (!k) return 0;
    v = peekb(b, k);
    b->cnt -= k;
    b->buf &= (1u << b->cnt) - 1;
    return v;
}

/* 符号長から作る正準ハフマン (LHA の make_table と同じ割り当て)。single >= 0: 長さ 0 の 1 記号だけ (0 ビットで返す) */
struct huff { int single; unsigned short count[17], syms[NC]; };

static int huff_build(struct huff *h, const unsigned char *lens, int n)
{
    int l, i, k = 0;
    h->single = -1;
    memset(h->count, 0, sizeof h->count);
    for (i = 0; i < n; i++) {
        if (lens[i] > 16) return 0;
        h->count[lens[i]]++;
    }
    h->count[0] = 0;
    for (l = 1; l <= 16; l++)
        for (i = 0; i < n; i++)
            if (lens[i] == l) h->syms[k++] = (unsigned short)i;
    return 1;
}

static int huff_decode(const struct huff *h, struct bits *b)
{
    int l, code = 0, first = 0, idx = 0;
    if (h->single >= 0) return h->single;
    for (l = 1; l <= 16; l++) {
        int c = h->count[l];
        code |= (int)getb(b, 1);
        if (code - first >= 0 && code - first < c) return h->syms[idx + code - first];
        idx += c;
        first = (first + c) << 1;
        code <<= 1;
    }
    return -1;
}

static int read_pt(struct bits *b, struct huff *h, int nn, int nbit, int special)
{
    unsigned char lens[NT + 1];
    int n = (int)getb(b, nbit), i = 0;
    if (n == 0) { h->single = (int)getb(b, nbit); return 1; }
    if (n > nn) return 0;
    memset(lens, 0, sizeof lens);
    while (i < n) {
        int c = (int)getb(b, 3);
        if (c == 7)
            while (getb(b, 1)) if (++c > 16) return 0;
        lens[i++] = (unsigned char)c;
        if (i == special) {
            int z = (int)getb(b, 2);
            while (z-- > 0) { if (i >= nn) return 0; lens[i++] = 0; }
        }
    }
    return huff_build(h, lens, nn);
}

static int read_c(struct bits *b, struct huff *h, const struct huff *pt)
{
    static unsigned char lens[NC];
    int n = (int)getb(b, CBIT), i = 0;
    if (n == 0) { h->single = (int)getb(b, CBIT); return 1; }
    if (n > NC) return 0;
    memset(lens, 0, sizeof lens);
    while (i < n) {
        int c = huff_decode(pt, b);
        if (c < 0) return 0;
        if (c <= 2) {
            int z = c == 0 ? 1 : c == 1 ? (int)getb(b, 4) + 3 : (int)getb(b, CBIT) + 20;
            while (z-- > 0) { if (i >= NC) return 0; lens[i++] = 0; }
        } else {
            lens[i++] = (unsigned char)(c - 2);
        }
    }
    return huff_build(h, lens, NC);
}

static int lh5(const unsigned char *d, unsigned n, unsigned char *out, unsigned size)
{
    static struct huff pt, ch, pp;
    struct bits b = {d, n, 0, 0, 0};
    unsigned pos = 0, left = 0;
    while (pos < size) {
        int c;
        if (left == 0) {
            left = getb(&b, 16);
            if (!read_pt(&b, &pt, NT, TBIT, 3) || !read_c(&b, &ch, &pt) || !read_pt(&b, &pp, NP, PBIT, -1)) return 0;
        }
        left--;
        c = huff_decode(&ch, &b);
        if (c < 0) return 0;
        if (c < 256) {
            out[pos++] = (unsigned char)c;
        } else {
            int len = c - 253, j = huff_decode(&pp, &b), k;
            unsigned s;
            if (j < 0) return 0;
            if (j) j = (1 << (j - 1)) + (int)getb(&b, j - 1);
            if ((unsigned)j + 1 > pos) return 0;
            s = pos - (unsigned)j - 1;
            for (k = 0; k < len && pos < size; k++) out[pos++] = out[s + k];
        }
        if (b.p > n + 8) return 0;                  /* データの終わりを大きく越えた */
    }
    return 1;
}

static unsigned crc16(const unsigned char *d, unsigned n)
{
    unsigned c = 0, k;
    while (n--) {
        c ^= *d++;
        for (k = 0; k < 8; k++) c = c & 1 ? (c >> 1) ^ 0xa001 : c >> 1;
    }
    return c;
}

static unsigned le16(const unsigned char *p) { return p[0] | p[1] << 8; }
static unsigned le32(const unsigned char *p) { return p[0] | p[1] << 8 | p[2] << 16 | (unsigned)p[3] << 24; }

static unsigned char *files[16];  /* p0000.mid 〜 p0015.mid の中身 */
static unsigned file_size[16];

/* 名前が pNNNN.mid (大文字小文字は問わない) なら番号、でなければ -1 */
static int p_index(const unsigned char *name, unsigned n)
{
    unsigned i, s = 0;
    for (i = 0; i < n; i++)
        if (name[i] == '/' || name[i] == '\\' || name[i] == 0xff) s = i + 1;
    name += s, n -= s;
    if (n != 9 || (name[0] | 0x20) != 'p' || name[5] != '.' || (name[6] | 0x20) != 'm' || (name[7] | 0x20) != 'i' || (name[8] | 0x20) != 'd')
        return -1;
    for (i = 1; i < 5; i++)
        if (name[i] < '0' || name[i] > '9') return -1;
    i = (name[1] - '0') * 1000u + (name[2] - '0') * 100u + (name[3] - '0') * 10u + (name[4] - '0');
    return i < 16 ? (int)i : -1;
}

/* 書庫の中の pNNNN.mid を files[] へ。1 = 16 本そろった、0 = LHA でない / 足りない、-1 = 壊れている (CRC など) */
static int lha_load(const unsigned char *d, unsigned n)
{
    unsigned p, got = 0;
    for (p = 2; p + 22 < n; p++)
        if (d[p] == '-' && d[p + 1] == 'l' && d[p + 2] == 'h' && d[p + 4] == '-' && d[p + 18] <= 2) break;
    if (p + 22 >= n) return 0;
    p -= 2;
    while (p + 24 < n && d[p]) {
        unsigned lvl = d[p + 20], cs = le32(d + p + 7), size = le32(d + p + 11), crc, body, nlen = 0;
        const unsigned char *method = d + p + 2, *name = 0;
        int k;
        if (lvl == 2) {
            unsigned q = p + 24, e;
            body = p + le16(d + p);
            crc = le16(d + p + 21);
            while (q + 3 <= n && (e = le16(d + q)) != 0) {
                if (e < 3 || q + e > n) return -1;
                if (d[q + 2] == 1) name = d + q + 3, nlen = e - 3;
                q += e;
            }
        } else {
            nlen = d[p + 21];
            name = d + p + 22;
            if (p + 24 + nlen > n) return -1;
            crc = le16(d + p + 22 + nlen);
            body = p + d[p] + 2;
            if (lvl == 1) {
                unsigned q = body - 2, e;
                while (q + 3 <= n && (e = le16(d + q)) != 0) {
                    if (e < 3 || q + e > n || cs < e) return -1;
                    if (d[q + 2] == 1) name = d + q + 3, nlen = e - 3;
                    q += e, cs -= e;
                }
                body = q + 2;
            }
        }
        if (body > n || cs > n - body) return -1;
        k = name ? p_index(name, nlen) : -1;
        if (k >= 0 && !files[k]) {
            if (size > 4u << 20) return -1;
            files[k] = alloc(size + 1);
            file_size[k] = size;
            if (!memcmp(method, "-lh0-", 5)) {
                if (cs != size) return -1;
                memcpy(files[k], d + body, size);
            } else if (!memcmp(method, "-lh5-", 5)) {
                if (!lh5(d + body, cs, files[k], size)) return -1;
            } else {
                return -1;
            }
            if (crc16(files[k], size) != crc) return -1;
            got++;
        }
        p = body + cs;
    }
    return got == 16 ? 1 : 0;
}

static void drop_files(void)
{
    int k;
    for (k = 0; k < 16; k++) release(files[k]), files[k] = 0, file_size[k] = 0;
}

/* ---- 本体 ---------------------------------------------------------------------------------------------------- */
static int has_p0000(const WCHAR *dir)
{
    WCHAR p[1024];
    join(p, dir, L"p0000.mid");
    return GetFileAttributesW(p) != INVALID_FILE_ATTRIBUTES;
}

static int ends_mid(const WCHAR *p)
{
    unsigned n = wlen(p);
    return n >= 4 && p[n - 4] == L'.' && (p[n - 3] | 0x20) == L'm' && (p[n - 2] | 0x20) == L'i' && (p[n - 1] | 0x20) == L'd';
}

static int same_path(const WCHAR *a, const WCHAR *b)   /* 大文字小文字を問わずに比べる (ASCII の範囲) */
{
    for (; *a && *b; a++, b++) {
        WCHAR x = *a >= L'A' && *a <= L'Z' ? *a + 32 : *a, y = *b >= L'A' && *b <= L'Z' ? *b + 32 : *b;
        if (x != y) return 0;
    }
    return *a == *b;
}

/* ファイルを書庫として読む。1 = 純正アップデーターの 16 本がそろった、0 = 純正の書庫でない、-1 = 読めない / 壊れている */
static int load_archive(const WCHAR *path)
{
    unsigned n;
    unsigned char *d = read_file(path, &n);
    int r;
    if (!d) return -1;
    r = lha_load(d, n);
    release(d);
    if (r != 1) drop_files();
    return r;
}

/* フォルダーの中の純正の自己解凍ファイルを探して files[] へ (SC8850_MIDI.exe を先に、ほかの .exe も中身を見る。自分は除く) */
static int find_archive(const WCHAR *dir)
{
    WCHAR me[1024], pat[1024], found[1024];
    WIN32_FIND_DATAW fd;
    HANDLE h;
    GetModuleFileNameW(0, me, 1000);
    join(found, dir, L"SC8850_MIDI.exe");
    if (!same_path(found, me) && GetFileAttributesW(found) != INVALID_FILE_ATTRIBUTES && load_archive(found) == 1) return 1;
    join(pat, dir, L"*.exe");
    h = FindFirstFileW(pat, &fd);
    if (h == INVALID_HANDLE_VALUE) return 0;
    do {
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
        join(found, dir, fd.cFileName);
        if (!same_path(found, me) && fd.nFileSizeLow < (16u << 20) && !fd.nFileSizeHigh && load_archive(found) == 1) {
            FindClose(h);
            return 1;
        }
    } while (FindNextFileW(h, &fd));
    FindClose(h);
    return 0;
}

static int load_folder(const WCHAR *dir)   /* p0000.mid 〜 p0015.mid を files[] へ。1 = 16 本そろった */
{
    unsigned blk;
    WCHAR path[1024];
    for (blk = 0; blk < 16; blk++) {
        WCHAR name[16];
        wcpy(name, L"p0000.mid");
        name[3] = (WCHAR)(L'0' + blk / 10), name[4] = (WCHAR)(L'0' + blk % 10);
        join(path, dir, name);
        files[blk] = read_file(path, &file_size[blk]);
        if (!files[blk]) { drop_files(); return 0; }
    }
    return 1;
}

/* dir の中を探す: 自己解凍ファイル、解いた p0000.mid、1 段下のフォルダー (自己解凍ファイルを実行すると SC8850_MIDI\ に出る) の同じもの。
   1 = dir の中で見つけた、2 = dir 自身が解いたフォルダーだった、0 = ない */
static int find_in(const WCHAR *dir)
{
    WCHAR pat[1024], sub[1024];
    WIN32_FIND_DATAW fd;
    HANDLE h;
    if (find_archive(dir)) return 1;
    if (has_p0000(dir)) return load_folder(dir) ? 2 : 0;
    join(pat, dir, L"*");
    h = FindFirstFileW(pat, &fd);
    if (h == INVALID_HANDLE_VALUE) return 0;
    do {
        if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) || weq(fd.cFileName, L".") || weq(fd.cFileName, L"..")) continue;
        join(sub, dir, fd.cFileName);
        if (find_archive(sub) || (has_p0000(sub) && load_folder(sub))) {
            FindClose(h);
            return 1;
        }
    } while (FindNextFileW(h, &fd));
    FindClose(h);
    return 0;
}

/* ---- MIDI (winmm)。受け取りは呼び戻しを使わず、用意したバッファーの済みの印 (MHDR_DONE) を見て回る ------------------------ */
static void say_num(unsigned v)
{
    WCHAR b[12];
    int i = 11;
    b[i] = 0;
    do b[--i] = (WCHAR)(L'0' + v % 10), v /= 10; while (v);
    say(b + i);
}

static WCHAR lower(WCHAR c) { return c >= L'A' && c <= L'Z' ? (WCHAR)(c + 32) : c; }

static int contains(const WCHAR *hay, const WCHAR *needle)     /* 大文字小文字を問わない (ASCII の範囲) */
{
    unsigned i, k, n = wlen(needle);
    for (i = 0; hay[i]; i++) {
        for (k = 0; k < n && hay[i + k] && lower(hay[i + k]) == lower(needle[k]); k++) ;
        if (k == n) return 1;
    }
    return n == 0;
}

static int port_name(int out, unsigned i, WCHAR name[40])
{
    if (out) {
        MIDIOUTCAPSW c;
        if (midiOutGetDevCapsW(i, &c, sizeof c) != MMSYSERR_NOERROR) return 0;
        memcpy(name, c.szPname, sizeof c.szPname);
    } else {
        MIDIINCAPSW c;
        if (midiInGetDevCapsW(i, &c, sizeof c) != MMSYSERR_NOERROR) return 0;
        memcpy(name, c.szPname, sizeof c.szPname);
    }
    name[31] = 0;
    return 1;
}

static unsigned port_count(int out) { return out ? midiOutGetNumDevs() : midiInGetNumDevs(); }

/* want (番号か名前の一部) に合うポート。合わなければ -1 */
static int pick_port(int out, const WCHAR *want)
{
    unsigned i, n = port_count(out), v = 0;
    WCHAR name[40];
    const WCHAR *p;
    for (p = want; *p >= L'0' && *p <= L'9'; p++) v = v * 10 + (unsigned)(*p - L'0');
    if (*want && !*p && v < n) return (int)v;
    for (i = 0; i < n; i++)
        if (port_name(out, i, name) && weq(name, want)) return (int)i;
    for (i = 0; i < n; i++)
        if (port_name(out, i, name) && contains(name, want)) return (int)i;
    return -1;
}

static int numbered_alias(const WCHAR *n)          /* Windows が 2 番目からのポートに付ける "MIDIIN2 (…)" / "MIDIOUT2 (…)" */
{
    unsigned k = contains(n, L"midiout") ? 7 : 6;
    return (contains(n, L"midiin") || contains(n, L"midiout")) && n[k] >= L'0' && n[k] <= L'9';
}

/* 本体の USB の Part A。want で名前を指定できる */
static int module_port(int out, const WCHAR *want)
{
    unsigned i, n = port_count(out);
    int any = -1, plain = -1;
    WCHAR name[40];
    if (want && *want) return pick_port(out, want);
    for (i = 0; i < n; i++) {
        if (!port_name(out, i, name) || !contains(name, L"8850")) continue;
        if (contains(name, L"part a")) return (int)i;
        if (plain < 0 && !numbered_alias(name)) plain = (int)i;
        if (any < 0) any = (int)i;
    }
    return plain >= 0 ? plain : any;
}

static HMIDIOUT hout;
static HMIDIIN hin;
#define NBUF 64
#define BUFSZ 4096
static MIDIHDR ihdr[NBUF];
static unsigned char *ibuf;
static unsigned inext;

static int midi_send(const unsigned char *m, unsigned n)
{
    MIDIHDR h;
    unsigned char *copy = alloc(n);
    DWORD t;
    int ok;
    memcpy(copy, m, n);
    memset(&h, 0, sizeof h);
    h.lpData = (LPSTR)copy;
    h.dwBufferLength = n;
    midiOutPrepareHeader(hout, &h, sizeof h);
    ok = midiOutLongMsg(hout, &h, sizeof h) == MMSYSERR_NOERROR;
    for (t = timeGetTime(); ok && !(h.dwFlags & MHDR_DONE) && timeGetTime() - t < 10000; ) Sleep(1);
    midiOutUnprepareHeader(hout, &h, sizeof h);
    release(copy);
    return ok;
}

static int midi_in_open(int idx)
{
    unsigned i;
    if (midiInOpen(&hin, (UINT)idx, 0, 0, CALLBACK_NULL) != MMSYSERR_NOERROR) return 0;
    ibuf = alloc(NBUF * BUFSZ);
    for (i = 0; i < NBUF; i++) {
        memset(&ihdr[i], 0, sizeof ihdr[i]);
        ihdr[i].lpData = (LPSTR)(ibuf + i * BUFSZ);
        ihdr[i].dwBufferLength = BUFSZ;
        midiInPrepareHeader(hin, &ihdr[i], sizeof ihdr[i]);
        midiInAddBuffer(hin, &ihdr[i], sizeof ihdr[i]);
    }
    inext = 0;
    return midiInStart(hin) == MMSYSERR_NOERROR;
}

static void midi_close(void)
{
    unsigned i;
    if (hin) {
        midiInStop(hin);
        midiInReset(hin);
        for (i = 0; i < NBUF; i++) midiInUnprepareHeader(hin, &ihdr[i], sizeof ihdr[i]);
        midiInClose(hin);
        hin = 0;
    }
    if (hout) {
        midiOutReset(hout);
        midiOutClose(hout);
        hout = 0;
    }
}

/* SysEx の組み立て: 届いたバイトから F0 .. F7 を取り出して on へ */
static unsigned char sx[1024];
static unsigned sx_n;
static int sx_in;

static void midi_poll(void (*on)(const unsigned char *, unsigned))
{
    while (hin && (ihdr[inext].dwFlags & MHDR_DONE)) {     /* 足した順に返ってくる */
        MIDIHDR *h = &ihdr[inext];
        const unsigned char *d = (const unsigned char *)h->lpData;
        DWORD k;
        for (k = 0; k < h->dwBytesRecorded; k++) {
            unsigned char b = d[k];
            if (b >= 0xf8) continue;
            if (b == 0xf0) { sx_in = 1, sx_n = 0, sx[sx_n++] = b; continue; }
            if (!sx_in) continue;
            if ((b & 0x80) && b != 0xf7) { sx_in = 0; continue; }
            if (sx_n >= sizeof sx) { sx_in = 0; continue; }
            sx[sx_n++] = b;
            if (b == 0xf7) { sx_in = 0; on(sx, sx_n); }
        }
        midiInUnprepareHeader(hin, h, sizeof *h);
        h->dwFlags = 0, h->dwBytesRecorded = 0;
        midiInPrepareHeader(hin, h, sizeof *h);
        midiInAddBuffer(hin, h, sizeof *h);
        inext = (inext + 1) % NBUF;
    }
}

static void list_ports(void)
{
    unsigned i, n = port_count(1);
    WCHAR name[40];
    for (i = 0; i < n; i++) {
        if (!port_name(1, i, name)) continue;
        say_num(i), say(L": "), say(name), say(L"\r\n");
    }
}

/* ---- 選択肢 (引数なしで開いたとき) ------------------------------------------------------------------------------ */
/* 1 行読む (コンソールなら UTF-16、リダイレクトならバイト)。行末と前後の空白は落とす */
static void read_line(WCHAR *b, unsigned cap)
{
    HANDLE h = GetStdHandle(STD_INPUT_HANDLE);
    DWORD mode, n;
    unsigned k = 0;
    int con = GetConsoleMode(h, &mode);
    in_eof = 0;
    for (;;) {
        WCHAR c = 0;
        if (con) {
            if (!ReadConsoleW(h, &c, 1, &n, 0) || !n) break;
        } else {
            unsigned char x;
            if (!ReadFile(h, &x, 1, &n, 0) || !n) { if (!k) in_eof = 1; break; }
            c = x;
        }
        if (c == L'\n') break;
        if (c != L'\r' && k + 1 < cap) b[k++] = c;
    }
    while (k && b[k - 1] == L' ') k--;
    b[k] = 0;
}

/* 番号を聞く (lo〜hi 以外なら聞き直す)。入力が尽きたら -1 */
static int ask_num(const WCHAR *prompt, unsigned lo, unsigned hi)
{
    WCHAR b[16];
    for (;;) {
        unsigned v = 0;
        const WCHAR *p;
        say(prompt);
        b[0] = 1;
        read_line(b, 16);
        for (p = b; *p >= L'0' && *p <= L'9'; p++) v = v * 10 + (unsigned)(*p - L'0');
        if (*b && !*p && v >= lo && v <= hi) return (int)v;
        if (!*b) {
            HANDLE h = GetStdHandle(STD_INPUT_HANDLE);
            DWORD mode;
            if (!GetConsoleMode(h, &mode)) return -1;      /* リダイレクトで入力が尽きた */
        }
    }
}

/* ---- 進み具合のバー: \r[####------]  41%  を同じ行に上書きする (後ろに単位の付いた数を足す) ---------------------------------- */
static void say_tenths(unsigned v)                  /* 10 倍の値を「整数.小数 1 桁」で */
{
    WCHAR d[3] = {L'.', 0, 0};
    say_num(v / 10);
    d[1] = (WCHAR)(L'0' + v % 10);
    say(d);
}

#define BAR_W 24u
static void bar_line(unsigned per)
{
    WCHAR cells[BAR_W + 1];
    unsigned k, on = per * BAR_W / 100;
    say(L"\r      [");
    for (k = 0; k < BAR_W; k++) cells[k] = use_color ? L' ' : k < on ? L'#' : L'.';
    if (use_color) {
        cells[on] = 0, tint(C_BAR_ON), say(cells);
        cells[on] = L' ', cells[BAR_W] = 0, tint(C_BAR_OFF), say(cells + on), tint(0);
    } else {
        cells[BAR_W] = 0, say(cells);
    }
    say(L"] ");
    if (per < 100) say(L" ");
    if (per < 10) say(L" ");
    say_num(per), say(L"%  ");
    prog_line = 1;
}

static void say_big(unsigned v)                     /* 3 桁ごとに , で区切る */
{
    WCHAR b[20];
    int i = 19, d = 0;
    b[i] = 0;
    do {
        if (d && d % 3 == 0) b[--i] = L',';
        b[--i] = (WCHAR)(L'0' + v % 10), v /= 10, d++;
    } while (v);
    say(b + i);
}

static void say_hex4(unsigned v)
{
    WCHAR b[5];
    int k;
    for (k = 3; k >= 0; k--, v >>= 4) b[k] = (WCHAR)((v & 15) < 10 ? L'0' + (v & 15) : L'A' + (v & 15) - 10);
    b[4] = 0;
    say(b);
}

static void say_mmss(unsigned ms)
{
    unsigned s = ms / 1000;
    say_num(s / 60), say(s % 60 < 10 ? L":0" : L":"), say_num(s % 60);
}

static void say_left(unsigned ms)                   /* 推定の残り時間 */
{
    unsigned s = (ms + 500) / 1000;
    say(L"残り 約 ");
    if (s >= 60) say_num(s / 60), say(s % 60 < 10 ? L" 分 0" : L" 分 "), say_num(s % 60), say(L" 秒");
    else say_num(s), say(L" 秒");
}

/* DIN: 予定の全体時間に対する経過時間 (遅れたら 99% で待つ) */
static DWORD din_start, din_total, din_shown;
static void din_tick(int done)
{
    DWORD e = timeGetTime() - din_start;
    unsigned per;
    if (!din_total || (!done && e - din_shown < 200)) return;
    din_shown = e;
    if (done) e = din_total;
    per = e >= din_total ? (done ? 100 : 99) : (unsigned)((unsigned long long)e * 100 / din_total);
    bar_line(per);
    say_mmss(e < din_total ? e : din_total), say(L" / "), say_mmss(din_total);
    if (!done && e < din_total) say(L"  "), say_left(din_total - e);
    say(L"    ");
}

/* 純正のアップデーター (2000/11/28) の説明書の対象のシリアル No. (* は英数字 1 文字):
   *M91495〜*M99999、*N*****、*O00100〜*O09031。この範囲の外の本体には使わない
   (http://static.roland.com/support_archive/jp/SC-8850_1811948_readme_jp.html) */
static int serial_ok(const WCHAR *s)
{
    unsigned k, v = 0;
    WCHAR c;
    if (wlen(s) != 7) return 0;
    for (k = 2; k < 7; k++) {
        if (s[k] < L'0' || s[k] > L'9') return 0;
        v = v * 10 + (unsigned)(s[k] - L'0');
    }
    c = s[1] >= L'a' && s[1] <= L'z' ? (WCHAR)(s[1] - 32) : s[1];
    return (c == L'M' && v >= 91495) || c == L'N' || (c == L'O' && v >= 100 && v <= 9031);
}

/* 打った文字の前後の空白を除いて、a か b と同じか */
static int answer_is(const WCHAR *s, const WCHAR *a, const WCHAR *b)
{
    unsigned i = 0, n;
    while (s[i] == L' ' || s[i] == L'\t') i++;
    s += i;
    n = wlen(s);
    while (n && (s[n - 1] == L' ' || s[n - 1] == L'\t')) n--;
    return (n == wlen(a) && !memcmp(s, a, n * sizeof(WCHAR))) || (n == wlen(b) && !memcmp(s, b, n * sizeof(WCHAR)));
}

/* 本体のプログラム ROM の今の版が、差分の元の公式アップデーター (2000/11/28) と同じか。[F3] + PART [◀] + [DEC] を押したまま電源を
   入れると出る画面の Version 0113 / Build 0029。安全のための確かめなので、シリアル No. の答えにかかわらず、違えば書き込まない */
static int version_ok(const WCHAR *ver, const WCHAR *build)
{
    unsigned i = 0, n = 0, d = 0, top = 0;
    const WCHAR *q;
    if (answer_is(ver, L"0113", L"113") && answer_is(build, L"0029", L"29")) return 1;      /* 純正 */
    if (!answer_is(ver, L"113A", L"113a")) return 0;                                       /* 汎用版 G0001〜この版 (DIN で入れ替える) */
    for (q = &PATCH_NAME_W[1]; *q >= L'0' && *q <= L'9'; q++) top = top * 10 + (unsigned)(*q - L'0');   /* 上限は版の名前から (2026-12-19) */
    while (build[i] == L' ' || build[i] == L'\t') i++;
    for (; build[i] >= L'0' && build[i] <= L'9'; i++, d++) n = n * 10 + (unsigned)(build[i] - L'0');
    while (build[i] == L' ' || build[i] == L'\t') i++;
    return d && d <= 4 && !build[i] && n >= 1 && n <= top;
}

/* 本体のプログラム ROM が、この道具より新しい汎用版か (書き戻すかを聞く、2026-12-19 ユーザーの指示)。新しければその Build、でなければ 0 */
static unsigned version_newer(const WCHAR *ver, const WCHAR *build)
{
    unsigned i = 0, n = 0, d = 0, top = 0;
    const WCHAR *q;
    if (!answer_is(ver, L"113A", L"113a")) return 0;
    for (q = &PATCH_NAME_W[1]; *q >= L'0' && *q <= L'9'; q++) top = top * 10 + (unsigned)(*q - L'0');
    while (build[i] == L' ' || build[i] == L'\t') i++;
    for (; build[i] >= L'0' && build[i] <= L'9'; i++, d++) n = n * 10 + (unsigned)(build[i] - L'0');
    while (build[i] == L' ' || build[i] == L'\t') i++;
    return (d && d <= 4 && !build[i] && n > top) ? n : 0;
}

/* ---- DIN で純正の起動 ROM の書き換えモードへ流す ([F2][EDIT][EXIT][MUTE] を押したまま電源、背面スイッチ MIDI、MIDI IN 2) -- */
#define ERASE_WAIT_MS 60000u       /* 合言葉の後、全域の消去 (1 ブロック最大約 3 秒 x 16) が終わるまで */
#define INTERVAL_MS 125u           /* 純正のアップデーターと同じ 1 通 125 ms (272 バイトは 31250 bps で 87 ms) */
#define BLOCK_GAP_MS 500u
#define MIN_GAP_MS 120u            /* 遅れた通の次も、送ってからこれだけは空ける (起動 ROM が書く間に次のバイトが来ないよう) */

static void wait_until(DWORD t) { while ((int)(t - timeGetTime()) > 0) din_tick(0), Sleep(1); }

static int din_send(const unsigned char *img, int port, int skip_ff, unsigned erase_wait)
{
    static const unsigned char unlock[] = {0xf0, 0x41, 0x10, 0x45, 0x00, 0x12, 0x7f, 0x01, 0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x7f, 0xf7};
    unsigned char m[300];
    unsigned blk, off, k;
    DWORD t, last;
    unsigned count = 0;
    for (blk = 0; blk < SIZE / 0x10000; blk++)        /* 送る通数 (下と同じ区切りと省き方) → 予定の全体時間 */
        for (off = blk * 0x10000; off < (blk + 1) * 0x10000; off += 224) {
            unsigned n = (blk + 1) * 0x10000 - off < 224 ? (blk + 1) * 0x10000 - off : 224;
            if (skip_ff && off + n < SIZE) {
                for (k = 0; k < n && img[off + k] == 0xff; k++) ;
                if (k == n) continue;
            }
            count++;
        }
    if (midiOutOpen(&hout, (UINT)port, 0, 0, CALLBACK_NULL) != MMSYSERR_NOERROR) return 0;
    if (!midi_send(unlock, sizeof unlock)) return 0;
    din_start = timeGetTime(), din_shown = 0u - 1000u;   /* 最初の 1 回はすぐ描く */
    din_total = erase_wait + count * INTERVAL_MS + (SIZE / 0x10000) * BLOCK_GAP_MS + 1000;
    din_tick(0);
    wait_until(din_start + erase_wait);
    t = last = timeGetTime();
    for (blk = 0; blk < SIZE / 0x10000; blk++) {      /* write_updater と同じ区切り: 64 KiB ごとに頭から 224 バイトずつ */
        for (off = blk * 0x10000; off < (blk + 1) * 0x10000; off += 224) {
            unsigned n = (blk + 1) * 0x10000 - off < 224 ? (blk + 1) * 0x10000 - off : 224;
            if (skip_ff && off + n < SIZE) {
                for (k = 0; k < n && img[off + k] == 0xff; k++) ;
                if (k == n) continue;
            }
            m[0] = 0xf0;
            n = updater_msg(img, off, n, m + 1) + 1;
            t += INTERVAL_MS;
            wait_until((int)(t - (last + MIN_GAP_MS)) > 0 ? t : last + MIN_GAP_MS);
            last = timeGetTime();
            if (!midi_send(m, n)) return 0;
        }
        t += BLOCK_GAP_MS;
    }
    wait_until(t + 1000);                       /* 最後の通が線を通り終えるまで */
    din_tick(1);
    midi_close();
    return 1;
}

/* ---- ROM の吸い出し (本体にこの改造ファームウェアが入っていること。USB、Part A) ----------------------------------------- */
/* 命令 30 10 00 src a(5) n(4): src 0 = CPU のバス (a = 番地)、1 = XP0 の波形 ROM の窓 (a = バンク << 10 | ページ)。256 バイトずつ返る */
#define DUMP_CHUNK 1024u                /* 1 回に頼む通数 (256 KiB) */
static unsigned char *got_data;    /* 今の依頼の n 通ぶん (256 バイトずつ) */
static unsigned char got_flag[DUMP_CHUNK];
static unsigned got_lo, got_n, got_new;
static int got_end;

/* 進み具合: バイトで数え、推定の残り時間を出す。prog_done は済んだ塊の通数、got_count は今の塊で届いた通数 (1 通 256 バイト) */
static unsigned prog_done, prog_total, got_count, prog_shown = ~0u;
static DWORD prog_time, prog_t0;

static void progress(int force)
{
    unsigned done = prog_done + got_count, per;
    DWORD el;
    if (!prog_total) return;
    if (done > prog_total) done = prog_total;
    if (!force && (done == prog_shown || timeGetTime() - prog_time < 200)) return;
    prog_shown = done, prog_time = timeGetTime();
    el = prog_time - prog_t0;
    per = (unsigned)((unsigned long long)done * 100 / prog_total);
    bar_line(per);
    say_big(done * 256), say(L" / "), say_big(prog_total * 256), say(L" バイト");
    if (done && done < prog_total && el > 1000) say(L"  "), say_left((unsigned)((unsigned long long)el * (prog_total - done) / done));
    say(L"    ");
}

static unsigned unsept(const unsigned char *b, unsigned n) { unsigned v = 0; while (n--) v = v << 7 | *b++; return v; }

static unsigned got_a;             /* 頼んだ a: 違う返事 (前の依頼の遅れた返事) は捨てる */

static void on_discard(const unsigned char *m, unsigned n) { (void)m, (void)n; }

static void on_dump(const unsigned char *m, unsigned n)
{
    static const unsigned char head[] = {0xf0, 0x41, 0x10, 0x45, 0x12, 0x30, 0x7f, 0x10};
    unsigned i, k, sum = 0, idx, s32 = 0, o;
    unsigned char d[256];
    if (n < 12 || memcmp(m, head, 8)) return;
    for (k = 5; k < n - 1; k++) sum += m[k];
    if (sum & 0x7f) return;
    if (m[8] == 0x7f && n == 16) { got_end = 1; return; }
    if (n != 8 + 308 + 2 || unsept(m + 9, 5) != got_a) return;
    idx = unsept(m + 14, 4);
    for (i = 0, o = 0; i < 293; i += 8)          /* 7 バイトずつ: 上位ビットを集めた 1 バイト + 下位 7 ビット */
        for (k = 0; k < 7 && i + 1 + k < 293; k++) d[o++] = (unsigned char)(m[18 + i + 1 + k] | ((m[18 + i] >> k) & 1) << 7);
    if (o != 256) return;
    for (k = 0; k < 256; k++) s32 += d[k];
    if (s32 != unsept(m + 311, 5)) return;
    idx += got_lo;
    if (idx < got_n && !got_flag[idx]) {
        memcpy(got_data + idx * 256, d, 256);
        got_flag[idx] = 1;
        got_new++;
        got_count++;
    }
}

static void put_sept(unsigned char *q, unsigned v, unsigned n) { while (n--) q[n] = v & 0x7f, v >>= 7; }

static void dump_ask(int src, unsigned a, unsigned n, unsigned timeout)
{
    unsigned char m[20];
    unsigned k, sum = 0;
    DWORD t;
    m[0] = 0xf0, m[1] = 0x41, m[2] = 0x10, m[3] = 0x45, m[4] = 0x12, m[5] = 0x30, m[6] = 0x10, m[7] = 0x00, m[8] = (unsigned char)src;
    put_sept(m + 9, a, 5);
    put_sept(m + 14, n, 4);
    for (k = 5; k < 18; k++) sum += m[k];
    m[18] = (unsigned char)((0x80 - (sum & 0x7f)) & 0x7f), m[19] = 0xf7;
    midi_poll(on_discard);                      /* 前の残りを捨てる */
    got_end = 0, got_a = a;
    midi_send(m, 20);
    for (t = timeGetTime(); timeGetTime() - t < timeout && !got_end; ) {
        unsigned before = got_new;
        midi_poll(on_dump);
        progress(0);
        if (got_new != before) t = timeGetTime();
        else Sleep(1);
    }
}

/* XP から見た波形の位置 → 窓の (バンク << 10 | ページ)。4 MiB の ROM 8 個、バンク = 個 << 4 | MiB (実機で確認) */
static unsigned wave_window(unsigned off) { return ((off >> 22) << 4 | ((off >> 20) & 3)) << 10 | ((off >> 10) & 0x3ff); }

/* addr から n 通 (DUMP_CHUNK 以内、波形なら同じ 1 MiB の中) を out へ。欠けた通は頼み直す。60 秒なにも増えなければ 0 */
static int dump_chunk(int src, unsigned addr, unsigned char *out, unsigned n)
{
    unsigned lo, hi;
    DWORD last = timeGetTime();
    got_data = out, got_n = n;
    memset(got_flag, 0, sizeof got_flag);
    got_count = 0;
    for (;;) {
        for (lo = 0; lo < n && got_flag[lo]; lo++) ;
        if (lo == n) {
            prog_done += n, got_count = 0;
            progress(1);
            return 1;
        }
        if (timeGetTime() - last > 60000) return 0;
        for (hi = n; got_flag[hi - 1]; hi--) ;
        if (src) lo -= lo % 4;
        got_lo = lo;
        got_new = 0;
        dump_ask(src, src == 0 ? addr + lo * 256 : wave_window(addr) + lo / 4, hi - lo, 2000);
        if (got_new) last = timeGetTime();
    }
}

/* 書き出す名前 (頭に sc8850_)。波形は XP から見た並びの 32 MiB 1 つ (チップごとには分けない) */
static const WCHAR *const ROM_NAMES[3] = {L"sc8850_boot.bin", L"sc8850_data.bin", L"sc8850_wave.bin"};
static const char *const ROM_SHA[3] = {SHA_BOOT, SHA_DATA, SHA_WAVE};

static int open_module(const WCHAR *want);
static const WCHAR *const ROM_LABELS[3] = {L"CPU の内蔵 ROM", L"データ ROM", L"波形 ROM"};

/* CPU のバスから 256 バイトを 1 通だけ読む (すぐ答えなければ 0)。本体を開いてから呼ぶ */
static int read_block(unsigned a, unsigned char *out)
{
    got_data = out, got_n = 1, got_lo = 0, got_new = 0, got_count = 0;
    memset(got_flag, 0, sizeof got_flag);
    prog_total = 0;
    dump_ask(0, a, 1, 1500);
    return got_flag[0];
}

/* 本体のデータ ROM の版の欄 (末尾 0x1fffd0〜): 版と番号。純正は 0112 / 0028 */
static int data_version(unsigned *ver, unsigned *num)
{
    unsigned char b[256];
    if (!read_block(0xd00000u + 0x1fff00u, b)) return 0;
    *ver = be32(b + 0xd0), *num = be32(b + 0xd4);
    return 1;
}

/* 吸い出して書き出す。prog (純正の像、なければ 0) は吸い出しではなく更新データから作ったもので、sc8850_program.bin に書く。
   1 = すべて既知の中身と一致、2 = 書いたが違う、0 = 失敗、-1 = 本体が見つからない */
static int dump_all(const WCHAR *dir, const WCHAR *want, const unsigned char *prog)
{
    static const unsigned base[3] = {0x000000, 0xd00000, 0}, size[3] = {0x10000, 0x200000, 0x2000000};
    unsigned char *buf, h[32];
    WCHAR path[1024];
    unsigned r, k, ver, num;
    int same = 1, o = open_module(want);
    if (o <= 0) return o;
    if (!is_dir(dir) && !CreateDirectoryW(dir, 0)) { midi_close(); return 0; }
    buf = alloc(0x2000000);
    if (!read_block(0, buf)) { midi_close(); release(buf); return -1; }   /* ROM の吸い出しに答えない (この改造版ではない) */
    if (data_version(&ver, &num) && ver != 0x0112) {
        ui_mark(L"注意 ", C_YELLOW, L"本体のデータ ROM は書き換えられています (版 ");
        say_hex4(ver), say(L"、番号 "), say_hex4(num), say(L")。吸い出しはできますが、純正の中身ではありません\r\n");
    }
    if (prog) {
        join(path, dir, L"sc8850_program.bin");
        if (!write_file(path, prog, SIZE)) { midi_close(); release(buf); return 0; }
    }
    for (r = 0; r < 3; r++) {
        int ok;
        line_end();
        say(L"      ");
        tint(C_CYAN);
        say_num(r + 1), say(L"/3");
        tint(0);
        say(L"  "), say(ROM_LABELS[r]), say(L" ("), say(ROM_NAMES[r]), say(L"、"), say_big(size[r]), say(L" バイト)\r\n");
        prog_done = 0, prog_total = size[r] / 256, prog_shown = ~0u, prog_t0 = timeGetTime(), got_count = 0;
        progress(1);
        for (k = 0; k < size[r]; k += DUMP_CHUNK * 256) {
            unsigned n = size[r] - k < DUMP_CHUNK * 256 ? (size[r] - k) / 256 : DUMP_CHUNK;
            if (!(r < 2 ? dump_chunk(0, base[r] + k, buf + k, n) : dump_chunk(1, k, buf + k, n))) { midi_close(); release(buf); return 0; }
        }
        join(path, dir, ROM_NAMES[r]);
        if (!write_file(path, buf, size[r])) { midi_close(); release(buf); return 0; }
        sha256(buf, size[r], h);
        ok = hex_eq(h, ROM_SHA[r]);
        same &= ok;
        bar_line(100);
        say_big(size[r]), say(L" バイト  "), say_mmss(timeGetTime() - prog_t0), say(L" で完了");
        if (!ok) say(L"  (既知の中身と違います)");
        say(L"          ");
        line_end();
    }
    prog_total = 0;
    midi_close();
    release(buf);
    return same ? 1 : 2;
}

/* ---- データ ROM の書き換え (本体にこの改造ファームウェアが入っていること。USB、Part A) ----------------------------------
   吸い出したデータ ROM (純正) に差分を当て、違う語だけを書き換えの命令で送る: 30 00 00 01 BEGIN (データ ROM)、30 01 00 番地(3) 詰めたデータ STORE、
   30 02 00 STATUS、30 03 00 b HASH (b = 32〜63)、30 04 00 件数(3) 和(5) COMMIT。返事は 30 7F cc ... (Python 版の --data と同じ) */
#define DSIZE 0x200000u
#define W_MAXDATA 224u
#define W_GAP 16u
static unsigned w_hash[512];
static unsigned char w_have[512];
static unsigned w_nhave, w_stat[3];
static int w_stat_ok, w_data = 1;       /* w_data: 1 = データ ROM のハッシュを受ける、0 = プログラム ROM のハッシュを受ける */

static void on_w(const unsigned char *m, unsigned n)
{
    unsigned k, sum = 0;
    const unsigned char *p;
    if (n < 10 || m[0] != 0xf0 || m[1] != 0x41 || m[3] != 0x45 || m[4] != 0x12 || m[5] != 0x30 || m[6] != 0x7f) return;
    for (k = 5; k < n - 1; k++) sum += m[k];
    if (sum & 0x7f) return;
    p = m + 8, n -= 10;
    if (m[7] == 3 && n == 81 && !(p[0] & 32) == !w_data)
        for (k = 0; k < 16; k++) {
            unsigned i = (p[0] & 31) * 16 + k;
            if (!w_have[i]) w_have[i] = 1, w_nhave++;
            w_hash[i] = unsept(p + 1 + 5 * k, 5);
        }
    if (m[7] == 2 && n >= 13) w_stat[0] = p[1], w_stat[1] = unsept(p + 2, 3), w_stat[2] = unsept(p + 5, 5), w_stat_ok = 1;
}

static int w_send(unsigned cmd, const unsigned char *d, unsigned n)
{
    static unsigned char m[400];
    unsigned k, sum = 0;
    m[0] = 0xf0, m[1] = 0x41, m[2] = 0x10, m[3] = 0x45, m[4] = 0x12, m[5] = 0x30, m[6] = (unsigned char)cmd, m[7] = 0;
    for (k = 0; k < n; k++) m[8 + k] = d[k];
    for (k = 5; k < 8 + n; k++) sum += m[k];
    m[8 + n] = (unsigned char)((0x80 - (sum & 0x7f)) & 0x7f), m[9 + n] = 0xf7;
    return midi_send(m, n + 10);
}

static unsigned w_page_hash(const unsigned char *img, unsigned page)
{
    unsigned s1 = 0, s2 = 0, k;
    const unsigned char *q = img + page * 0x1000;
    for (k = 0; k < 0x1000; k += 2) s1 += (unsigned)q[k] << 8 | q[k + 1], s2 += s1;
    return (s2 << 16) | (s1 & 0xffff);
}

static int data_hashes(void)            /* 1 = 512 ページそろった */
{
    unsigned b;
    memset(w_have, 0, sizeof w_have), w_nhave = 0, w_data = 1;
    for (b = 32; b < 64; b++) {
        unsigned char x = (unsigned char)b;
        DWORD t;
        midi_poll(on_w);
        if (!w_send(3, &x, 1)) return 0;
        for (t = timeGetTime(); timeGetTime() - t < 1000 && !w_have[(b - 32) * 16 + 15]; ) midi_poll(on_w), Sleep(2);
    }
    return w_nhave == 512;
}

/* データ ROM の差分 (data_blob): 'SC8850D1' 純正の SHA-256 結果の SHA-256、(番地 4 B、長さ 2 B、バイト列) の並び、長さ 0 で終わり */
static int data_apply(const unsigned char *old, unsigned char *img)
{
    unsigned q = 72;
    if (DATA_BLOB_N < 80 || memcmp(data_blob, "SC8850D1", 8)) return 0;
    memcpy(img, old, DSIZE);
    for (;;) {
        unsigned dst = be32(data_blob + q), n = (unsigned)data_blob[q + 4] << 8 | data_blob[q + 5];
        q += 6;
        if (!n) return 1;
        if (dst + n > DSIZE || q + n > DATA_BLOB_N) return 0;
        memcpy(img + dst, data_blob + q, n);
        q += n;
    }
}

static int open_module(const WCHAR *want)   /* 1 = 開けた、-1 = 本体が見つからない、0 = 開けない */
{
    int o = module_port(1, want), in = module_port(0, want);
    if (o < 0 || in < 0) return -1;
    if (midiOutOpen(&hout, (UINT)o, 0, 0, CALLBACK_NULL) != MMSYSERR_NOERROR) return 0;
    if (!midi_in_open(in)) { midi_close(); return 0; }
    Sleep(600);
    return 1;
}

/* old から img への違う語を W_GAP 以内でまとめて送り (BEGIN、STORE)、STATUS で揃ったことを確かめる。dev = 1 はデータ ROM。
   limit (0 = なし) は書き込み部の置き場の大きさで、記録 (中身 + 8 バイト) の合計がこれを超えるなら何も送らずに -3。1 = 揃った、0 = 失敗 */
static int w_stage(const unsigned char *old, const unsigned char *img, unsigned size, int dev, unsigned *count_out, unsigned *total_out, unsigned limit)
{
    static unsigned char pk[300];
    unsigned o, total = 0, count = 0, nmsg = 0, sent = 0, bytes = 0;
    int r;
    /* 違う語を W_GAP 以内でまとめて送る。先に数える (進み具合と置き場の大きさのため) */
    for (r = 0; r < 2; r++) {
        unsigned start = 0, last = 0, have = 0;
        if (r == 1) {
            unsigned char one = 1;
            if (limit && bytes > limit) return -3;
            prog_line = 0;
            if (!w_send(0, &one, dev ? 1u : 0u)) return 0;
        }
        for (o = 0; o <= size; o += 2) {
            int diff = o < size && (old[o] != img[o] || old[o + 1] != img[o + 1]);
            /* 切る: 離れた次の差か、4 KiB のページの境目 (記録はページをまたげない。本体が「番地が不正」で断る) か、終わり */
            int cut = have && ((diff && o - last > W_GAP) || o % 0x1000 == 0 || o == size);
            if (cut) {                                             /* ひとまとまり [start, last) を送る */
                unsigned a;
                for (a = start; a < last; a += W_MAXDATA) {
                    unsigned len = last - a < W_MAXDATA ? last - a : W_MAXDATA, i, j, q = 3;
                    if (r == 0) { nmsg++, bytes += len + 8; continue; }
                    put_sept(pk, a, 3);
                    for (i = 0; i < len; i += 7) {             /* 7 バイトずつ: 上位ビットを集めた 1 バイト + 下位 7 ビット */
                        unsigned char hb = 0;
                        for (j = 0; j < 7 && i + j < len; j++) hb |= (unsigned char)(((img[a + i + j] >> 7) & 1) << j);
                        pk[q++] = hb;
                        for (j = 0; j < 7 && i + j < len; j++) pk[q++] = img[a + i + j] & 0x7f;
                    }
                    for (i = 0; i < len; i++) total += img[a + i];
                    total += a, count++;
                    if (!w_send(1, pk, q)) return 0;
                    Sleep(50);
                    bar_line(++sent * 100 / nmsg);
                }
                have = 0;
            }
            if (diff && o < size) {
                if (!have) start = o, have = 1;
                last = o + 2;
            }
        }
    }
    midi_poll(on_discard);
    w_stat_ok = 0;
    if (!w_send(2, 0, 0)) return 0;
    {
        DWORD t;
        for (t = timeGetTime(); timeGetTime() - t < 3000 && !w_stat_ok; ) midi_poll(on_w), Sleep(5);
    }
    if (!w_stat_ok || w_stat[0] || w_stat[1] != count || w_stat[2] != total) return 0;
    *count_out = count, *total_out = total;
    return 1;
}

/* 1 = 書けた (照合も一致)、2 = 書いたが照合が合わない、0 = 失敗、-1 = 本体が見つからない、-2 = 吸い出しが純正でない */
static int data_write(const WCHAR *file, const WCHAR *want)
{
    unsigned char *old, *img, h[32], pk[16];
    unsigned n, k, total = 0, count = 0, tries;
    int r;
    old = read_file(file, &n);
    if (!old || n != DSIZE) return -2;
    sha256(old, DSIZE, h);
    if (!hex_eq(h, SHA_DATA)) return -2;
    img = alloc(DSIZE);
    if (!data_apply(old, img)) return 0;
    sha256(img, DSIZE, h);
    if (!hex_eq(h, DATA_RESULT_SHA256)) return 0;
    r = open_module(want);
    if (r <= 0) return r;
    for (tries = 0; tries < 3 && !data_hashes(); tries++) ;
    if (w_nhave != 512) { midi_close(); return -1; }
    for (k = 0; k < 512 && w_hash[k] == w_page_hash(img, k); k++) ;
    if (k == 512) { midi_close(); return 1; }                 /* 書いてある */
    for (k = 0; k < 512; k++) if (w_hash[k] != w_page_hash(old, k)) { midi_close(); return -2; }
    r = w_stage(old, img, DSIZE, 1, &count, &total, 0);
    if (r != 1) { midi_close(); return 0; }
    put_sept(pk, count, 3), put_sept(pk + 3, total, 5);
    w_send(4, pk, 8);
    Sleep(500);
    midi_close();
    ui_enter(L"本体の画面に「* Update complete! *」が出たら、電源を入れ直してください。立ち上がったら");
    for (tries = 0; tries < 30; tries++) {                    /* 本体が USB に戻るまで */
        if (open_module(want) <= 0) { Sleep(2000); continue; }
        k = data_hashes();
        midi_close();
        if (k) {
            for (k = 0; k < 512 && w_hash[k] == w_page_hash(img, k); k++) ;
            return k == 512 ? 1 : 2;
        }
        Sleep(2000);
    }
    return -1;
}

/* ---- USB でプログラム ROM を書く (同じ系統の改造版: USB の書き込み部と吸い出しの命令を持つものが入った本体) --------------
   違うページを本体から吸い出しの命令で読み、語の差だけを送る (書き込み部の置き場は 80 KiB なので、ページ丸ごとは送らない)。
   1 = 書けた (照合も一致)、2 = 書いたが照合が合わない、0 = 失敗、-1 = 本体が見つからないか書き換えに答えない、
   -3 = 違いが大きすぎる、-4 = プログラム ROM を読めない (吸い出しの命令がない版) */
#define PSTAGE_MAX 0x14000u
static int prog_hashes(void)            /* 1 = 256 ページそろった */
{
    unsigned b;
    memset(w_have, 0, sizeof w_have), w_nhave = 0, w_data = 0;
    for (b = 0; b < 16; b++) {
        unsigned char x = (unsigned char)b;
        DWORD t;
        midi_poll(on_w);
        if (!w_send(3, &x, 1)) return 0;
        for (t = timeGetTime(); timeGetTime() - t < 1000 && !w_have[b * 16 + 15]; ) midi_poll(on_w), Sleep(2);
    }
    return w_nhave == 256;
}

static int prog_write(const unsigned char *img, const WCHAR *want)
{
    unsigned char *old, pk[16];
    unsigned k, np = 0, total = 0, count = 0, tries;
    int r = open_module(want);
    if (r <= 0) return r;
    for (tries = 0; tries < 3 && !prog_hashes(); tries++) ;
    if (w_nhave != 256) { midi_close(); return -1; }
    for (k = 0; k < 256; k++) if (w_hash[k] != w_page_hash(img, k)) np++;
    if (!np) { midi_close(); return 1; }                      /* 書いてある */
    old = alloc(SIZE);
    memcpy(old, img, SIZE);
    prog_done = 0, prog_total = np * 16, prog_shown = ~0u, prog_t0 = timeGetTime();   /* 違うページを読む進み具合 (1 ページ 16 通) */
    for (k = 0; k < 256; k++) {
        if (w_hash[k] == w_page_hash(img, k)) continue;
        if (!dump_chunk(0, 0x200000u + k * 0x1000u, old + k * 0x1000u, 16)) { midi_close(); return -4; }
        if (w_page_hash(old, k) != w_hash[k]) { midi_close(); return 0; }
    }
    line_end();
    r = w_stage(old, img, SIZE, 0, &count, &total, PSTAGE_MAX);
    if (r != 1) { midi_close(); return r == -3 ? -3 : 0; }
    put_sept(pk, count, 3), put_sept(pk + 3, total, 5);
    w_send(4, pk, 8);
    Sleep(500);
    midi_close();
    ui_enter(L"本体の画面に「* Update complete! *」が出たら、電源を入れ直してください (開発版は自動で立ち上がります)。立ち上がったら");
    for (tries = 0; tries < 30; tries++) {                    /* 本体が USB に戻るまで */
        if (open_module(want) <= 0) { Sleep(2000); continue; }
        k = prog_hashes();
        midi_close();
        if (k) {
            for (k = 0; k < 256 && w_hash[k] == w_page_hash(img, k); k++) ;
            return k == 256 ? 1 : 2;
        }
        Sleep(2000);
    }
    return -1;
}

/* ---- 純正のアップデーターが見つからないとき: Roland の配布元から取ってくる (同封はしない) ----------------------
   大きさと SHA-256 で純正と確かめてから dir\SC8850_MIDI.exe に置く。1 = 取ってきた、0 = 取らない、-1 = 取れない、-2 = 中身が違う */
#define STOCK_URL L"http://lib.roland.co.jp/support/jp/downloads/res/1811948/SC8850_MIDI.exe"
#define STOCK_SFX_SIZE 435023u
#define STOCK_SFX_SHA256 "d12cc7ef71a00b0bde8e532ef6faa7b532bae57a40c3e75b3e976b7fbcba0a6b"
static int fetch_stock(const WCHAR *dir)
{
    WCHAR path[1024];
    HINTERNET net, h;
    unsigned char *d, hash[32];
    unsigned n = 0;
    DWORD got = 0;
    ui_info(L"純正のアップデーター (SC8850_MIDI.exe) がないので、Roland の配布元から取得します");
    ui_mark(L"    ", C_DIM, STOCK_URL), say(L"\r\n");
    net = InternetOpenW(L"sc8850-patcher", INTERNET_OPEN_TYPE_PRECONFIG, 0, 0, 0);
    if (!net) return -1;
    h = InternetOpenUrlW(net, STOCK_URL, 0, 0, INTERNET_FLAG_RELOAD | INTERNET_FLAG_NO_CACHE_WRITE, 0);
    if (!h) { InternetCloseHandle(net); return -1; }
    d = alloc(STOCK_SFX_SIZE + 8192);
    while (n <= STOCK_SFX_SIZE && InternetReadFile(h, d + n, 4096, &got) && got) n += got;
    InternetCloseHandle(h);
    InternetCloseHandle(net);
    sha256(d, n, hash);
    if (n != STOCK_SFX_SIZE || !hex_eq(hash, STOCK_SFX_SHA256)) { release(d); return -2; }
    join(path, dir, L"SC8850_MIDI.exe");
    if (!write_file(path, d, n)) { release(d); return -1; }
    release(d);
    ui_mark(L"OK  ", C_GREEN, L"取得しました (SC8850_MIDI.exe、"), say_big(n), say(L" バイト)\r\n");
    return 1;
}

static void get_stock(const WCHAR *dir)            /* 取ってくる。取れなければ終わる */
{
    int f = fetch_stock(dir);
    if (f == -1) fail(L"純正のアップデーターを取得できませんでした (ネットワークを確かめてください)");
    if (f == -2) fail(L"取得したファイルが純正のアップデーターと違うため、置きませんでした");
}

/* DIN で書き込む前の確かめ: プログラム ROM の版 (違えば、シリアル No. にかかわらず止める) とシリアル No. */
static void din_checks(void)
{
    WCHAR v[16], b[16];
    ui_info(L"[F3] + PART [◀] + [DEC] を押したまま本体の電源を入れると、プログラム ROM の版の画面が出ます");
    ui_input(L"画面の Version (4 桁)", v, 16);
    ui_input(L"画面の Build (4 桁)", b, 16);
    if (version_newer(v, b)) {                      /* 未来の版: 古い版へ書き戻すかを聞く (既定はいいえ) */
        ui_warn(L"この道具 (" PATCH_NAME_W L") より新しい版が入っています");
        if (!ui_ask(PATCH_NAME_W L" に書き戻しますか？", 0)) finish(L"中止", 4);
    } else if (!version_ok(v, b)) {
        ui_err(L"プログラム ROM の版が、純正の Version 0113 / Build 0029 でも汎用版の 113A でもないため、書き込みません");
        finish(L"中止", 4);
    }
    ui_ok(L"プログラム ROM の版を確かめました");
    ui_input(L"本体背面のシリアル No.", b, 16);
    if (!serial_ok(b)) {                            /* 範囲の外でも、自己責任なら続けられる */
        ui_warn(L"純正のアップデーターの説明書の対象 (*M91495〜*M99999、*N*****、*O00100〜*O09031) の外です");
        if (!ui_ask(L"自己責任で続けますか？", 0)) finish(L"中止", 4);
    } else {
        ui_ok(L"シリアル No. は対象の範囲です");
    }
}

static void din_ready(void)
{
    ui_info(L"MIDI インターフェースの OUT を本体の MIDI IN 2 につなぎ、背面のスイッチを MIDI にしてください");
    ui_enter(L"[F2][EDIT][EXIT][MUTE] を押したまま本体の電源を入れ、Program Updater の画面になったら");
}

static int ask_port(void)                           /* DIN で送る出力ポートを選んでもらう */
{
    unsigned i, n = port_count(1);
    WCHAR name[40], b[16];
    if (!n) not_found(L"MIDI の出力ポートがありません");
    for (i = 0; i < n; i++) {
        if (!port_name(1, i, name)) continue;
        say(L"          ");
        tint(C_CYAN);
        say_num(i);
        tint(0);
        say(L": "), say(name), say(L"\r\n");
    }
    for (;;) {
        unsigned v = 0;
        const WCHAR *q;
        ui_input(L"DIN で送る MIDI の出力ポートの番号", b, 16);
        for (q = b; *q >= L'0' && *q <= L'9'; q++) v = v * 10 + (unsigned)(*q - L'0');
        if (*b && !*q && v < n) return (int)v;
        if (in_eof) fail(L"ポートが選ばれませんでした");
    }
}

/* 純正のアップデーターを探し (なければ取得し)、差分を当てた改造版の像を返す */
static unsigned char *build_image(const WCHAR *dir)
{
    unsigned char *stock = alloc(SIZE), *img = alloc(SIZE), h[32];
    unsigned count = 0, blk;
    int bad = 0;
    if (find_in(dir)) {
        ui_ok(L"純正のアップデーターがあります");
    } else {
        get_stock(dir);
        if (!find_in(dir)) not_found(L"純正のアップデーターがありません");
    }
    memset(stock, 0xff, SIZE);
    for (blk = 0; blk < 16; blk++)
        if (!each_sysex(files[blk], file_size[blk], stock, &count, &bad)) fail(L"純正のアップデーターが SMF として壊れています");
    drop_files();
    if (bad) fail(L"純正のアップデーターに検査和の合わないメッセージがあります");
    sha256(stock, SIZE, h);
    if (!hex_eq(h, STOCK_SHA256)) fail(L"純正のプログラム・アップデーター (2000/11/28 版) ではありません");
    if (!apply_patch(stock, img)) fail(L"差分が壊れています");
    sha256(img, SIZE, h);
    if (!hex_eq(h, RESULT_SHA256)) fail(L"差分を当てた結果が合いません");
    release(stock);
    return img;
}

/* 改造版のアップデーターのフォルダーを読み戻して復号し、像と同じか */
static int updater_ok(const WCHAR *dir)
{
    unsigned char *img = alloc(SIZE), h[32];
    unsigned blk;
    int bad = 0, ok = 1;
    WCHAR name[16], path[1024];
    memset(img, 0xff, SIZE);
    for (blk = 0; blk < 16 && ok; blk++) {
        unsigned n, n2 = 0;
        unsigned char *d;
        wcpy(name, L"p0000.mid");
        name[3] = (WCHAR)(L'0' + blk / 10), name[4] = (WCHAR)(L'0' + blk % 10);
        join(path, dir, name);
        d = read_file(path, &n);
        if (!d || !each_sysex(d, n, img, &n2, &bad)) ok = 0;
        release(d);
    }
    if (ok) sha256(img, SIZE, h), ok = !bad && hex_eq(h, RESULT_SHA256);
    release(img);
    return ok;
}

static int file_is(const WCHAR *path, unsigned size, const char *sha)    /* 大きさと (あれば) SHA-256 が合う */
{
    unsigned n;
    unsigned char *d = read_file(path, &n), h[32];
    int ok = d && n == size;
    if (ok && sha) sha256(d, n, h), ok = hex_eq(h, sha);
    release(d);
    return ok;
}

/* SC8850_ROM に吸い出しがそろっているか (内蔵 ROM と波形 ROM は既知の中身、データ ROM は大きさだけ) */
static int roms_ok(const WCHAR *romdir)
{
    WCHAR path[1024];
    join(path, romdir, L"sc8850_boot.bin");
    if (!file_is(path, 0x10000, SHA_BOOT)) return 0;
    join(path, romdir, L"sc8850_wave.bin");
    if (!file_is(path, 0x2000000, SHA_WAVE)) return 0;
    join(path, romdir, L"sc8850_data.bin");
    return file_is(path, DSIZE, 0);
}

/* 本体を調べる。found = USB で見える、ours = 書き込み部が答える、ver / build = プログラム ROM の版表示 (読めなければ -1)、
   dver / dnum = データ ROM の版の欄 (has_data = 読めた) */
struct dev { int found, ours, ver, build, has_data; unsigned dver, dnum; };

static void probe(const WCHAR *want, struct dev *d)
{
    static const unsigned char acc[8] = {0x90, 0x02, 0x00, 0x0b, 0x00, 0x09, 0x00, 0x09};   /* mov.w @(4,pc),r0; rts; nop; nop */
    unsigned char b[256], q[256];
    unsigned k, tries;
    memset(d, 0, sizeof *d);
    d->ver = d->build = -1;
    if (open_module(want) <= 0) return;
    d->found = 1;
    for (tries = 0; tries < 2 && !prog_hashes() && w_nhave; tries++) ;   /* まったく答えなければ 1 回で見切る */
    d->ours = w_nhave == 256;
    if (d->ours && read_block(0x29ae00u, b))        /* VERSION 画面の 2 つの読み出し関数の番地 (0x29ae78 / 0x29ae7c) */
        for (k = 0; k < 2; k++) {
            unsigned a = be32(b + 0x78 + 4 * k), o = a & 0xff;
            if (o <= 0xf6 && read_block(a - o, q) && !memcmp(q + o, acc, 8)) {
                if (k) d->build = q[o + 8] << 8 | q[o + 9];
                else d->ver = q[o + 8] << 8 | q[o + 9];
            }
        }
    if (d->ours) d->has_data = data_version(&d->dver, &d->dnum);
    midi_close();
}

static int bcd_value(int v)                         /* 16 ビットの BCD → 10 進 (BCD でなければ -1) */
{
    int r = 0, k;
    if (v < 0) return -1;
    for (k = 12; k >= 0; k -= 4) {
        int x = (v >> k) & 15;
        if (x > 9) return -1;
        r = r * 10 + x;
    }
    return r;
}

static void din_flow(const unsigned char *img, unsigned erase_wait)
{
    int p;
    ui_step(L"DIN で書き込みます");
    din_checks();
    p = ask_port();
    din_ready();
    ui_info(L"書き込んでいます。途中で電源を切ったり、ケーブルを抜いたりしないでください (約 8 分)");
    if (!din_send(img, p, 1, erase_wait)) fail(L"MIDI で送れません");
    line_end();
    ui_ok(L"書き込みが終わりました");
    ui_info(L"本体の電源を切り、背面のスイッチを USB にして USB ケーブルをつなぎ、電源を入れてください");
    ui_enter(L"立ち上がったら");
}

/* 引数なしで開いたとき: 本体の状態を見て、書き込み・更新・吸い出し・データ ROM の書き換えを順に進める */
static void wizard(const WCHAR *want, unsigned erase_wait)
{
    WCHAR here[1024], romdir[1024], outdir[1024], path[1024];
    const WCHAR *q = &PATCH_NAME_W[1];
    unsigned char *img = 0;
    struct dev d;
    int num = 0, build, r;
    while (*q) num = num * 10 + (*q++ - L'0');
    GetModuleFileNameW(0, here, 1000);
    parent(here);
    join(romdir, here, L"SC8850_ROM");
    join(outdir, here, L"SC8850_" PATCH_NAME_W);
    own_console = 1;
    ui_title();
    for (;;) {
        ui_step(L"本体を確かめています (USB)");
        probe(want, &d);
        if (!d.ours) {
            if (d.found) {
                ui_warn(L"USB で SC-8850 が見つかりましたが、書き込み部が答えません (純正か、別の系統の改造版です)");
            } else {
                ui_warn(L"USB で SC-8850 が見つかりません");
                ui_info(L"改造版が入っているなら、USB ケーブルと背面のスイッチ (USB) を確かめてください");
            }
            if (!ui_ask(L"DIN で " PATCH_NAME_W L" を書き込みますか？", 1)) finish(L"中止", 4);
            ui_step(PATCH_NAME_W L" を用意しています");
            if (!img) img = build_image(here);
            if (updater_ok(outdir)) {
                ui_ok(L"改造版のアップデーターは生成済みです (SC8850_" PATCH_NAME_W L")");
            } else {
                if ((!is_dir(outdir) && !CreateDirectoryW(outdir, 0)) || !write_updater(img, outdir, 1))
                    fail(L"改造版のアップデーターのフォルダーに書けません");
                ui_ok(L"改造版のアップデーターを生成しました (SC8850_" PATCH_NAME_W L")");
            }
            din_flow(img, erase_wait);
            continue;
        }
        if (d.ver < 0) {
            ui_warn(L"同じ系統の改造版が入っていますが、版を読めません (G0001〜G0003)");
            ui_info(L"この版からは USB で更新できません。DIN で書き込んでください");
            if (!ui_ask(L"DIN で " PATCH_NAME_W L" を書き込みますか？", 1)) finish(L"中止", 4);
            ui_step(PATCH_NAME_W L" を用意しています");
            if (!img) img = build_image(here);
            din_flow(img, erase_wait);
            continue;
        }
        build = bcd_value(d.build);
        if (d.ver == 0x113A && build == num) {
            ui_mark(L"OK  ", C_GREEN, PATCH_NAME_W L" が入っています (Version 113A / Build "), say_hex4((unsigned)d.build), say(L")\r\n");
            break;
        }
        if (d.ver == 0x113A && build > num) {
            ui_mark(L"注意 ", C_YELLOW, L"この道具 (" PATCH_NAME_W L") より新しい版が入っています (Build "), say_hex4((unsigned)d.build), say(L")\r\n");
            if (!ui_ask(L"USB で " PATCH_NAME_W L" に書き戻しますか？", 0)) {   /* 書き戻すかを聞く (既定はいいえ、2026-12-19) */
                ui_info(L"何もせずに終わります");
                close_wait();
                ExitProcess(0);
            }
            ui_step(PATCH_NAME_W L" に書き戻しています (USB)");
        } else {
            ui_mark(L"注意 ", C_YELLOW, d.ver == 0x113A ? L"古い汎用版が入っています (Version " : L"開発版が入っています (Version ");
            say_hex4((unsigned)d.ver);
            if (d.build >= 0) say(L" / Build "), say_hex4((unsigned)d.build);
            say(L")\r\n");
            if (!ui_ask(L"USB で " PATCH_NAME_W L" に更新しますか？", 1)) finish(L"中止", 4);
            ui_step(PATCH_NAME_W L" に更新しています (USB)");
        }
        if (!img) img = build_image(here);
        r = prog_write(img, want);
        if (r == 2) fail(L"書いたあとのハッシュが合いません");
        if (r == -1) not_found(L"本体が USB の書き換えに答えません");
        if (r == -3) fail(L"違いが大きすぎて USB では送れません (DIN で書き込んでください)");
        if (r == -4) fail(L"本体のプログラム ROM を読めません");
        if (r != 1) fail(L"書き換えの途中で止まりました");
        ui_ok(PATCH_NAME_W L" に更新しました");
    }
    ui_step(L"ROM の吸い出し");
    if (roms_ok(romdir)) {
        ui_ok(L"吸い出し済みです (SC8850_ROM)");
    } else if (ui_ask(L"本体の ROM を吸い出して保存しますか？ (約 8 分)", 1)) {
        unsigned char *stock = 0, h[32];
        unsigned count = 0, blk;
        int bad = 0;
        if (find_in(here)) {                        /* 純正があれば、そこから sc8850_program.bin を作る */
            stock = alloc(SIZE);
            memset(stock, 0xff, SIZE);
            for (blk = 0; blk < 16 && !bad; blk++)
                if (!each_sysex(files[blk], file_size[blk], stock, &count, &bad)) bad = 1;
            drop_files();
            sha256(stock, SIZE, h);
            if (bad || !hex_eq(h, STOCK_SHA256)) release(stock), stock = 0;
        }
        r = dump_all(romdir, want, stock);
        if (r == 1) ui_ok(L"吸い出して SC8850_ROM に保存しました (すべて既知の中身と一致)");
        else if (r == 2 && d.has_data && d.dver != 0x0112 && roms_ok(romdir))
            ui_ok(L"吸い出して SC8850_ROM に保存しました (データ ROM は書き換え済みの中身です)");
        else if (r == 2) ui_warn(L"吸い出して保存しましたが、既知の中身と違うものがあります");
        else if (r < 0) not_found(L"本体が ROM の吸い出しに答えません");
        else fail(L"吸い出しの途中で止まりました");
    } else {
        ui_info(L"吸い出しは行いませんでした");
    }
    ui_step(L"データ ROM");
    if (!d.has_data) {
        ui_warn(L"データ ROM の版を読めませんでした");
    } else if (d.dver == 0x0112) {
        ui_info(L"データ ROM は純正のままです。書き換えると、XG の音色・ドラム・キットの選び方と音色ごとの大きさの補いが働きます (推奨)");
        join(path, romdir, L"sc8850_data.bin");
        if (!DATA_BLOB_N) {
            ui_info(L"この版にはデータ ROM の差分がありません");
        } else if (!file_is(path, DSIZE, SHA_DATA)) {
            ui_info(L"書き換えには純正のデータ ROM の吸い出し (SC8850_ROM\\sc8850_data.bin) が要ります。先に吸い出してください");
        } else if (ui_ask(L"データ ROM を書き換えますか？ (約 1 分)", 1)) {
            r = data_write(path, want);
            if (r == 1) ui_ok(L"データ ROM を書き換えました");
            else if (r == 2) fail(L"書いたあとのデータ ROM の照合が合いません");
            else if (r == -1) not_found(L"本体がデータ ROM の書き換えに答えません");
            else if (r == -2) fail(L"本体のデータ ROM が吸い出しと違います");
            else fail(L"書き換えの途中で止まりました");
        }
    } else {
        ui_mark(L"OK  ", C_GREEN, L"データ ROM は書き換え済みです (版 "), say_hex4(d.dver), say(L"、番号 "), say_hex4(d.dnum), say(L")");
        if (d.dver == 0x112C && d.dnum == 3) say(L"。中身は " PATCH_NAME_W L" のものと同じです");
        say(L"\r\n");
    }
    line_end();
    say(L"\r\n  ");
    tint(C_DONE);
    say(L" もう何もすることはありません。 ");
    tint(0);
    say(L"\r\n");
    close_wait();
    ExitProcess(0);
}

void start(void)
{
    int argc, i, skip_ff = 0, want_bin = 0, bad = 0, no_arg, ports = 0, dump = 0, data = 0, usb = 0;
    WCHAR **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    WCHAR in[1024] = {0}, out[1024] = {0}, path[1024], dumpdir[1024] = {0}, datafile[1024] = {0};
    const WCHAR *din = 0, *port = 0;
    unsigned char *stock, *img, h[32];
    unsigned count = 0, blk, erase_wait = ERASE_WAIT_MS;
    DWORD procs[2];

    own_console = GetConsoleProcessList(procs, 2) == 1;
    for (i = 1; argv && i < argc; i++) {
        if (weq(argv[i], L"--skip-ff")) skip_ff = 1;
        else if (weq(argv[i], L"--bin")) want_bin = 1;
        else if (weq(argv[i], L"--ports")) ports = 1;
        else if (weq(argv[i], L"--din") && i + 1 < argc) din = argv[++i];
        else if (weq(argv[i], L"--port") && i + 1 < argc) port = argv[++i];
        else if (weq(argv[i], L"--usb")) usb = 1;
        else if (weq(argv[i], L"--erase-wait") && i + 1 < argc) {      /* 試験用 (秒) */
            const WCHAR *q = argv[++i];
            for (erase_wait = 0; *q >= L'0' && *q <= L'9'; q++) erase_wait = erase_wait * 10 + (unsigned)(*q - L'0');
            erase_wait *= 1000;
        } else if (weq(argv[i], L"--data")) {
            data = 1;
            if (i + 1 < argc && argv[i + 1][0] != L'-') wcpy(datafile, argv[++i]);
        } else if (weq(argv[i], L"--dump")) {
            dump = 1;
            if (i + 1 < argc && argv[i + 1][0] != L'-') wcpy(dumpdir, argv[++i]);
        }
        else if (!in[0]) wcpy(in, argv[i]);
        else if (!out[0]) wcpy(out, argv[i]);
    }
    timeBeginPeriod(1);
    color_init();
    if (argc <= 1) wizard(port, erase_wait);        /* 引数なし (ダブルクリック): 本体の状態を見て順に進める */
    if (ports) {                                    /* MIDI の出力ポートの一覧 */
        list_ports();
        ExitProcess(0);
    }
    if (data) {                                     /* 吸い出したデータ ROM に差分を当てて本体へ書く */
        int r;
        if (!DATA_BLOB_N) fail(L"この版にはデータ ROM の差分がありません");
        if (!datafile[0]) {
            GetModuleFileNameW(0, datafile, 1000);
            parent(datafile);
            join(path, datafile, L"SC8850_ROM");
            join(datafile, path, L"sc8850_data.bin");
        }
        r = data_write(datafile, port);
        if (r == 1) finish(L"成功", 0);
        if (r == 2) finish(L"不一致", 3);
        if (r == -1) not_found(L"本体が見つからないか、データ ROM の書き換えに答えません");
        if (r == -2) fail(L"純正のデータ ROM の吸い出しではないか、本体の中身が吸い出しと違います");
        fail(L"書き換えの途中で止まりました");
    }
    if (dump) {                                     /* 本体から ROM を吸い出す */
        int r;
        if (!dumpdir[0]) {
            GetModuleFileNameW(0, dumpdir, 1000);
            parent(dumpdir);
            join(path, dumpdir, L"SC8850_ROM");
            wcpy(dumpdir, path);
        }
        {                                           /* 道具のフォルダーに純正があれば、そこから sc8850_program.bin を作る */
            WCHAR here[1024];
            GetModuleFileNameW(0, here, 1000);
            parent(here);
            if (find_in(here)) {
                stock = alloc(SIZE);
                memset(stock, 0xff, SIZE);
                for (blk = 0; blk < 16 && !bad; blk++)
                    if (!each_sysex(files[blk], file_size[blk], stock, &count, &bad)) bad = 1;
                drop_files();
                sha256(stock, SIZE, h);
                if (bad || !hex_eq(h, STOCK_SHA256)) release(stock), stock = 0;
            } else {
                stock = 0;
            }
        }
        r = dump_all(dumpdir, port, stock);
        if (r == 1) finish(L"成功", 0);
        if (r == 2) finish(L"不一致", 3);
        if (r < 0) not_found(L"本体が見つからないか、ROM の吸い出しに答えません");
        fail(L"吸い出しの途中で止まりました");
    }
    no_arg = !in[0];
    if (no_arg) {                                   /* 引数なし: exe のフォルダーから探し、そこに作る */
        GetModuleFileNameW(0, in, 1000);
        parent(in);
    }
    /* 純正を files[] へ。in は出力を作るフォルダーにそろえる (出力の既定は in\SC8850_GNNNN) */
    if (is_dir(in)) {
        int r = find_in(in);
        if (!r && no_arg) {                         /* 道具のフォルダーになければ、Roland の配布元から取ってくる */
            get_stock(in);
            r = find_in(in);
        }
        if (!r) not_found(L"フォルダーの中に純正のアップデーターがありません");
        if (r == 2 && !no_arg) parent(in);          /* 解いたフォルダーを落とされたら、その隣に */
    } else if (ends_mid(in)) {                      /* .mid を落とされたら、そのフォルダーの隣に */
        parent(in);
        if (!load_folder(in)) not_found(L"p0000.mid 〜 p0015.mid がそろっていません");
        parent(in);
    } else {                                        /* 自己解凍ファイルを落とされたら、その隣に */
        int r = load_archive(in);
        if (r == 0) not_found(L"純正の自己解凍ファイルではありません");
        if (r < 0) fail(L"読めないか、壊れています (展開の検査が合いません)");
        parent(in);
    }
    if (!out[0]) join(out, in, L"SC8850_" PATCH_NAME_W);

    stock = alloc(SIZE);
    img = alloc(SIZE);
    memset(stock, 0xff, SIZE);
    for (blk = 0; blk < 16; blk++)
        if (!each_sysex(files[blk], file_size[blk], stock, &count, &bad)) fail(L"SMF として壊れています");
    drop_files();
    if (bad) fail(L"検査和の合わないメッセージがあります");
    sha256(stock, SIZE, h);
    if (!hex_eq(h, STOCK_SHA256)) fail(L"純正のプログラム・アップデーター (2000/11/28 版) ではありません");
    if (!apply_patch(stock, img)) fail(L"差分が壊れています");
    sha256(img, SIZE, h);
    if (!hex_eq(h, RESULT_SHA256)) fail(L"差分を当てた結果が合いません");
    if (usb) {                                      /* USB で、同じ系統の改造版が入った本体へ書く (書き込み部が答えることで版の確かめに代える) */
        int r = prog_write(img, port);
        if (r == 1) finish(L"成功", 0);
        if (r == 2) finish(L"不一致", 3);
        if (r == -1) not_found(L"本体が見つからないか、USB の書き換えに答えません (同じ系統の改造版ではありません)");
        if (r == -3) fail(L"違いが大きすぎて USB では送れません (DIN で書き込んでください)");
        if (r == -4) fail(L"本体のプログラム ROM を読めません (吸い出しの命令がない版です。DIN で書き込んでください)");
        fail(L"書き換えの途中で止まりました");
    }
    if (din) {                                      /* DIN で本体へ流す (アップデーターのフォルダーは作らない) */
        int p = pick_port(1, din);
        if (p < 0) not_found(L"MIDI の出力ポートが見つかりません");
        din_checks();
        if (!din_send(img, p, skip_ff, erase_wait)) fail(L"MIDI で送れません");
        finish(L"成功", 0);
    }
    if (!is_dir(out) && !CreateDirectoryW(out, 0)) fail(L"出力フォルダーを作れません");
    if (!write_updater(img, out, skip_ff)) fail(L"出力フォルダーに書けません");
    memset(stock, 0xff, SIZE);                      /* 書き出したアップデーターを読み戻して復号し、像と同じか確かめる */
    for (blk = 0; blk < 16; blk++) {
        WCHAR name[16];
        unsigned n, n2 = 0;
        unsigned char *d;
        wcpy(name, L"p0000.mid");
        name[3] = (WCHAR)(L'0' + blk / 10), name[4] = (WCHAR)(L'0' + blk % 10);
        join(path, out, name);
        d = read_file(path, &n);
        if (!d || !each_sysex(d, n, stock, &n2, &bad)) fail(L"書き出したアップデーターを読み戻せません");
        release(d);
    }
    sha256(stock, SIZE, h);
    if (bad || !hex_eq(h, RESULT_SHA256)) fail(L"書き出したアップデーターを読み戻した結果が合いません");
    if (want_bin) {
        join(path, out, L"R01678145_" PATCH_NAME_LOWER_W L".bin");
        if (!write_file(path, img, SIZE)) fail(L"像を書けません");
    }
    finish(L"成功", 0);
}
