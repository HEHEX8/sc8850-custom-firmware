#!/usr/bin/env python3
"""配布の道具の C 版 (tools/custom/dist_patcher_win.c) を、1 つの流れ・丁寧な文・色つきの画面に組み直す編集 (一度だけ当てる)。"""
import re
import sys

p = sys.argv[1] if len(sys.argv) > 1 else 'tools/custom/dist_patcher_win.c'
s = open(p).read()


def rep(a, b):
    global s
    assert s.count(a) == 1, (s.count(a), a[:80])
    s = s.replace(a, b)


def cut(a, b, new):
    """a の頭から b の頭の手前までを new に置き換える"""
    global s
    i, j = s.index(a), s.index(b)
    assert i < j
    s = s[:i] + new + s[j:]


# ---- 結果の表示と色の部品 ----
cut('static int own_console;', '/* ---- ファイル ----', r'''static int own_console;           /* ダブルクリック / ドラッグ & ドロップで開いたコンソール: 閉じる前に待つ */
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

''')

# ---- read_line: 入力が尽きたことを残す ----
rep('''    int con = GetConsoleMode(h, &mode);
    for (;;) {''', '''    int con = GetConsoleMode(h, &mode);
    in_eof = 0;
    for (;;) {''')
rep('''            if (!ReadFile(h, &x, 1, &n, 0) || !n) break;''', '''            if (!ReadFile(h, &x, 1, &n, 0) || !n) { if (!k) in_eof = 1; break; }''')
# 波形の吸い出し (32 MiB) を読み戻せるように
rep('if (n == INVALID_FILE_SIZE || n > 16u << 20)', 'if (n == INVALID_FILE_SIZE || n > 64u << 20)')

# ---- 進み具合のバーと時間 ----
cut('static void bar_line(unsigned per)', '/* 純正のアップデーター (2000/11/28) の説明書の対象', r'''#define BAR_W 24u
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

''')

# ---- 吸い出しの進み具合: バイトと推定の残り時間 ----
cut('/* 進み具合: [####------]  41%  14.0 / 34.1 MiB', 'static unsigned unsept(', r'''/* 進み具合: バイトで数え、推定の残り時間を出す。prog_done は済んだ塊の通数、got_count は今の塊で届いた通数 (1 通 256 バイト) */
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

''')

# ---- 吸い出し: ファイルごとに分けて出す。データ ROM が書き換えられていれば知らせる ----
cut('/* 吸い出して書き出す。prog (純正の像', '/* ---- データ ROM の書き換え', r'''static const WCHAR *const ROM_LABELS[3] = {L"CPU の内蔵 ROM", L"データ ROM", L"波形 ROM"};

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

''')

# ---- 書き込みの中の案内 ----
rep('''    say(L"\\r\\n本体の電源を入れ直して Enter");
    {
        WCHAR b[4];
        read_line(b, 4);
    }''', '''    ui_enter(L"本体の画面に「* Update complete! *」が出たら、電源を入れ直してください。立ち上がったら");''')
rep('''    say(L"\\r\\n本体の電源を入れ直して Enter (開発版は自分で起動し直す)");
    {
        WCHAR b[4];
        read_line(b, 4);
    }''', '''    ui_enter(L"本体の画面に「* Update complete! *」が出たら、電源を入れ直してください (開発版は自動で立ち上がります)。立ち上がったら");''')
rep('''    say(L"\\r\\n");
    r = w_stage(old, img, SIZE, 0, &count, &total, PSTAGE_MAX);''', '''    line_end();
    r = w_stage(old, img, SIZE, 0, &count, &total, PSTAGE_MAX);''')
rep('''    prog_done = 0, prog_total = np * 16;                     /* 読む進み具合 (1 ページ 16 通) */''',
    '''    prog_done = 0, prog_total = np * 16, prog_shown = ~0u, prog_t0 = timeGetTime();   /* 違うページを読む進み具合 (1 ページ 16 通) */''')

# ---- 取得: 聞かずに取ってくる ----
rep('''    say(L"純正のアップデーター (SC8850_MIDI.exe) が見つからない。Roland の配布元から取ってくる:\\r\\n  ");
    say(STOCK_URL);
    say(L"\\r\\n取ってくるなら y: ");
    read_line(b, 8);
    if (!((b[0] == L'y' || b[0] == L'Y') && !b[1])) return 0;
''', '''    ui_info(L"純正のアップデーター (SC8850_MIDI.exe) がないので、Roland の配布元から取得します");
    ui_mark(L"    ", C_DIM, STOCK_URL), say(L"\\r\\n");
''')
rep('''    say(L"取ってきた (道具と同じフォルダーの SC8850_MIDI.exe)\\r\\n");''', '''    ui_mark(L"OK  ", C_GREEN, L"取得しました (SC8850_MIDI.exe、"), say_big(n), say(L" バイト)\\r\\n");''')
rep('''    WCHAR b[8], path[1024];
    HINTERNET net, h;''', '''    WCHAR path[1024];
    HINTERNET net, h;''')
rep('/* ---- 純正のアップデーターが見つからないとき: 聞いてから Roland の配布元から取ってくる (同封はしない)',
    '/* ---- 純正のアップデーターが見つからないとき: Roland の配布元から取ってくる (同封はしない)')

