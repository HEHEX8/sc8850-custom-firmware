/* 試験用の層の中身: tools/custom/dist_patcher_win.c (Windows 版の配布の道具) を Mac で動かす。
 * kernel32 / shell32 は POSIX で、winmm の MIDI は CoreMIDI で置き換える (偽の本体 tools/custom/dist_fake_sc8850.swift と試す)。
 * 配る Mac 版のコマンドもこれで作る (2026-10-19 から)。作り方は tools/custom/sc8850_dist.py --mac (試験用は --shim-test)。
 *
 * winmm の受け取りの真似: 足されたバッファーを順に埋め、SysEx が F7 で終わるか満杯になったら dwBytesRecorded を入れて
 * MHDR_DONE を立てる。SysEx でないメッセージは捨てる (CALLBACK_NULL のときの winmm と同じ)。バッファーがなければ捨てる。 */
#include <CoreMIDI/CoreMIDI.h>
#include <dirent.h>
#include <fcntl.h>
#include <fnmatch.h>
#include <mach/mach_time.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "windows.h"
#include "shellapi.h"
#include "mmsystem.h"

void start(void);

/* ---- 文字列: WCHAR (32 ビット) と UTF-8、パスの '\' は '/' ---- */
static void to_utf8(const WCHAR *w, char *out, size_t cap, int path)
{
    size_t n = 0;
    for (; *w && n + 4 < cap; w++) {
        unsigned c = (unsigned)*w;
        if (path && c == '\\') c = '/';
        if (c < 0x80) out[n++] = (char)c;
        else if (c < 0x800) out[n++] = (char)(0xc0 | c >> 6), out[n++] = (char)(0x80 | (c & 0x3f));
        else if (c < 0x10000) out[n++] = (char)(0xe0 | c >> 12), out[n++] = (char)(0x80 | (c >> 6 & 0x3f)), out[n++] = (char)(0x80 | (c & 0x3f));
        else out[n++] = (char)(0xf0 | c >> 18), out[n++] = (char)(0x80 | (c >> 12 & 0x3f)), out[n++] = (char)(0x80 | (c >> 6 & 0x3f)), out[n++] = (char)(0x80 | (c & 0x3f));
    }
    out[n] = 0;
}

static void from_utf8(const char *s, WCHAR *out, size_t cap)
{
    const unsigned char *p = (const unsigned char *)s;
    size_t n = 0;
    while (*p && n + 1 < cap) {
        unsigned c = *p++;
        if (c >= 0xf0) c = (c & 7) << 18 | (p[0] & 0x3fu) << 12 | (p[1] & 0x3fu) << 6 | (p[2] & 0x3fu), p += 3;
        else if (c >= 0xe0) c = (c & 15) << 12 | (p[0] & 0x3fu) << 6 | (p[1] & 0x3fu), p += 2;
        else if (c >= 0xc0) c = (c & 31) << 6 | (p[0] & 0x3fu), p += 1;
        out[n++] = (WCHAR)c;
    }
    out[n] = 0;
}

/* ---- kernel32 ---- */
HANDLE GetProcessHeap(void) { return (HANDLE)1; }
void *HeapAlloc(HANDLE h, DWORD f, size_t n) { (void)h; (void)f; return calloc(1, n ? n : 1); }
BOOL HeapFree(HANDLE h, DWORD f, void *p) { (void)h; (void)f; free(p); return TRUE; }
static HANDLE fd_handle(int fd) { return (HANDLE)(long)(fd + 1); }
static int handle_fd(HANDLE h) { return (int)(long)h - 1; }
HANDLE GetStdHandle(DWORD k) { return fd_handle(k == STD_INPUT_HANDLE ? 0 : 1); }
BOOL GetConsoleMode(HANDLE h, DWORD *m) { (void)h; (void)m; return FALSE; }
BOOL WriteConsoleW(HANDLE h, const WCHAR *s, DWORD n, DWORD *w, void *r) { (void)h; (void)s; (void)n; (void)w; (void)r; return FALSE; }
/* 色: 端末のときだけ。Windows の文字の属性 (前景 = 下位 4 ビット、背景 = 上位 4 ビット、B=1 G=2 R=4 明=8) を ANSI に置き換える。
   7 (元の色) は戻す。環境変数 NO_COLOR があれば色を使わない */
