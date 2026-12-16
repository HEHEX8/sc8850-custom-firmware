# SC-8850 カスタム・ファームウェア Build 0076 (Build 0069 + USB の書き換えの後は電源の入れ直し)

2026-10-18 作成、同日 USB で書き込み、**実機で確認**。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build76 --build 76 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (tools/custom/sc8850_usbflash.py)
- **USB の書き換え (COMMIT) の最後にウォッチドッグで再起動しない**。内蔵 ROM の書き換えモードと同じ関数 (0x24c4 画面の初期化 → 0x382e 文字の画面 → 0x2470 表示) で
  `USB Update` / `* Update complete! *` (内蔵 ROM の 0x17ec) / `Turn the power off` / `and on again.` を出して止まる。
  理由: ウォッチドッグの再起動ではサブ MCU (M37640) は本当にはリセットされず (RESET はリセット IC の XRST だけ、ゲート・アレイの GP0 → INT0 でローダーへ跳ぶだけ)、
  3〜4 割で USB が戻らない (local/builds/build75/README.md)。電源投入なら毎回戻る。ハードの改造は要らない
- 診断のリセット 30 07 に任意の引数 n (サブ MCU の INT0 の線を n x 100 ms 下げてから再起動、調べる用)。引数なしは今までどおり
- 送る道具 tools/firmware/sc8850_usbflash_send.py: COMMIT の後「画面に Update complete! が出たら電源を入れ直してください」と出し、本体が答えるまで (最長約 9 分) 待って照合する。
  古い書き込み部 (自分で再起動する) からの書き換えも同じ待ち方で照合できる
- 新しい書き込み部が効くのは、これが入った本体からの書き換え (0076 → 次) から。0069 → 0076 は古い書き込み部で再起動した

## 確認
- エミュ: 書き換えでフラッシュが新しい像と一致、画面に 4 行が出て止まる
- 実機 (2026-10-18): 0069 → 0076 (古い書き込み部の再起動で USB が戻らず、電源の入れ直しで全ページ一致)。
  0076 → 試しの像 (2 バイト違い) → 0076: どちらも画面に表示が出て止まり、電源の入れ直しで全ページ一致
