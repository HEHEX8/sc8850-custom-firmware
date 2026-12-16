#!/usr/bin/env python3
"""Extracts the XG (model 4C) and MU native (model 49) parameter change
tables from the text of the MU1000/MU2000 owner's manual, volume 2
("MIDI データフォーマット", 付表 1-2 .. 1-11, 2-2, 2-3).

Text: PDFKit's page strings (spaces inside names are lost, e.g.
"LOWPASSFILTERCUTOFF FREQUENCY"). Output rows for make_sysex.py (facts only: the manual's descriptions are
used to pick a display format and are not copied):
  MODEL|ADDRESS|SIZE|RANGE|NAME|FORMAT (JSON)
Address letters: q = part (nn), s = drum setup (n of 3n), r = note (rr), j = A/D part.

Usage: extract_mu2000_map.py MU2000J2.txt local/definitions/xg_address_map.txt
"""
import json, re, sys

HEX = r"[0-9A-F]{2}"
ROW = re.compile(
    r"(?:(?P<h>" + HEX + r"|3n) (?P<m>" + HEX + r"|nn|rr|0n) )?"
    r"(?:(?P<nn>nn|pp) )?"
    r"(?P<l>" + HEX + r") (?P<size>[0-9A-F１-９]{1,2}) "
    r"(?P<range>" + HEX + r"(?:-" + HEX + r")?(?:," + HEX + r"(?:-" + HEX + r")?)?|N(?= )|NOTUSED)")
TABLE = re.compile(r"付表 (\d)-(\d+) ＞")

def fw(s):  # full-width digits -> ascii
    return s.translate(str.maketrans("１２３４５６７８９０", "1234567890"))

def name_split(rest):
    toks = rest.split()
    name = []
    for t in toks:
        if "..." in t or "," in t or re.fullmatch(r"[-+]?\d.*", t) or t in ("〃", "--"):
            break
        if not (re.fullmatch(r"[A-Z0-9/&()#+\-.※]+", t) or t.startswith("Rcv")):
            break
        name.append(t)
    desc = toks[len(name):]
    if desc and re.fullmatch(r"[0-9A-F]{2,4}", desc[-1]):
        desc = desc[:-1]
    return " ".join(name).replace("※", ""), " ".join(desc)

def xg_format(size, rng, desc):
    words = desc.split(" ")[0]
    lo_hi = rng.split(",")[0].split("-")
    lo = int(lo_hi[0], 16) if re.fullmatch(r"[0-9A-F]{2}", lo_hi[0]) else 0
    hi = int(lo_hi[1], 16) if len(lo_hi) > 1 else lo
    if size == 2:
        return {"type": "hex"}
    if words == "OFF,ON":
        return {"type": "bool"}
    if words == "ON,OFF":
        return {"type": "enum", "values": ["ON", "OFF"]}
    if "," in words and "..." not in words:
        vals = words.split(",")
        if len(vals) == hi - lo + 1 and lo == 0:
            return {"type": "enum", "values": vals}
    if "[semitones]" in desc or "[semitone]" in desc:
        return {"type": "offset", "center": 0x40, "unit": "半音"}
    if re.match(r"-64\.\.\.0\.\.\.\+?63", desc) or desc.startswith("-12...0...+12") or desc.startswith("-12-+12"):
        return {"type": "offset", "center": 0x40, "unit": "dB" if "dB" in desc.split(" ")[0] else ""}
    if desc.startswith("L63...C...R63") or desc.startswith("RND,L63"):
        return {"type": "offset", "center": 0x40, "unit": ""}
    if desc.startswith("1...128"):
        return {"type": "program"}
    return {"type": "number"}

def main():
    text = open(sys.argv[1], encoding="utf-8").read()
    rows, table, model = [], None, None
    h = m = None
    wanted = {("1", str(i)) for i in range(2, 12)} | {("2", "2"), ("2", "3")}
    for line in text.split("\n"):
        t = TABLE.search(line)
        if t:
            table = (t.group(1), t.group(2))
            model = "4C" if table[0] == "1" else "49"
            h = m = None
            continue
        if table not in wanted or "TOTALSIZE" in line and not ROW.search(line):
            continue
        for r in ROW.finditer(line):
            if r.group("h"):
                h, m = r.group("h"), r.group("m")
            elif r.group("nn") and h:
                pass
            if h is None:
                continue
            if r.group("range") == "NOTUSED":
                continue
            # rest of the text up to the next row
            end = line.find(" ", r.end())
            nxt = ROW.search(line, r.end())
            rest = line[r.end():nxt.start() if nxt else len(line)]
            name, desc = name_split(rest)
            if not name or name.startswith("TOTALSIZE"):
                continue
            hh = {"3n": "3s"}.get(h, h)
            mm = {"nn": "qq", "rr": "rr", "0n": "0j"}.get(m, m)
            size = fw(r.group("size"))
            fmt = json.dumps(xg_format(int(size, 16), r.group("range"), desc), ensure_ascii=False, separators=(",", ":"))
            rows.append(f"{model}|{hh}{mm}{r.group('l')}|{size}|{r.group('range')}|{name}|{fmt}")
    seen, out = set(), []
    for r in rows:
        k = r.split("|")[1] + r.split("|")[0]
        if k not in seen:
            seen.add(k); out.append(r)
    open(sys.argv[2], "w", encoding="utf-8").write("\n".join(out) + "\n")
    print(len(out), "rows")

main()
