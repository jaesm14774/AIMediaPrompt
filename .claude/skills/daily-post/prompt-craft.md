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
- **影片模板要有自己的填空**：主體沿用圖片的 `<名稱>`，再加一個影片專屬空格（例如 `<action>`），2 組填不同的動作／結果，讀者才看得到「換這格，影片就換一齣」。填空照樣 ≤ 32 字元（一個短動作）。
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

## 2026-12-20～26 退件與重抽學到的

講的是做法；例子只是出處，不要拿來當題材。

- **常識要對**：動作從正確的部位發出、道具在做動作的那隻手上。噴嚏是從鼻子出來的，寫成從嘴噴出被退回。泡沫在牙刷上、伸出來抹人的卻是另一隻空手，這種首幀進影片容易出錯（那支多長出一支牙刷）。
- **惡作劇類：當事人不能看得到搗蛋的人**。當事人面向前方盯著別處，搗蛋鬼整個在背後，觀眾看得到、當事人看不到。影片模板也要寫死「搗蛋鬼的腳從頭到尾留在當事人背後，只把重心壓上去」；只寫「另一隻腳也踩上來」，模型會讓牠跨到前面並穿模。
- **會動的零件要寫明活動範圍**：只寫「紅色指針狂轉」，模型在腳邊多畫一根；寫明指針只在錶盤裡轉。
- **情緒寫成連續的可見動作**：皺眉齜牙 → 張嘴大吼 → 舉手抓包 → 瞪著對方 → 氣呼呼走掉，比只寫 angry 明顯很多。
- **填空別用真實動物名稱當人造物**：`snow owl` 會生成活的雪鴞，要寫 `owl-shaped snowman`。
- **黏土／公仔類動物要寫毛色或花紋**：只寫 `rabbit`、`kitten` 會像裸膚的嬰兒；寫 `fluffy white bunny`、`fluffy grey tabby kitten`。
- **墨畫筆觸會把長物件染黑，只寫「仍是藍色」擋不住**：圍巾包的最終模板寫了 `still blue and still knitted all the way`，四張發出去的圖中段仍全黑。要保住顏色的物件別交給墨筆去畫，或先生 1 張確認；圖和公開模板說的不一樣就不要送。
- **模型畫不出的物理現象不要硬做**：靜電把毛吸向氣球，用完 3 版模板仍畫反。先用最容易的填空生 1 張確認畫得出來。
- **氣流寫成寬而扁的幾道或細碎水珠**，細白捲條會像觸手或麵條（審核者建議的改法，還沒實測）。
- **模板愈短愈好**：太長社團圖解卡放不下（`pack-init` 會直接擋）。

## 模板特色卡（2026-12-13，使用者：模板可以套，但每個模板要有自己的特色）

> 使用者原話大意：套模板不是問題，問題是模板太空泛。「產生一個某某場景」很無聊；好模板要想過構圖、角色和畫風的搭配、光影，別人照同一個模板換題材，生出來的東西仍帶著那個模板的特色。不是什麼都要考慮，但屬於那個模板的東西要鎖住。

他按讚的作品，換了題材仍一眼認得出是同一系列，靠的是下面六項同時鎖住。`pack-init` 必須附 `--signature-file`（JSON），六項缺一不可；除 `series` 外，其餘五項要**逐字**寫進模板，讀者照抄才會得到同樣的畫面。

| 鍵 | 要決定什麼 | 他按讚的例子 |
|---|---|---|
| `series` | 系列名或編號，讓人記得、想收下一集 | 「夢幻貓咪 17」、「金花銀葉 Vol.2」、「極簡紙境系列」 |
| `medium` | 具體畫材＋1–2 個看得見的表面特徵（不是 photo / illustration；只寫「3D animated comedy movie still」「flash snapshot」這類風格標籤會被 `pack-init` 擋下，要加筆觸、紙紋、顆粒、材質或線條，例如 3D animated movie still with soft subsurface clay-like skin and plush fur） | glazed cobalt porcelain with hairline cracks；layered torn cream paper with soft shadows；vintage storybook watercolor with colored-pencil edges |
| `palette` | 主色（2–3 個）＋**一個**強調色 | 鈷藍白＋金；奶油色單色世界、只有角色是彩色；青／紅／黑＋金 |
| `light` | 光的方向、軟硬、色溫 | soft white studio light from above；warm window light from the left |
| `framing` | 固定的鏡頭、裁切或容器 | 每個角色都裝在打開的牛皮紙禮物盒裡（吉卜力小確幸）；centered three-quarter view, waist-up |
| `anchor` | 每張都會出現、讓系列成立的固定元素 | 同一組角色（Arienne 冬日小隊：綠毛衣熊、橘狐、灰帽小狗、紅圍巾小貓）；金繕裂紋；麻繩與標籤 |

寫法：
- **特色句放在「材質與光」「鏡頭與色調」兩段**，主體與笑點仍放最前面。特色句算進長度，整個模板 ≤ 200 字。
- **填空只換題材，不換畫風**：空格裡不可以出現畫材、配色或光線；換填後若有一張看起來像別的系列，是模板沒鎖好，不是填空的問題。
- **四張是一組，不是四張單圖**：同一套畫風，但鏡頭距離或動作要有變化（例如遠景、半身、特寫、收尾），在動態牆上看起來像一個系列而不是同一張圖換臉。
- **不要寫「funny bright photo」**：這會讓模型用素材網站的預設光線和構圖，正是 12/10 銅像那篇看起來普通的原因。

