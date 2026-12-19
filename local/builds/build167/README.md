# Build 0167 — 2026-12-19、実機は 0167

作り方は 0159 と同じ (--build 167)。0166 からの違い (SERV 以外を詰める、開発版だけ):
- メーターの棒の stub を、行ごとに比べずに書く形に (sc8850_playmeter.py の fast)
- 液晶への転送の写しを内蔵 ROM の 16 ロングの写しで (新しい sc8850_lcdfast.py、MODS_NO_LCDFAST=1 で外す)

結果は local/analysis/other_tasks/README.md: エミュの MAIN の時間 デモ −10 %、Bad Apple −13 %。
実機: SERV の 1 巡はほぼ同じ (2 パート 17.2、4 パート 32.1〜32.3 ms)、smoke 正常、和音 32 音 46.5 ms。
