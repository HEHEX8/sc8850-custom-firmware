/* 試験用の層: WinINet の置き換え (dist_win_shim.c が中身、macOS の /usr/bin/curl で取ってくる)。配る exe には使わない */
#ifndef DIST_WIN_SHIM_WININET_H
#define DIST_WIN_SHIM_WININET_H
#include "windows.h"

typedef void *HINTERNET;
#define INTERNET_OPEN_TYPE_PRECONFIG 0u
#define INTERNET_FLAG_RELOAD 0x80000000u
#define INTERNET_FLAG_NO_CACHE_WRITE 0x04000000u

HINTERNET InternetOpenW(const WCHAR *agent, DWORD access, const WCHAR *proxy, const WCHAR *bypass, DWORD flags);
HINTERNET InternetOpenUrlW(HINTERNET net, const WCHAR *url, const WCHAR *headers, DWORD n, DWORD flags, DWORD_PTR ctx);
BOOL InternetReadFile(HINTERNET h, void *buf, DWORD n, DWORD *got);
BOOL InternetCloseHandle(HINTERNET h);
#endif