範例（改寫 12/12 證物記者會）：
- 改寫前：`Funny bright photo of a home-made police evidence press conference in a sunny living room … cheerful colours, no text.`（沒有畫材、沒有配色規則、光線交給模型）
- 改寫後特色卡：`{"series": "客廳刑事組", "medium": "1990s flash-lit 35mm snapshot with soft grain", "palette": "beige carpet, wood paneling and one police-blue accent", "light": "harsh on-camera flash with hard shadows on the wall", "framing": "straight-on wide shot at table height, evidence table across the lower third", "anchor": "a folding table with evidence tags and a tiny microphone stand"}`

## 風格配方 → 模板（2026-12-18）

每天的風格與版型從 `data/inspiration/styles.json` 挑（簡報 3b、3c），完整做法見 `style-bible.md`。寫進模板時：

- **`medium`／`palette`／`light` 逐字用配方的句子**（放在「材質與光」「鏡頭與色調」兩段），簡報靠 `medium` 認出你用了哪個風格；`framing`：構圖可換的配方用 3c 版型的 `framing` 取代（版型是範本，可微調或自創；鎖定構圖的配方照配方的）；`anchor` 依概念微調，仍要逐字寫進模板。
- **字數預算（英文字數）**：配方五項合計約 57–79 個英文字（平均 69），模板上限約 200 字、目標 150 字內（這是寫作準則，程式不檢查），所以主體、笑點、動作與 LOCK 只剩約 80–130 字。版型的 `framing` 是取代配方的 `framing`（字數相近，不是另外加）；要縮就縮 `anchor`，不要縮 `medium`（那是風格的本體）。
- **重點色 = 笑點**：配方 `palette` 的那一個重點色，指給「原因物」或主角，不要落在背景。（已發布的紅傘、黃色派對帽、霓虹綠光帶、朱紅火焰都是這樣。）
- **收尾裝置寫成具體的非文字物件**（紙邊、柔邊暈開、細金邊框、套印記號）。LOCK 一律寫 no text anywhere，並避開配方 `avoid` 點名的位置（招牌、包裝、標籤）。
- **避免沒有設計的置中大頭照**：挑一個 3c 版型的 `framing`（範本，可微調或自創；鎖定構圖的配方用自己的）。四張共用同一個 `framing`，相機位置相同本來就是公式；要有變化放在空格（主體、動作），不靠換構圖。
- **加強構圖用攝影語彙或明寫比例，不要只加形容詞**（版型試做，2026-12-19）：`huge` 只被畫成主角的 1.3 倍、`tilted horizon` 被畫成水平；改用 `bigger than its body`、`Dutch angle` 這類具體說法較可能有效（這兩個改寫尚未驗證，見版型的 `framing_alt`）。配方裡的具體光源（例如左邊窗光）會被畫成亮窗搶焦點，小事要讓主角比它亮；主角很小的版型，紅色物件要夠大或帶光暈，縮圖上的小紅點會消失（見 `style-bible.md` 第五節）。
- **完成度句（選用、未驗證）**：`one named key light with soft atmosphere, fine detail only around the subject and calm simplified shapes elsewhere`（約 19 個英文字，放在 LOCK 前）。先生 1 張，比較加與不加；字數緊就不加，不要為了它砍 `medium`。
- **進階表面與光影技巧（2026-12-20，待實測）**：寫主體與場景細節時可視風格選用一種，不疊加衝突媒材：
  - **無描邊塊面＋斑駁樹影**：不用黑線，以多角形平筆水粉色塊建構環境，再用銳利葉影（crisp dappled leaf shadows）切出午後日光層次。
  - **暖頂光 × 冷水反光**：水邊或亮面場景讓主體頂部受暖陽光、下緣明顯反射青藍水面光，再點少量星芒高光（star-shaped specular glints）在飛濺水珠上。
  - **網點顆粒高光**：低飽和粉彩平塗在受光弧面加細碎帆布／海綿網點（chalky stippled canvas-weave highlights），做出甜點糖霜觸感。
  - **平行斜線鋼筆排線**：不用軟漸層，改在岩石、褶皺與暗部加平行斜向細墨線（dense parallel cross-hatching），保留清晰手繪感。
  - **俐落黑線角色 × 粗蠟筆背景**：想同時保住角色表情清晰與手作繪本味時，主角維持乾淨封閉輪廓線，地形與雲朵改用粗放蠟筆／粉彩掃塗。
  - **霧面玻璃雙層景深**：前景暖光水氣裡放主角，背景霧面玻璃後露出一個淡化張望剪影，一秒做出三層景深與趣味故事線。
  - **金線剪影雙重曝光進階**：搭配 `silhouette-window` 版型時，可在大剪影外圍加極細金線描邊，讓底部小角色沿一條發光流體弧線展開動作或成長階段（仍維持無字）。
- **影片的跨媒材公式**（未驗證，見 `style-bible.md` 十二）：起始圖就是「畫」，影片只寫一個動作與它的後果，頭尾不同、鏡頭固定。

## 可替換模板（讓讀者收藏後能套用）

寫完 master prompt 後，抽出 2-3 個變數做成模板的 `<空格>`：
`[容器]` 裡有 `[世界]`；例如 手搖杯／夜市、燈泡／森林、玻璃罐／海港。

## i2i 變體

用已核准的圖做 `--ref`，prompt 以「Edit the reference image. Keep exactly the same ... Change only these things: ...」起手，後面接與原 prompt 相同的 LOCK。
