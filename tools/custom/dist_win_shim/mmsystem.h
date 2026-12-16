/* 試験用の層 (windows.h を参照): winmm の MIDI と時計。中身は CoreMIDI */
#ifndef DIST_WIN_SHIM_MMSYSTEM_H
#define DIST_WIN_SHIM_MMSYSTEM_H
typedef UINT MMRESULT;
typedef void *HMIDIIN, *HMIDIOUT;
#define MMSYSERR_NOERROR 0u
#define CALLBACK_NULL 0u
#define MHDR_DONE 1u
#define MHDR_PREPARED 2u
#define MHDR_INQUEUE 4u

typedef struct midihdr_tag {
    LPSTR lpData;
    DWORD dwBufferLength, dwBytesRecorded;
    DWORD_PTR dwUser;
    DWORD dwFlags;
    struct midihdr_tag *lpNext;
    DWORD_PTR reserved;
    DWORD dwOffset;
    DWORD_PTR dwReserved[8];
} MIDIHDR;

typedef struct { WORD wMid, wPid; UINT vDriverVersion; WCHAR szPname[32]; WORD wTechnology, wVoices, wNotes, wChannelMask; DWORD dwSupport; } MIDIOUTCAPSW;
typedef struct { WORD wMid, wPid; UINT vDriverVersion; WCHAR szPname[32]; DWORD dwSupport; } MIDIINCAPSW;

UINT midiOutGetNumDevs(void);
UINT midiInGetNumDevs(void);
MMRESULT midiOutGetDevCapsW(UINT_PTR, MIDIOUTCAPSW *, UINT);
MMRESULT midiInGetDevCapsW(UINT_PTR, MIDIINCAPSW *, UINT);
MMRESULT midiOutOpen(HMIDIOUT *, UINT, DWORD_PTR, DWORD_PTR, DWORD);
MMRESULT midiOutPrepareHeader(HMIDIOUT, MIDIHDR *, UINT);
MMRESULT midiOutUnprepareHeader(HMIDIOUT, MIDIHDR *, UINT);
MMRESULT midiOutLongMsg(HMIDIOUT, MIDIHDR *, UINT);
MMRESULT midiOutReset(HMIDIOUT);
MMRESULT midiOutClose(HMIDIOUT);
MMRESULT midiInOpen(HMIDIIN *, UINT, DWORD_PTR, DWORD_PTR, DWORD);
MMRESULT midiInPrepareHeader(HMIDIIN, MIDIHDR *, UINT);
MMRESULT midiInUnprepareHeader(HMIDIIN, MIDIHDR *, UINT);
MMRESULT midiInAddBuffer(HMIDIIN, MIDIHDR *, UINT);
MMRESULT midiInStart(HMIDIIN);
MMRESULT midiInStop(HMIDIIN);
MMRESULT midiInReset(HMIDIIN);
MMRESULT midiInClose(HMIDIIN);
MMRESULT timeBeginPeriod(UINT);
DWORD timeGetTime(void);
#endif