BOOL GetConsoleScreenBufferInfo(HANDLE h, CONSOLE_SCREEN_BUFFER_INFO *ci)
{
    if (!isatty(handle_fd(h)) || getenv("NO_COLOR")) return FALSE;
    ci->wAttributes = 7;
    return TRUE;
}
BOOL SetConsoleTextAttribute(HANDLE h, WORD a)
{
    char b[32];
    unsigned f = a & 15, g = a >> 4 & 15;
    unsigned fa = (f & 1) << 2 | (f & 2) | (f & 4) >> 2, ga = (g & 1) << 2 | (g & 2) | (g & 4) >> 2;
    int n = a == 7 ? snprintf(b, sizeof b, "\x1b[0m")
                   : snprintf(b, sizeof b, "\x1b[0;%u;%um", (f & 8 ? 90 : 30) + fa, g ? (g & 8 ? 100 : 40) + ga : 49);
    return write(handle_fd(h), b, (size_t)n) == n;
}
int WideCharToMultiByte(UINT cp, DWORD f, const WCHAR *w, int n, char *out, int cap, const char *d, BOOL *u)
{
    (void)cp; (void)f; (void)n; (void)d; (void)u;
    to_utf8(w, out, (size_t)cap, 0);
    return (int)strlen(out) + 1;
}
BOOL WriteFile(HANDLE h, const void *d, DWORD n, DWORD *w, void *o)
{
    ssize_t k = write(handle_fd(h), d, n);
    (void)o;
    if (w) *w = k < 0 ? 0 : (DWORD)k;
    return k == (ssize_t)n;
}
BOOL ReadFile(HANDLE h, void *d, DWORD n, DWORD *got, void *o)
{
    size_t t = 0;
    (void)o;
    while (t < n) {
        ssize_t k = read(handle_fd(h), (char *)d + t, n - t);
        if (k <= 0) break;
        t += (size_t)k;
    }
    *got = (DWORD)t;
    return TRUE;
}
BOOL ReadConsoleW(HANDLE h, WCHAR *b, DWORD n, DWORD *got, void *r) { (void)h; (void)b; (void)n; (void)r; *got = 0; return TRUE; }
void ExitProcess(UINT c) { fflush(stdout); exit((int)c); }
HANDLE CreateFileW(const WCHAR *p, DWORD acc, DWORD sh, void *sa, DWORD disp, DWORD fl, HANDLE t)
{
    char path[4096];
    int fd;
    (void)sh; (void)sa; (void)fl; (void)t;
    to_utf8(p, path, sizeof path, 1);
    fd = acc & GENERIC_WRITE ? open(path, O_WRONLY | O_CREAT | (disp == CREATE_ALWAYS ? O_TRUNC : 0), 0644) : open(path, O_RDONLY);
    return fd < 0 ? INVALID_HANDLE_VALUE : fd_handle(fd);
}
DWORD GetFileSize(HANDLE h, DWORD *hi)
{
    struct stat st;
    if (hi) *hi = 0;
    return fstat(handle_fd(h), &st) ? INVALID_FILE_SIZE : (DWORD)st.st_size;
}
BOOL CloseHandle(HANDLE h) { return close(handle_fd(h)) == 0; }
DWORD GetFileAttributesW(const WCHAR *p)
{
    char path[4096];
    struct stat st;
    to_utf8(p, path, sizeof path, 1);
    if (stat(path, &st)) return INVALID_FILE_ATTRIBUTES;
    return S_ISDIR(st.st_mode) ? FILE_ATTRIBUTE_DIRECTORY : FILE_ATTRIBUTE_NORMAL;
}
BOOL CreateDirectoryW(const WCHAR *p, void *sa)
{
    char path[4096];
    (void)sa;
    to_utf8(p, path, sizeof path, 1);
    return mkdir(path, 0755) == 0;
}
static char exe_path[4096];
DWORD GetModuleFileNameW(HANDLE m, WCHAR *out, DWORD cap) { (void)m; from_utf8(exe_path, out, cap); return (DWORD)wcslen(out); }