# ---- DIN の前の確かめ、像を作る、本体を調べる、1 つの流れ ----
rep('void start(void)\n{', r'''static void get_stock(const WCHAR *dir)            /* 取ってくる。取れなければ終わる */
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
    if (!version_ok(v, b)) {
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
    const WCHAR *q = PATCH_NAME_W + 1;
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
            ui_mark(L"注意 ", C_YELLOW, L"この道具 (" PATCH_NAME_W L") より新しい版が入っています (Build "), say_hex4((unsigned)d.build), say(L")。何もせずに終わります\r\n");
            close_wait();
            ExitProcess(0);
        }
        ui_mark(L"注意 ", C_YELLOW, d.ver == 0x113A ? L"古い汎用版が入っています (Version " : L"開発版が入っています (Version ");
        say_hex4((unsigned)d.ver);
        if (d.build >= 0) say(L" / Build "), say_hex4((unsigned)d.build);
        say(L")\r\n");
        if (!ui_ask(L"USB で " PATCH_NAME_W L" に更新しますか？", 1)) finish(L"中止", 4);
        ui_step(PATCH_NAME_W L" に更新しています (USB)");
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
    join(path, romdir, L"sc8850_boot.bin");
    r = file_is(path, 0x10000, SHA_BOOT);
    join(path, romdir, L"sc8850_wave.bin");
    r = r && file_is(path, 0x2000000, SHA_WAVE);
    join(path, romdir, L"sc8850_data.bin");
    r = r && file_is(path, DSIZE, 0);
    if (r) {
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
{''')

# ---- start: 引数なしは 1 つの流れへ ----
cut('    if (argc <= 1) {                                /* 引数なし (ダブルクリック): 選択肢を出す */',
    '    if (ports) {', '''    color_init();
    if (argc <= 1) wizard(port, erase_wait);        /* 引数なし (ダブルクリック): 本体の状態を見て順に進める */
''')
rep('''        if (!r && no_arg) {                         /* 道具のフォルダーになければ、聞いてから Roland の配布元から取ってくる */
            int f = fetch_stock(in);
            if (f == -1) fail(L"純正のアップデーターを取ってこれない (ネットワーク)");
            if (f == -2) fail(L"取ってきたものが純正のアップデーターと違う (置かない)");
            if (f == 1) r = find_in(in);
        }''', '''        if (!r && no_arg) {                         /* 道具のフォルダーになければ、Roland の配布元から取ってくる */
            get_stock(in);
            r = find_in(in);
        }''')
# 引数つきの DIN の確かめは共通の関数で
cut('''        {                                           /* 本体の今の純正の版を画面で見て打ってもらう。''',
    '''        if (!din_send(img, p, skip_ff, erase_wait))''', '''        din_checks();
''')

# ---- 文を丁寧に ----
for a, b in {
    '入力がない': '入力がありません',
    'この版にはデータ ROM の差分がない': 'この版にはデータ ROM の差分がありません',
    'MIDI の出力ポートがない': 'MIDI の出力ポートがありません',
    '本体が見つからない、またはデータ ROM の書き換えに答えない': '本体が見つからないか、データ ROM の書き換えに答えません',
    '純正のデータ ROM の吸い出しではない、または本体の中身が吸い出しと違う': '純正のデータ ROM の吸い出しではないか、本体の中身が吸い出しと違います',
    '書き換えの途中で止まった': '書き換えの途中で止まりました',
    '本体が見つからない、または ROM の吸い出しに答えない': '本体が見つからないか、ROM の吸い出しに答えません',
    '吸い出しの途中で止まった': '吸い出しの途中で止まりました',
    'フォルダーの中に純正がない': 'フォルダーの中に純正のアップデーターがありません',
    'p0000.mid 〜 p0015.mid がそろっていない': 'p0000.mid 〜 p0015.mid がそろっていません',
    '純正の自己解凍ファイルではない': '純正の自己解凍ファイルではありません',
    '読めない、または壊れている (展開の検査が合わない)': '読めないか、壊れています (展開の検査が合いません)',
    'SMF として壊れている': 'SMF として壊れています',
    '検査和の合わないメッセージがある': '検査和の合わないメッセージがあります',
    '純正のプログラム・アップデーター (2000/11/28 版) ではない': '純正のプログラム・アップデーター (2000/11/28 版) ではありません',
    '差分が壊れている': '差分が壊れています',
    '差分を当てた結果が合わない': '差分を当てた結果が合いません',
    '本体が見つからない、または USB の書き換えに答えない (同じ系統の改造版でない)': '本体が見つからないか、USB の書き換えに答えません (同じ系統の改造版ではありません)',
    '違いが大きすぎて USB で送れない (DIN で書き込む)': '違いが大きすぎて USB では送れません (DIN で書き込んでください)',
    'プログラム ROM を読めない (吸い出しの命令がない版。DIN で書き込む)': '本体のプログラム ROM を読めません (吸い出しの命令がない版です。DIN で書き込んでください)',
    'MIDI の出力ポートが見つからない': 'MIDI の出力ポートが見つかりません',
    'MIDI で送れない': 'MIDI で送れません',
    '出力フォルダーが作れない': '出力フォルダーを作れません',
    '出力フォルダーに書けない': '出力フォルダーに書けません',
    '書き出したアップデーターが読み戻せない': '書き出したアップデーターを読み戻せません',
    '書き出したアップデーターを読み戻した結果が合わない': '書き出したアップデーターを読み戻した結果が合いません',
    '像が書けない': '像を書けません',
}.items():
    s = s.replace(f'L"{a}"', f'L"{b}"')

open(p, 'w').write(s)
left = re.findall(r'(?:fail|not_found)\(L"[^"]*(?:ない|た|る|う)"\)', s)
print('ok', left)
