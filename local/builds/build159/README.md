# Build 0159 (= Build 0158 + SERV の 1 巡の決まって払う分を詰める) — 2026-12-18、エミュと実機で確認、実機は 0159

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build159 --build 159 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
データ ROM d0003 と組む。開発版だけ (汎用版への反映は後で決める)。

## 変更 (tools/custom/sc8850_servtight.py、フラッシュ 0x2d1400-0x2d1568)
1. ボイスのループ (0x21f68e → 0x2d1400): 状態 +0x148 と旗 +2 がどちらも 0 のボイスは、割り込みを止めずに次へ
2. 枠のループの「次へ」(0x21f62a → 0x2d14bc、入口 0x21f5a0 の bra): 空の枠を 6 命令のループで
3. パートの見回り (canary の stub の定数 0x2b772c → 0x2d14ea): +0x39a が 0 のパートはタスクの切り替えを止め・許ししない
入れないとき: MODS_NO_SERVTIGHT=1 (全部)、SERVTIGHT_NO_SLOT=1 (2 だけ外す)

## 確かめたこと (詳しくは local/analysis/serv_room/README.md)
- エミュ: 同じ状態から割り込みを止めて 1 回呼び、DRAM に残る値が元と一致 (省いた「0 の上に 0」の書き込みを除く)。1 巡 −4.5〜−7.3 %。曲全体で CPU 例外 0、F1 + F4 も同じ
- 実機: 中くらいの負荷 (約 32 ボイス) で SERV の 1 巡 10.8 → 10.5 ms (−3 %)。満杯 (125 ボイス) では変わらない。発音の遅れは同じ