struct finder { DIR *d; char dir[4096], pat[256]; };
static BOOL find_next(struct finder *f, WIN32_FIND_DATAW *fd)
{
    struct dirent *e;
    while ((e = readdir(f->d))) {
        char full[8192];
        struct stat st;
        if (fnmatch(f->pat, e->d_name, FNM_CASEFOLD)) continue;
        snprintf(full, sizeof full, "%s/%s", f->dir, e->d_name);
        if (stat(full, &st)) continue;
        fd->dwFileAttributes = S_ISDIR(st.st_mode) ? FILE_ATTRIBUTE_DIRECTORY : FILE_ATTRIBUTE_NORMAL;
        fd->nFileSizeLow = (DWORD)st.st_size, fd->nFileSizeHigh = (DWORD)((unsigned long long)st.st_size >> 32);
        from_utf8(e->d_name, fd->cFileName, MAX_PATH);
        return TRUE;
    }
    return FALSE;
}
HANDLE FindFirstFileW(const WCHAR *p, WIN32_FIND_DATAW *fd)
{
    struct finder *f = calloc(1, sizeof *f);
    char *slash;
    to_utf8(p, f->dir, sizeof f->dir, 1);
    slash = strrchr(f->dir, '/');
    if (slash) snprintf(f->pat, sizeof f->pat, "%s", slash + 1), *slash = 0;
    else snprintf(f->pat, sizeof f->pat, "%s", f->dir), strcpy(f->dir, ".");
    if (!(f->d = opendir(f->dir)) || !find_next(f, fd)) {
        if (f->d) closedir(f->d);
        free(f);
        return INVALID_HANDLE_VALUE;
    }
    return f;
}
BOOL FindNextFileW(HANDLE h, WIN32_FIND_DATAW *fd) { return find_next(h, fd); }
BOOL FindClose(HANDLE h) { struct finder *f = h; if (f && h != INVALID_HANDLE_VALUE) closedir(f->d), free(f); return TRUE; }

static WCHAR **wargv;
static int wargc;
static WCHAR cmdline[2] = {0};
WCHAR *GetCommandLineW(void) { return cmdline; }
WCHAR **CommandLineToArgvW(const WCHAR *c, int *n) { (void)c; *n = wargc; return wargv; }
DWORD GetConsoleProcessList(DWORD *l, DWORD n) { (void)l; (void)n; return 2; }   /* 自分の窓ではない: 待たない */
void Sleep(DWORD ms) { usleep(ms * 1000); }

/* ---- winmm: 時計 ---- */
MMRESULT timeBeginPeriod(UINT p) { (void)p; return 0; }
DWORD timeGetTime(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (DWORD)(t.tv_sec * 1000 + t.tv_nsec / 1000000);
}

/* ---- winmm: MIDI (CoreMIDI) ---- */
static MIDIClientRef client;
static void need_client(void) { if (!client) MIDIClientCreate(CFSTR("winshim"), 0, 0, &client); }
static void endpoint_name(MIDIEndpointRef e, WCHAR *out)
{
    CFStringRef s = 0;
    char buf[256] = "?";
    if (!MIDIObjectGetStringProperty(e, kMIDIPropertyDisplayName, &s) && s) CFStringGetCString(s, buf, sizeof buf, kCFStringEncodingUTF8), CFRelease(s);
    from_utf8(buf, out, 32);
}
UINT midiOutGetNumDevs(void) { return (UINT)MIDIGetNumberOfDestinations(); }
UINT midiInGetNumDevs(void) { return (UINT)MIDIGetNumberOfSources(); }
MMRESULT midiOutGetDevCapsW(UINT_PTR i, MIDIOUTCAPSW *c, UINT n)
{
    (void)n;
    if (i >= MIDIGetNumberOfDestinations()) return 2;
    memset(c, 0, sizeof *c);
    endpoint_name(MIDIGetDestination(i), c->szPname);
    return 0;
}
MMRESULT midiInGetDevCapsW(UINT_PTR i, MIDIINCAPSW *c, UINT n)
{
    (void)n;
    if (i >= MIDIGetNumberOfSources()) return 2;
    memset(c, 0, sizeof *c);
    endpoint_name(MIDIGetSource(i), c->szPname);
    return 0;
}

