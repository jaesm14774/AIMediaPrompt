# Prompt Craft：讓 prompt 穩定出高品質圖

來源：Antigravity 的 gflow 實戰（LOCK / SET 子句）＋ 第一個實測貼文「手搖杯裡的夜市宇宙」的審核迴圈。

## 結構（固定順序）

1. **主體與世界**：一句話講清楚「是什麼、在哪」，再用具體名詞鋪滿世界（不要形容詞堆疊）。
2. **材質與光**：玻璃、水珠、邊緣光、內發光、色溫。光源要寫「從哪來」。
3. **鏡頭與色調**：鏡頭焦段、景深、後處理風格（例：85mm macro、tilt-shift、teal and amber grading）。
4. **構圖**：比例、主體位置、是否完整入鏡。
5. **LOCK**：用明確數量與禁令鎖死常見失敗。

## 無字笑點（全球受眾，2026-12-10）

- **一格裡同時看得到原因和後果**：正在闖禍的手／爪 + 已經發生的災情 + 受害者的反應。只有「角色站在場景裡」不是笑點。
- **情緒寫進身體**：癱倒、僵住、臉貼地、抱頭、得意挺胸。小表情在手機縮圖上看不到。
- **主角大、配角少、背景乾淨**：背景用單純色調或淺景深；路人、機車、招牌等沒有任務的東西不寫。
- **場景用通用空間**：客廳、廚房、辦公桌、公園，不指定城市與國籍。
- **不靠文字**：不用標語、對話框、字卡；LOCK 寫 no text anywhere。

## 影片動作模板（image-to-video，約 8 秒，影像不靠語言）

起始圖負責「鋪陳」，影片負責「結果」。讀者拿同一張起始圖和這段字就能重現。
- **只寫一個動作和它的後果**：誰動手 → 發生什麼 → 誰有反應。兩件以上模型容易亂掉。
- **開頭和結尾要不一樣**（不做循環）。
- **鏡頭固定**，把動態留給主體。
- **影片模板要有自己的填空**：主體沿用圖片的 `<名稱>`，再加一個影片專屬空格（例如 `<action>`），4 組填不同的動作／結果，讀者才看得到「換這格，影片就換一齣」。填空照樣 ≤ 32 字元（一個短動作）。
- 結尾固定寫進模板本身（程式不會幫你加）：`The characters and scene keep exactly the same look. No speech, no voiceover, no subtitles, no text, no watermark; natural sound effects only.`

## 長度與精確度（概念 1 用 3 版 prompt 學到的教訓）

- **master prompt 控制在 150 英文字以內**。第 3 版約 330 字：讀者不敢複製貼上，而且兩次生成的一致性沒有比短版更好。
- **不要把「200 個小人」「剛好 6 顆」「65%」這類精確數量寫進 prompt**。模型不會數，審核者也不該數；精確數字只會製造被扣分的缺口。用「佔滿」「層層疊疊」「一堆」這類模型能懂的程度詞，加上位置（「從茶面到杯緣」）。
- 能用**移除**解決的問題就移除（無蓋、無吸管），比叫模型「別擋住」更穩。

## 實測得到的規則（每條都來自一次審核退件）

- **量化承諾，否則會被縮水**：寫「complete miniature market」只得到杯身中間一條窄帶；改成「fills at least 60% of the cup's interior height, no empty air space inside」佔比才翻倍。要的是「佔比、數量、位置」，不是「很多」。
- **把會擋主角的配件指定走位**：吸管預設會直穿畫面中央。明確寫「tilted hard to the far right edge, does not cross the central scene」。
- **指定物件的物理連接**：直式招牌若沒寫「hang from small poles」會被畫成貼在杯壁的貼紙。
- **材質要寫具體色層與數量**：「5 to 8 large glossy translucent black pearls with specular highlights」比「tapioca pearls」穩定；也避免平面波點。
- **背景招牌是偽字形的來源**：寫「heavily blurred light panels with no stroke patterns」，並放進 LOCK 的 no readable text。
- 先寫「做什麼」，最後才用 LOCK 寫「不准什麼」；LOCK 放在 prompt 最後。

## 可替換模板（讓讀者收藏後能套用）

寫完 master prompt 後，抽出 2-3 個變數做成模板的 `<空格>`：
`[容器]` 裡有 `[世界]`；例如 手搖杯／夜市、燈泡／森林、玻璃罐／海港。

## i2i 變體

用已核准的圖做 `--ref`，prompt 以「Edit the reference image. Keep exactly the same ... Change only these things: ...」起手，後面接與原 prompt 相同的 LOCK。
