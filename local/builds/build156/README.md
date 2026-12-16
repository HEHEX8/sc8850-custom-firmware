# Build 0156 (= Build 0155 + 不具合 #27 / #43 の修正) — 2026-12-16、エミュで確認、実機へ書き込んで確認

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build156 --build 156 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
データ ROM d0003 と組む。0155 との違いは 318 バイト。ユーザーの依頼 (2026-12-16): 「他のも修正して」(確定した不具合で残っていた #27 / #43)。
修正は tools/custom/sc8850_bugfix4.py (フラッシュ 0x2d4800〜、作業 RAM 0x1007400〜0x1007480。bugfix3 の領域は 0x2d4000〜0x2d4800 に縮めた)。

## 修正
- **#43 XG の Part Mode でドラム・セットアップの編集が消える**: MU1000 (XG の本家) と SD-90 経由で同時に録って振る舞いを決めた
  (local/analysis/bugcheck/b43_mu.py): MU1000 は Part Mode (DRUM / DRUMS1 / DRUMS2) では編集を保ち、キットの PC を送ったとき (同じ PC でも) だけ初期値に戻す。
  8850 は Part Mode の処理の最後 (0x21e82c → 0x209f42 → 0x20652c) でキットの値をセットアップへ写し直していた (0x2066a4 の jsr、resetfast の速い写し)。
  Part Mode から来た間だけ旗を立て (0x21e8fc の呼び先を pmwrap に)、写しの呼び先 (定数 0x206728、resetfast の書き換えを外して cpstub に) で
  セットアップごとに最後に写したキットのデータの番地を控え、旗があってキットが同じなら写さない。キットが違うとき・PC・GS の経路・リセットは純正どおり写す
- **#27 ドラム・セットの選び直しで Assign Mode が決め直される**: User Settings の LOAD・Startup = User・本体のバルク・ダンプの送り返しで、パート 10 の Assign Mode が
  保存した値に戻らなかった。0x209f7a の 0x20652c の呼び出し (定数 0x209fe8) を astub に替え、パートごとに前のキットの番号 (+0x39d) を控え、
  同じキットの選び直しなら Assign Mode の決め直し (0x209f7e〜0x20a012) を飛ばす。キットが変わったとき・そのパートで初めてのとき・リセットの中は純正どおり。
  リセットの中は、GS リセットの本体 0x207f88 (XG On・GM On も通る) の入口を resetin に替え、本体をサブルーチンとして呼ぶ間だけ旗を立てて決める (入口で控えも消す)

## エミュ (local/analysis/calib_tva/work/roms156)
- b43_mu.py emu: Part Mode の 4 通りで A10 / ch2 のスネアが +12 のまま (0155 は DRUM / DRUMS1 / 同じ組の DRUMS2 で初期値に戻った)。キットの PC では 0155 と同じく初期値
- b39b_reset.py: 0155 と同じ (−240 dB)。b43_stale.py (新): DRUMS2 で編集 → XG On (または GS リセット → XG On) → DRUMS2 は 0155 と同じく初期値 (控えは古くならない)。
  リセットなしで DRUMS2 を送り直すと、0156 は編集を保つ (0155 は消えた)
- b27_assign.py (新、RAM の +0x3a1): パート 10 に 2 → 同じセットの PC / Use For Rhythm を同じ 1 で → 2 のまま (0155 は 1)。別のセット・GS リセット・XG On・GM On → 1 (0155 と同じ)。
  ふつうのパートを Rhythm にしたとき (初めて、OFF → ON) は 0155 と同じ 1
- tools/bughunt/sc8850_usersettings_check.py: LOAD / 再起動で戻らないものから ID 214 (Assign Mode) だけが消えた (53 → 52 / 55 → 54、ほかは 0155 と同じ)
- tools/bughunt/sc8850_bulk_check.py --sizes all: 戻らないものから ID 214 だけが消えた (10 → 9 パラメーター)
- tools/hwtest/sc8850_hwtest_drumassign.py (SC8850_DRUM_ASSIGN.mid): 0155 −76.7 / −43.2 / −76.7 dB → 0156 −76.7 / −76.7 / −76.7 dB
- 回帰 (sc8850_build_check.py、基準 0155): XP の書き込み 32380 / 32380 同じ順・同じ値、例外 0。GS の 3 曲と XG の 8 曲と POP64 の帯域差 0.037 dB 以下

## 実機 (2026-12-16、0155 から 318 バイト、17.4 s、256 ページ一致、local/analysis/latency_tuning/hw_verify/flash_156.log)
- b43_mu.py (MU1000 と同時、work/b43_result_b156_hw.txt): Part Mode の 4 通りで 2 打目も 210.9 Hz (編集を保つ、−240 dB)、キットの PC では初期値 (MU1000 と同じ並び)
- SC8850_DRUM_ASSIGN.mid (work/b27_result_b156_hw.txt): −76.1 / −76.1 / −76.1 dB (純正の実機は −76.1 / −43.1 / −76.1)
- RQ1 (sc8850_hwtest_replies.py assign ほか): パート 10 に 2 → PC 0 で 02 のまま (純正 01)。2 → GS リセットで 01、2 → 別のセットの PC で 01 (純正と同じ)。パート 1 の #17 も 02 のまま