struct out_dev { MIDIPortRef port; MIDIEndpointRef dest; };
MMRESULT midiOutOpen(HMIDIOUT *h, UINT i, DWORD_PTR cb, DWORD_PTR inst, DWORD fl)
{
    struct out_dev *d;
    (void)cb; (void)inst; (void)fl;
    if (i >= MIDIGetNumberOfDestinations()) return 2;
    need_client();
    d = calloc(1, sizeof *d);
    MIDIOutputPortCreate(client, CFSTR("out"), &d->port);
    d->dest = MIDIGetDestination(i);
    *h = d;
    return 0;
}
MMRESULT midiOutPrepareHeader(HMIDIOUT h, MIDIHDR *m, UINT n) { (void)h; (void)n; m->dwFlags |= MHDR_PREPARED; return 0; }
MMRESULT midiOutUnprepareHeader(HMIDIOUT h, MIDIHDR *m, UINT n) { (void)h; (void)n; m->dwFlags &= ~MHDR_PREPARED; return 0; }
MMRESULT midiOutLongMsg(HMIDIOUT h, MIDIHDR *m, UINT n)
{
    struct out_dev *d = h;
    size_t cap = m->dwBufferLength + 64;
    MIDIPacketList *pl = malloc(cap);
    MIDIPacket *p = MIDIPacketListInit(pl);
    (void)n;
    MIDIPacketListAdd(pl, cap, p, 0, m->dwBufferLength, (const Byte *)m->lpData);
    OSStatus st = MIDISend(d->port, d->dest, pl);
    free(pl);
    m->dwFlags |= MHDR_DONE;
    return st ? 2u : 0u;                     /* 送り先が消えたら winmm と同じく誤り */
}
MMRESULT midiOutReset(HMIDIOUT h) { (void)h; return 0; }
MMRESULT midiOutClose(HMIDIOUT h) { struct out_dev *d = h; MIDIPortDispose(d->port); free(d); return 0; }

