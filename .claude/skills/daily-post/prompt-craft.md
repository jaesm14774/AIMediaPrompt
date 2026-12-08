# Prompt Craft：讓 prompt 穩定出高品質圖

來源：Antigravity 的 gflow 實戰（LOCK / SET 子句）＋ 第一個實測貼文「手搖杯裡的夜市宇宙」的審核迴圈。

## 結構（固定順序）

1. **主體與世界**：一句話講清楚「是什麼、在哪」，再用具體名詞鋪滿世界（不要形容詞堆疊）。
2. **材質與光**：玻璃、水珠、邊緣光、內發光、色溫。光源要寫「從哪來」。
3. **鏡頭與色調**：鏡頭焦段、景深、後處理風格（例：85mm macro、tilt-shift、teal and amber grading）。
4. **構圖**：比例、主體位置、是否完整入鏡。
5. **LOCK**：用明確數量與禁令鎖死常見失敗。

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

寫完 master prompt 後，抽出 2-3 個變數，放在貼文的「變化玩法」：
`[容器]` 裡有 `[世界]`；例如 手搖杯／夜市、燈泡／森林、玻璃罐／海港。

## i2i 變體

用已核准的圖做 `--ref`，prompt 以「Edit the reference image. Keep exactly the same ... Change only these things: ...」起手，後面接與原 prompt 相同的 LOCK。
