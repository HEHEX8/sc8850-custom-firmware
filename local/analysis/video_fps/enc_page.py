# 符号の案 page: 純正の生のページ (20 0n 00、108 B = 4 行) で、変わったページだけ送り、最後を 20 1n 00 (すぐ出す) にする
def frame_messages(prev, new, device=0x10, maxdata=None, refresh=()):
    pages = [n for n in range(16) if prev is None or prev[n * 108:(n + 1) * 108] != new[n * 108:(n + 1) * 108]] or [15]
    out = []
    for i, n in enumerate(pages):
        body = [0x20, (0x10 if i == len(pages) - 1 else 0) | n, 0] + list(new[n * 108:(n + 1) * 108])
        out.append(bytes([0xF0, 0x41, device, 0x45, 0x12] + body + [(128 - sum(body)) & 0x7f, 0xF7]))
    return out