#define QMAX 256
struct in_dev {
    MIDIPortRef port;
    pthread_mutex_t lock;
    MIDIHDR *q[QMAX];
    unsigned head, tail;          /* 足されたバッファーの列 */
    int in_sysex, started;
};
static void in_byte(struct in_dev *d, unsigned char b)
{
    MIDIHDR *h;
    if (b >= 0xf8) return;
    if (b == 0xf0) d->in_sysex = 1;
    else if (!d->in_sysex) return;
    else if ((b & 0x80) && b != 0xf7) { d->in_sysex = 0; return; }
    if (d->head == d->tail) return;                     /* バッファーがない: 捨てる */
    h = d->q[d->head % QMAX];
    h->lpData[h->dwBytesRecorded++] = (char)b;
    if (b == 0xf7 || h->dwBytesRecorded == h->dwBufferLength) {
        if (b == 0xf7) d->in_sysex = 0;
        h->dwFlags = (h->dwFlags & ~MHDR_INQUEUE) | MHDR_DONE;
        d->head++;
    }
}
static void in_read(const MIDIPacketList *pl, void *ref, void *conn)
{
    struct in_dev *d = ref;
    const MIDIPacket *p = &pl->packet[0];
    UInt32 i;
    (void)conn;
    pthread_mutex_lock(&d->lock);
    for (i = 0; i < pl->numPackets; i++) {
        UInt16 k;
        if (d->started)
            for (k = 0; k < p->length; k++) in_byte(d, p->data[k]);
        p = MIDIPacketNext(p);
    }
    pthread_mutex_unlock(&d->lock);
}
MMRESULT midiInOpen(HMIDIIN *h, UINT i, DWORD_PTR cb, DWORD_PTR inst, DWORD fl)
{
    struct in_dev *d;
    (void)cb; (void)inst; (void)fl;
    if (i >= MIDIGetNumberOfSources()) return 2;
    need_client();
    d = calloc(1, sizeof *d);
    pthread_mutex_init(&d->lock, 0);
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    MIDIInputPortCreate(client, CFSTR("in"), in_read, d, &d->port);
#pragma clang diagnostic pop
    MIDIPortConnectSource(d->port, MIDIGetSource(i), 0);
    *h = d;
    return 0;
}
MMRESULT midiInPrepareHeader(HMIDIIN h, MIDIHDR *m, UINT n) { (void)h; (void)n; m->dwFlags |= MHDR_PREPARED; return 0; }
MMRESULT midiInUnprepareHeader(HMIDIIN h, MIDIHDR *m, UINT n) { (void)h; (void)n; m->dwFlags &= ~MHDR_PREPARED; return 0; }
MMRESULT midiInAddBuffer(HMIDIIN h, MIDIHDR *m, UINT n)
{
    struct in_dev *d = h;
    (void)n;
    pthread_mutex_lock(&d->lock);
    m->dwBytesRecorded = 0;
    m->dwFlags = (m->dwFlags & ~MHDR_DONE) | MHDR_INQUEUE;
    d->q[d->tail++ % QMAX] = m;
    pthread_mutex_unlock(&d->lock);
    return 0;
}
MMRESULT midiInStart(HMIDIIN h) { ((struct in_dev *)h)->started = 1; return 0; }
MMRESULT midiInStop(HMIDIIN h) { ((struct in_dev *)h)->started = 0; return 0; }
MMRESULT midiInReset(HMIDIIN h)
{
    struct in_dev *d = h;
    pthread_mutex_lock(&d->lock);
    while (d->head != d->tail) {
        MIDIHDR *m = d->q[d->head++ % QMAX];
        m->dwFlags = (m->dwFlags & ~MHDR_INQUEUE) | MHDR_DONE;
    }
    pthread_mutex_unlock(&d->lock);
    return 0;
}
MMRESULT midiInClose(HMIDIIN h) { struct in_dev *d = h; MIDIPortDispose(d->port); return 0; }

int main(int argc, char **argv)
{
    int i;
    realpath(argv[0], exe_path);
    wargc = argc;
    wargv = calloc((size_t)argc + 1, sizeof *wargv);
    for (i = 0; i < argc; i++) {
        wargv[i] = calloc(strlen(argv[i]) + 1, sizeof(WCHAR));
        from_utf8(argv[i], wargv[i], strlen(argv[i]) + 1);
    }
    start();
    return 0;
}

/* ---- WinINet: macOS の /usr/bin/curl に取ってこさせ、その出力を読む (純正のアップデーターを取ってくるときだけ使う) ---- */
#include "wininet.h"
static char shim_net;                   /* InternetOpenW の返す印 (中身はない) */

HINTERNET InternetOpenW(const WCHAR *agent, DWORD access, const WCHAR *proxy, const WCHAR *bypass, DWORD flags)
{
    (void)agent, (void)access, (void)proxy, (void)bypass, (void)flags;
    return &shim_net;
}

HINTERNET InternetOpenUrlW(HINTERNET net, const WCHAR *url, const WCHAR *headers, DWORD n, DWORD flags, DWORD_PTR ctx)
{
    char u[1024], cmd[1200];
    const char *q;
    (void)net, (void)headers, (void)n, (void)flags, (void)ctx;
    to_utf8(url, u, sizeof u, 0);
    for (q = u; *q; q++)                /* 決まった URL だけを渡すが、念のためシェルに効く文字を断る */
        if (*q == '\'' || *q == '\\' || *q == '`' || *q == '$') return 0;
    snprintf(cmd, sizeof cmd, "/usr/bin/curl -sfL --max-time 120 -A sc8850-patcher '%s'", u);
    return popen(cmd, "r");
}

BOOL InternetReadFile(HINTERNET h, void *buf, DWORD n, DWORD *got)
{
    *got = (DWORD)fread(buf, 1, n, (FILE *)h);
    return !ferror((FILE *)h);
}

BOOL InternetCloseHandle(HINTERNET h)
{
    if (h && h != &shim_net) pclose((FILE *)h);
    return 1;
}
