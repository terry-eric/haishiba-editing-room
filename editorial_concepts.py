"""English CLIP prompts and Traditional Chinese editorial roles."""

CONCEPTS = {
    '山林': ['a breathtaking wide view of mountains, valleys and distant sky', 'a scenic nature landscape of mountain ridges or forest with a clear view'],
    '海岸': ['a scenic open coast, ocean and cliffs under the sky', 'a beautiful wide shot of a beach, sea or coastal horizon'],
    '水景': ['a scenic river, lake or waterfall in a nature landscape', 'a wide view of a waterfall, flowing water or a reflective mountain lake'],
    '雪景': ['a scenic snow covered landscape, snowy mountains or a snowy forest', 'a wide establishing shot of a beautiful winter landscape covered in snow'],
    '夜色': ['an atmospheric nighttime cityscape with streets and glowing lights', 'a clear view of a city street or a skyline at night with colorful illuminated signs'],
    '街景': ['a visually interesting establishing shot of a city street, architecture or old town', 'an atmospheric travel film shot of a street in a town with distinctive buildings'],
    '地景': ['a wide scenic travel shot showing distinctive architecture, a landmark, bridge or colorful buildings', 'an interesting wide architectural scene in a travel film'],
    '開闊感': ['a wide open landscape with strong depth, wide sky and a distant unobstructed horizon', 'a wide shot with a powerful sense of space, a vast landscape stretching into the distance'],
    '騎行自由': ['point of view moving along an open scenic road on a motorcycle, with the view extending far ahead', 'a rider on a winding mountain road or open coastal road with open sky, a sense of travel and freedom'],
    '旅途展開': ['a view forward through a path, an open road or a train window, a journey unfolding with visible depth', 'a travel point of view across a bridge, through a tunnel entrance or approaching an open landscape'],
    '出發細節': ['a close-up of a hand reaching for a motorcycle key, a throttle, a switch, or a car ignition', 'a close-up of turning on an ignition, grabbing handlebars, getting ready to ride, or putting on a motorcycle helmet', 'a shot of a cockpit with a motorcycle dashboard, a hand and its controls while preparing to set off'],
    '準備上路': ['a motorcyclist standing beside a parked motorcycle or getting on the motorcycle before a ride', 'a motorcycle parked with rider equipment, helmet or luggage ready for departure', 'a person with a suitcase at a train platform, departure hall or boarding an airplane'],
    '路上動作': ['a rider riding through a curve, a moving motorcycle on an urban road, or riding into a tunnel', 'dynamic point of view of a motorcycle riding on a street with traffic and the handlebars visible'],
    '特色細節': ['a well-framed close-up of an interesting object, texture, travel detail, souvenir or local food', 'a detail shot of food, an exhibit, a sign, a machine or a unique object the camera is showing'],
    '人物互動': ['a candid travel video showing people interacting, talking, laughing, or doing something together', 'a close shot of a person making an expressive gesture, reacting, or looking at something'],
    '活動現場': ['people participating in a live sports match, an exhibition, concert or public event', 'a travel film view emphasizing an event, performance, or a crowd in a recognizable location'],
    '遮擋模糊': ['an extremely blurry obstructed video shot, a lens covered by a hand or fabric', 'an accidental shot of the ground, floor, clothing against camera or a covered lens'],
    '無明顯畫面': ['a plain black video frame, a blank screen or a dark indistinguishable frame', 'a meaningless blank video frame with no visible subject'],
    '合成畫面': ['a screen recording, video editing interface, digital title card, subtitles or a still graphic covering the whole video', 'a screenshot of an app interface, game gameplay, or a full screen slide of text'],
    '普通備用': ['an ordinary casual snapshot with no clear point of interest, a generic indoor room or road', 'a generic video frame of an everyday scene'],
}


SCENIC = set(list(CONCEPTS)[:7])


OPEN = set(list(CONCEPTS)[7:10])


SETUP = set(list(CONCEPTS)[10:12])


HUMAN = {'人物互動', '活動現場'}


RIDE = {'騎行自由', '旅途展開', '路上動作'}


BAD = set(list(CONCEPTS)[16:19])


ROLE = {
    '山林': '可作山林或地勢的建立鏡頭，讓觀眾先讀到空間。',
    '海岸': '留作海岸空間或段落喘息，適合讓景別放開。',
    '水景': '可拿來交代水邊環境或放慢節奏。',
    '雪景': '可用於交代場景季節，也適合段落間換氣。',
    '夜色': '可交代夜間環境，也可接在白天段落後變換氣氛。',
    '街景': '適合交代街區環境，接入人物或較近的細節。',
    '地景': '適合交代地點與空間，能接特色特寫或人物。',
    '開闊感': '留給畫面需要舒展的時刻，適合接在較緊的畫面後。',
    '騎行自由': '前方路線與行進視角可承接出發段，帶出往前走的自由感。',
    '旅途展開': '可當引導視線往前的過門，銜接下一段旅程。',
    '出發細節': '手部、車把或設備的畫面可剪作出發前奏；回看確定是否有實際啟動及可用原聲。',
    '準備上路': '可放在行進段之前交代準備或出發情境。',
    '路上動作': '可作行進中的承接鏡頭，按實際動作找銜接剪點。',
    '特色細節': '可作插鏡，在兩個大景或連續行進畫面間切換景別。',
    '人物互動': '可作人物或反應鏡頭；回看時留意前後動作與對話。',
    '活動現場': '可作活動現場的交代鏡頭，回看確認主要動作。',
    '動作起勢候選': '前後樣本變化加大，可回看入點前後，找動勢變強或視角展開的剪點。',
    '備選': '留一處回看片段的時間點；可依上下文、動作或原音再決定用途。',
    '待複看': '抽樣中的清楚畫面證據不足。回看原畫面與原聲再決定去留。',
}
