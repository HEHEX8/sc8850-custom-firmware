/* 試験用の層: tools/custom/dist_patcher_win.c を Mac で動かすための Windows API の置き換え (dist_win_shim.c が中身)。
 * 配る exe には使わない。WCHAR は Mac の wchar_t (32 ビット)、パスの '\' は '/' に読み替える。 */
#ifndef DIST_WIN_SHIM_WINDOWS_H
#define DIST_WIN_SHIM_WINDOWS_H
#include <stddef.h>
#include <wchar.h>

typedef wchar_t WCHAR;
typedef unsigned int DWORD, UINT;
typedef unsigned short WORD;
typedef int BOOL;
typedef void *HANDLE;
typedef char *LPSTR;
typedef unsigned long UINT_PTR, DWORD_PTR;

#define TRUE 1
#define FALSE 0
#define INVALID_HANDLE_VALUE ((HANDLE)(long)-1)
#define INVALID_FILE_SIZE 0xffffffffu
#define INVALID_FILE_ATTRIBUTES 0xffffffffu
#define FILE_ATTRIBUTE_DIRECTORY 0x10u
#define FILE_ATTRIBUTE_NORMAL 0x80u
#define GENERIC_READ 0x80000000u
#define GENERIC_WRITE 0x40000000u
#define FILE_SHARE_READ 1u
#define OPEN_EXISTING 3u
#define CREATE_ALWAYS 2u
#define HEAP_ZERO_MEMORY 8u
#define STD_INPUT_HANDLE ((DWORD)-10)
#define STD_OUTPUT_HANDLE ((DWORD)-11)
#define CP_UTF8 65001u
#define MAX_PATH 260

typedef struct {
    DWORD dwFileAttributes;
    DWORD nFileSizeHigh, nFileSizeLow;
    WCHAR cFileName[MAX_PATH];
} WIN32_FIND_DATAW;

HANDLE GetProcessHeap(void);
void *HeapAlloc(HANDLE, DWORD, size_t);
BOOL HeapFree(HANDLE, DWORD, void *);
HANDLE GetStdHandle(DWORD);
BOOL GetConsoleMode(HANDLE, DWORD *);
BOOL WriteConsoleW(HANDLE, const WCHAR *, DWORD, DWORD *, void *);
typedef struct { WORD wAttributes; } CONSOLE_SCREEN_BUFFER_INFO;   /* 層では属性だけ */
BOOL GetConsoleScreenBufferInfo(HANDLE, CONSOLE_SCREEN_BUFFER_INFO *);
BOOL SetConsoleTextAttribute(HANDLE, WORD);
int WideCharToMultiByte(UINT, DWORD, const WCHAR *, int, char *, int, const char *, BOOL *);
BOOL WriteFile(HANDLE, const void *, DWORD, DWORD *, void *);
BOOL ReadFile(HANDLE, void *, DWORD, DWORD *, void *);
BOOL ReadConsoleW(HANDLE, WCHAR *, DWORD, DWORD *, void *);
void ExitProcess(UINT);
HANDLE CreateFileW(const WCHAR *, DWORD, DWORD, void *, DWORD, DWORD, HANDLE);
DWORD GetFileSize(HANDLE, DWORD *);
BOOL CloseHandle(HANDLE);
DWORD GetFileAttributesW(const WCHAR *);
BOOL CreateDirectoryW(const WCHAR *, void *);
DWORD GetModuleFileNameW(HANDLE, WCHAR *, DWORD);
HANDLE FindFirstFileW(const WCHAR *, WIN32_FIND_DATAW *);
BOOL FindNextFileW(HANDLE, WIN32_FIND_DATAW *);
BOOL FindClose(HANDLE);
WCHAR *GetCommandLineW(void);
DWORD GetConsoleProcessList(DWORD *, DWORD);
void Sleep(DWORD);
#endif
