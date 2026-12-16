# 未検証の不具合候補を実機で確かめる (2026-12-16、実機は Build 0153 → 修正の確かめは Build 0154)

docs/不具合候補.md で実機の確かめが残っていた #5 / #21 / #39 / #42 を、エミュで見込みを立ててから実機で確かめた。
どの台本も `local/venv/bin/python local/analysis/bugcheck/<台本> [emu|hw|both]`。エミュは local/analysis/calib_tva/work/roms153 (Build 0153 の像)、
実機は tools/hwtest/sc8850_hwrec.py (デジタル出力を録る)。録音と SMF は work/ (git に入れない)。

- common.py: SMF の組み立て (トラックごとのポート)、エミュ・実機での録音、無音での区切り、音の高さ、帯域の音量
- b05_mtune.py (#5): 0C 10 00 (パネルの M.Tune) と GS リセット。→ 仕様 (GS リセットは 0C 10 00 を 40 00 00 に書き戻す)
- b21_efxsw.py (#21): Overdrive の Amp Sw に 64。→ Off からなら Off のまま、On からなら On のまま、本体には 64 が入る
- b39_partmode.py (#39): XG の Part Mode のドラム・セットアップがポートを見ない。→ 実機で確定
- b39b_reset.py (#43、新): Part Mode を DRUM / DRUMS1 / DRUMS2 にすると、そのセットアップの編集が初期値に戻る
- b42_steal.py (#42): 128 ボイスを超える塊で、割り当て済みでまだ鳴っていない音が奪われる。高い音を鳴らすパートを変えて、聞こえるかを見る。
  最後の対照「A01 が塊の最後に届く」は、優先度の低いパートの待ちの音を奪って鳴る
- b40_kick.py (#40、2026-12-16 に修正の確かめで追加): GS リセットの 20 ms 後 (B40_DELAYS で変えられる) の TR-909 のキック (PC 30) の長さと 30〜55 ms の音量
- b42_state.py (#42 の修正の安全の確かめ): 曲を流した後の空きボイス・64 パートの音の列・今の音、RQ1 の返事、例外。最長秒で曲を切れる (Bad Apple の頭など)

**Build 0154 で修正** (2026-12-16、tools/custom/sc8850_bugfix3.py、local/builds/build154/README.md): #21 / #39 / #40 / #42。BUGCHECK_ROMS で像を替えて
修正前 (roms153) と後 (roms154) を比べられる。b21 の見込みは修正後 (Off から 64 → On)、修正前を確かめるときは B21_STOCK=1

注意:
- 音の頭は「−70 dBFS を超える最初の塊」(first_onset)。XG On やスイッチの切り替えで小さな雑音が出るので、最初の 0 でない標本ではずれる
- tools/firmware/sc8850_lostnotes.py は 0153 の像では PRON の印の PC を取り違え、全部を「鳴らず」と数える (使わない)

**Build 0155 で修正** (2026-12-16、local/builds/build155/README.md): #44 / #45。
- b44_ram.py (#44): XG のドラムの拡張表と文字表示・NRPN の作業 RAM の重なりを RAM で (引数 lcd で液晶、sound でポート C の Drum2 の音)
- b45_setup.py (#45): 3n rr 01 がどのセットアップのパートに効くか (エミュ)
- b4445_hw.py: #44 / #45 を 1 本の曲で (emu|hw)。打点は時刻表から −50 dBFS を超える頭を探して合わせる

**Build 0156 で修正** (2026-12-16、local/builds/build156/README.md): #27 / #43。
- b43_mu.py (#43): Part Mode とキットの PC でドラム・セットアップの編集が残るかを、MU1000 (SD-90 経由) と 8850 で同時に録る。emu でエミュだけ、again で録り直さずに測り直す
- b43_ram.py: bugfix4 の作業 RAM (0x1007400〜) をエミュで見る
- b43_stale.py: リセットのあとに #43 の控えが古くならないか (エミュ、0155 と同じ音なら良い)
- b27_assign.py (#27): Assign Mode (パートの +0x3a1) がドラム・セットの選び直し・リセットでどう変わるか (エミュの RAM)
