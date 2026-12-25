"""Interface text in English, Urdu and Sindhi.

Public pages and screening results are translated. Staff pages are English only.
The Urdu and Sindhi text was drafted for the prototype and MUST be reviewed by
native speakers before real use. Missing keys fall back to English.

Rule: no string here may call a water source "safe" (or محفوظ). Tests check this.
"""

LANGS = {
    "en": {"name": "English", "dir": "ltr"},
    "ur": {"name": "اردو", "dir": "rtl"},
    "sd": {"name": "سنڌي", "dir": "rtl"},
}
DEFAULT = "en"


def _(en, ur=None, sd=None):
    return {"en": en, "ur": ur, "sd": sd}


T = {
    # ------------------------------------------------------------ layout
    "app.name": _("AquaGuard Pakistan", "ایکوا گارڈ پاکستان", "ايڪوا گارڊ پاڪستان"),
    "app.tagline": _("Water problems recorded, prioritised, fixed and checked.",
                     "پانی کے مسائل: درج، ترجیح، مرمت اور جانچ۔",
                     "پاڻيءَ جا مسئلا: درج، ترجيح، مرمت ۽ جانچ."),
    "nav.map": _("Map", "نقشہ", "نقشو"),
    "nav.report": _("Report a problem", "مسئلہ رپورٹ کریں", "مسئلو رپورٽ ڪريو"),
    "nav.track": _("Track a report", "رپورٹ دیکھیں", "رپورٽ ڏسو"),
    "nav.signin": _("Staff sign in", "عملے کا لاگ اِن", "عملي جو لاگ اِن"),
    "nav.work": _("My work", "میرا کام", "منهنجو ڪم"),
    "nav.admin": _("Admin", "ایڈمن", "ايڊمن"),
    "nav.signout": _("Sign out", "لاگ آؤٹ", "لاگ آئوٽ"),
    "nav.language": _("Language", "زبان", "ٻولي"),
    "footer.demo": _("Sample reports on this map are made up for the demo.",
                     "اس نقشے پر نمونے کی رپورٹیں فرضی ہیں۔",
                     "هن نقشي تي نمونن واريون رپورٽون فرضي آهن."),
    "footer.review": _("Urdu and Sindhi text is a draft awaiting native-speaker review.",
                       "اردو اور سندھی متن ابتدائی مسودہ ہے، اہلِ زبان کا جائزہ باقی ہے۔",
                       "اردو ۽ سنڌي متن شروعاتي مسودو آهي، ٻوليءَ جي ماهرن جو جائزو باقي آهي."),

    # ------------------------------------------------------------- home
    "home.lead": _("Report a leak or a water source. A reviewer checks every report, an NGO or local office fixes it, and the community confirms the fix still works.",
                   "لیکیج یا پانی کے ذریعے کی رپورٹ کریں۔ ہر رپورٹ کا جائزہ لیا جاتا ہے، این جی او یا مقامی دفتر مرمت کرتا ہے، اور کمیونٹی تصدیق کرتی ہے کہ مرمت قائم ہے۔",
                   "ليڪيج يا پاڻيءَ جي ذريعي جي رپورٽ ڪريو. هر رپورٽ جو جائزو ورتو وڃي ٿو، اين جي او يا مقامي آفيس مرمت ڪري ٿي، ۽ ڪميونٽي تصديق ڪري ٿي ته مرمت قائم آهي."),
    "home.open": _("Open cases", "کھلے کیس", "کليل ڪيس"),
    "home.high": _("High priority or risk", "اعلیٰ ترجیح یا خطرہ", "اعليٰ ترجيح يا خطرو"),
    "home.review": _("Waiting for review", "جائزے کے منتظر", "جائزي جا منتظر"),
    "home.done": _("Fixes confirmed", "تصدیق شدہ مرمتیں", "تصديق ٿيل مرمتون"),
    "home.kind": _("Type", "قسم", "قسم"),
    "home.level": _("Level", "سطح", "سطح"),
    "home.status": _("Status", "حیثیت", "حيثيت"),
    "home.all": _("All", "سب", "سڀ"),
    "home.apply": _("Filter", "فلٹر کریں", "فلٽر ڪريو"),
    "home.cases": _("Cases", "کیس", "ڪيس"),
    "home.empty": _("No cases match these filters.", "ان فلٹرز سے کوئی کیس نہیں ملا۔", "انهن فلٽرن سان ڪو ڪيس نه مليو."),
    "home.code": _("Code", "کوڈ", "ڪوڊ"),
    "home.place": _("Place", "جگہ", "جڳهه"),
    "home.reported": _("Reported", "تاریخ", "تاريخ"),
    "home.map_note": _("Public pins are rounded to about 100 m for leaks and about 1 km for water sources, so homes are not exposed.",
                       "گھروں کی حفاظت کے لیے نقشے پر مقامات لیکیج کے لیے تقریباً 100 میٹر اور پانی کے ذرائع کے لیے تقریباً 1 کلومیٹر تک گول کیے گئے ہیں۔",
                       "گهرن جي حفاظت لاءِ نقشي تي جڳهون ليڪيج لاءِ لڳ ڀڳ 100 ميٽر ۽ پاڻيءَ جي ذريعن لاءِ لڳ ڀڳ 1 ڪلوميٽر تائين گول ڪيون ويون آهن."),
    "legend.high": _("High", "اعلیٰ", "اعليٰ"),
    "legend.medium": _("Medium", "درمیانہ", "وچولو"),
    "legend.other": _("Low or no flag", "کم یا کوئی نشان نہیں", "گهٽ يا ڪو نشان ناهي"),
    "legend.confirmed": _("Fix confirmed", "مرمت کی تصدیق", "مرمت جي تصديق"),

    # ----------------------------------------------------- kinds, levels
    "kind.leak": _("Leak or standing water", "لیکیج یا کھڑا پانی", "ليڪيج يا بيٺل پاڻي"),
    "kind.quality": _("Water source quality", "پانی کے ذریعے کا معیار", "پاڻيءَ جي ذريعي جو معيار"),
    "level.high": _("High", "اعلیٰ", "اعليٰ"),
    "level.medium": _("Medium", "درمیانہ", "وچولو"),
    "level.low": _("Low", "کم", "گهٽ"),
    "level.unflagged": _("No flag, lab test still needed", "کوئی نشان نہیں، لیبارٹری ٹیسٹ اب بھی ضروری", "ڪو نشان ناهي، ليبارٽري ٽيسٽ اڃا ضروري"),
    "level.unknown": _("Not enough data", "ناکافی معلومات", "ناڪافي معلومات"),
    "case.priority": _("Repair priority", "مرمت کی ترجیح", "مرمت جي ترجيح"),
    "case.risk": _("Risk category", "خطرے کا درجہ", "خطري جو درجو"),

    # ----------------------------------------------------------- status
    "status.new": _("Waiting for review", "جائزے کا منتظر", "جائزي جو منتظر"),
    "status.reviewed": _("Open for an NGO", "این جی او کے لیے کھلا", "اين جي او لاءِ کليل"),
    "status.assigned": _("NGO working on it", "این جی او کام کر رہی ہے", "اين جي او ڪم ڪري رهي آهي"),
    "status.fixed": _("Fix reported, being checked", "مرمت کی اطلاع، جانچ جاری", "مرمت جي اطلاع، جانچ جاري"),
    "status.confirmed": _("Fix confirmed", "مرمت کی تصدیق ہو گئی", "مرمت جي تصديق ٿي وئي"),
    "status.rejected": _("Rejected", "مسترد", "رد ٿيل"),
    "status.merged": _("Merged with another report", "دوسری رپورٹ میں شامل", "ٻي رپورٽ ۾ شامل"),
    "step.new": _("Reported", "رپورٹ", "رپورٽ"),
    "step.reviewed": _("Reviewed", "جائزہ", "جائزو"),
    "step.assigned": _("Assigned", "ذمہ داری", "ذميواري"),
    "step.fixed": _("Fixed", "مرمت", "مرمت"),
    "step.confirmed": _("Confirmed", "تصدیق", "تصديق"),

    # ------------------------------------------------------ report form
    "report.title": _("Report a water problem", "پانی کا مسئلہ رپورٹ کریں", "پاڻيءَ جو مسئلو رپورٽ ڪريو"),
    "report.lead": _("No account needed. You get a code to follow your report.",
                     "اکاؤنٹ کی ضرورت نہیں۔ آپ کو رپورٹ دیکھنے کے لیے ایک کوڈ ملے گا۔",
                     "اڪائونٽ جي ضرورت ناهي. توهان کي رپورٽ ڏسڻ لاءِ هڪ ڪوڊ ملندو."),
    "report.what": _("What are you reporting?", "آپ کیا رپورٹ کر رہے ہیں؟", "توهان ڇا رپورٽ ڪري رهيا آهيو؟"),
    "report.where": _("Where is it?", "یہ کہاں ہے؟", "اهو ڪٿي آهي؟"),
    "report.map_hint": _("Tap the map to set the place, use your location, or type the numbers.",
                         "جگہ طے کرنے کے لیے نقشے پر ٹیپ کریں، اپنا مقام استعمال کریں، یا نمبر لکھیں۔",
                         "جڳهه مقرر ڪرڻ لاءِ نقشي تي ٽيپ ڪريو، پنهنجي جڳهه استعمال ڪريو، يا انگ لکو."),
    "report.use_location": _("Use my location", "میرا مقام استعمال کریں", "منهنجي جڳهه استعمال ڪريو"),
    "report.lat": _("Latitude", "عرض البلد", "ويڪرائي ڦاڪ"),
    "report.lng": _("Longitude", "طول البلد", "ڊيگهائي ڦاڪ"),
    "report.place": _("Place name or landmark", "جگہ کا نام یا نشانی", "جڳهه جو نالو يا نشاني"),
    "report.description": _("What do you see? (optional)", "آپ کیا دیکھ رہے ہیں؟ (اختیاری)", "توهان ڇا ڏسي رهيا آهيو؟ (اختياري)"),
    "report.photo": _("Photo", "تصویر", "تصوير"),
    "report.photo_leak_hint": _("Required. JPG, PNG or WebP, up to 8 MB.", "ضروری۔ JPG، PNG یا WebP، زیادہ سے زیادہ 8 MB۔", "ضروري. JPG، PNG يا WebP، وڌ ۾ وڌ 8 MB."),
    "report.photo_quality_hint": _("Optional. A photo of the well, pump or tap.", "اختیاری۔ کنویں، پمپ یا نل کی تصویر۔", "اختياري. کوھ، پمپ يا نل جي تصوير."),
    "report.leak_section": _("About the leak", "لیکیج کے بارے میں", "ليڪيج بابت"),
    "report.spread": _("How far does the water spread?", "پانی کتنا پھیلا ہوا ہے؟", "پاڻي ڪيترو پکڙيل آهي؟"),
    "spread.1": _("A small patch", "ایک چھوٹا حصہ", "هڪ ننڍو حصو"),
    "spread.2": _("Part of the street", "گلی کا کچھ حصہ", "گهٽيءَ جو ڪجهه حصو"),
    "spread.3": _("The whole street", "پوری گلی", "سڄي گهٽي"),
    "report.blocked": _("The road or path is blocked", "سڑک یا راستہ بند ہے", "رستو يا واٽ بند آهي"),
    "report.quality_section": _("About the water source", "پانی کے ذریعے کے بارے میں", "پاڻيءَ جي ذريعي بابت"),
    "report.source_type": _("Type of source", "ذریعے کی قسم", "ذريعي جو قسم"),
    "source.well": _("Well", "کنواں", "کوھ"),
    "source.hand_pump": _("Hand pump", "ہینڈ پمپ", "هينڊ پمپ"),
    "source.tap": _("Tap or supply line", "نل یا سپلائی لائن", "نل يا سپلاءِ لائين"),
    "source.other": _("Other", "دیگر", "ٻيو"),
    "report.readings": _("Readings: enter what you have", "ریڈنگز: جو موجود ہو درج کریں", "ريڊنگون: جيڪي موجود هجن درج ڪريو"),
    "report.ph": _("pH", "pH", "pH"),
    "report.tds": _("TDS (mg/L)", "TDS (mg/L)", "TDS (mg/L)"),
    "report.turbidity": _("Turbidity (NTU)", "گدلاپن (NTU)", "ڌنڌلاپڻ (NTU)"),
    "report.field_test": _("Field test kit result", "فیلڈ ٹیسٹ کٹ کا نتیجہ", "فيلڊ ٽيسٽ ڪٽ جو نتيجو"),
    "field.none": _("No field test done", "کوئی فیلڈ ٹیسٹ نہیں کیا", "ڪو فيلڊ ٽيسٽ نه ڪيو"),
    "field.bacteria": _("Bacteria detected", "بیکٹیریا پائے گئے", "بيڪٽيريا مليا"),
    "field.arsenic": _("Arsenic above kit limit", "آرسینک کٹ کی حد سے زیادہ", "آرسينڪ ڪٽ جي حد کان وڌيڪ"),
    "field.fluoride": _("Fluoride above kit limit", "فلورائیڈ کٹ کی حد سے زیادہ", "فلورائيڊ ڪٽ جي حد کان وڌيڪ"),
    "report.privacy": _("Do not include names or phone numbers. Exact locations are seen only by reviewers and the assigned NGO. Faces are blurred before any photo goes public.",
                        "نام یا فون نمبر شامل نہ کریں۔ درست مقام صرف جائزہ کار اور متعلقہ این جی او دیکھ سکتے ہیں۔ کوئی بھی تصویر عام کرنے سے پہلے چہرے دھندلے کیے جاتے ہیں۔",
                        "نالا يا فون نمبر شامل نه ڪريو. صحيح جڳهه رڳو جائزو وٺندڙ ۽ لاڳاپيل اين جي او ڏسي سگهن ٿا. ڪا به تصوير عام ڪرڻ کان اڳ چهرا ڌنڌلا ڪيا ويندا آهن."),
    "report.submit": _("Send report", "رپورٹ بھیجیں", "رپورٽ موڪليو"),

    # ------------------------------------------------- errors, messages
    "err.kind": _("Choose what you are reporting.", "منتخب کریں کہ آپ کیا رپورٹ کر رہے ہیں۔", "چونڊيو ته توهان ڇا رپورٽ ڪري رهيا آهيو."),
    "err.location": _("Mark the place on the map, inside Pakistan.", "پاکستان کے اندر نقشے پر جگہ کا نشان لگائیں۔", "پاڪستان اندر نقشي تي جڳهه جو نشان لڳايو."),
    "err.place": _("Enter a place name of up to 80 characters.", "80 حروف تک جگہ کا نام لکھیں۔", "80 اکرن تائين جڳهه جو نالو لکو."),
    "err.description": _("The description must be 500 characters or fewer.", "تفصیل 500 حروف یا اس سے کم ہونی چاہیے۔", "تفصيل 500 اکرن يا ان کان گهٽ هجڻ گهرجي."),
    "err.photo_needed": _("Add a photo of the leak or standing water.", "لیکیج یا کھڑے پانی کی تصویر شامل کریں۔", "ليڪيج يا بيٺل پاڻيءَ جي تصوير شامل ڪريو."),
    "err.bad_photo": _("That file is not a readable JPG, PNG or WebP photo.", "یہ فائل قابلِ مطالعہ JPG، PNG یا WebP تصویر نہیں ہے۔", "هيءَ فائل پڙهڻ لائق JPG، PNG يا WebP تصوير ناهي."),
    "err.number": _("{name} must be a number from {low} to {high}.", "{name} کو {low} سے {high} تک کا عدد ہونا چاہیے۔", "{name} کي {low} کان {high} تائين جو انگ هجڻ گهرجي."),
    "err.need_reading": _("Enter at least one reading or a field test result.", "کم از کم ایک ریڈنگ یا فیلڈ ٹیسٹ کا نتیجہ درج کریں۔", "گهٽ ۾ گهٽ هڪ ريڊنگ يا فيلڊ ٽيسٽ جو نتيجو درج ڪريو."),
    "err.choice": _("Choose an option from the list.", "فہرست میں سے ایک انتخاب کریں۔", "فهرست مان هڪ چونڊ ڪريو."),
    "err.too_many": _("Too many requests from this connection. Try again later.", "اس کنکشن سے بہت زیادہ درخواستیں۔ بعد میں کوشش کریں۔", "هن ڪنيڪشن مان تمام گهڻيون درخواستون. پوءِ ڪوشش ڪريو."),
    "err.code_not_found": _("No report has that code. Check it and try again.", "اس کوڈ کی کوئی رپورٹ نہیں۔ دوبارہ دیکھ کر کوشش کریں۔", "هن ڪوڊ جي ڪا رپورٽ ناهي. ٻيهر ڏسي ڪوشش ڪريو."),
    "err.pledge_closed": _("This case is not open for pledges.", "یہ کیس وعدوں کے لیے کھلا نہیں ہے۔", "هي ڪيس واعدن لاءِ کليل ناهي."),
    "err.vote_closed": _("Follow-up is not open for this case.", "اس کیس کے لیے فالو اَپ کھلا نہیں ہے۔", "هن ڪيس لاءِ فالو اَپ کليل ناهي."),
    "err.voted": _("You already answered for this case.", "آپ اس کیس کے لیے جواب دے چکے ہیں۔", "توهان هن ڪيس لاءِ جواب ڏئي چڪا آهيو."),
    "ok.received": _("Report {code} received. Keep this code to follow it. A reviewer will check it next.",
                     "رپورٹ {code} موصول ہو گئی۔ اسے دیکھنے کے لیے یہ کوڈ سنبھال کر رکھیں۔ اب جائزہ کار اسے دیکھے گا۔",
                     "رپورٽ {code} ملي وئي. ان کي ڏسڻ لاءِ هي ڪوڊ سنڀالي رکو. هاڻي جائزو وٺندڙ ان کي ڏسندو."),
    "ok.pledge": _("Simulated pledge recorded. No money moved.", "فرضی وعدہ درج ہو گیا۔ کوئی رقم منتقل نہیں ہوئی۔", "فرضي واعدو درج ٿي ويو. ڪا رقم منتقل نه ٿي."),
    "ok.vote": _("Thank you. Your answer was recorded.", "شکریہ۔ آپ کا جواب درج ہو گیا۔", "مهرباني. توهان جو جواب درج ٿي ويو."),

    # ------------------------------------------------------- case page
    "case.title": _("Report {code}", "رپورٹ {code}", "رپورٽ {code}"),
    "case.reported_on": _("Reported {date}", "رپورٹ کی تاریخ {date}", "رپورٽ جي تاريخ {date}"),
    "case.reporters": _("{n} people reported this problem.", "{n} افراد نے یہ مسئلہ رپورٹ کیا۔", "{n} ماڻهن هي مسئلو رپورٽ ڪيو."),
    "case.why": _("Why this level", "یہ سطح کیوں", "هيءَ سطح ڇو"),
    "case.next": _("Recommended next steps", "تجویز کردہ اگلے اقدامات", "تجويز ڪيل ايندڙ قدم"),
    "case.lab_note": _("pH, TDS and turbidity do not detect bacteria, arsenic or fluoride. AquaGuard never declares a source fit to drink from these readings alone.",
                       "pH، TDS اور گدلاپن سے بیکٹیریا، آرسینک یا فلورائیڈ کا پتہ نہیں چلتا۔ ایکوا گارڈ صرف ان ریڈنگز کی بنیاد پر کسی ذریعے کو پینے کے قابل قرار نہیں دیتا۔",
                       "pH، TDS ۽ ڌنڌلاپڻ سان بيڪٽيريا، آرسينڪ يا فلورائيڊ جو پتو نٿو پوي. ايڪوا گارڊ رڳو انهن ريڊنگن جي بنياد تي ڪنهن ذريعي کي پيئڻ لائق قرار نٿو ڏئي."),
    "case.progress": _("Progress", "پیش رفت", "پيش رفت"),
    "case.timeline": _("Timeline", "ٹائم لائن", "ٽائيم لائين"),
    "case.details": _("Details", "تفصیلات", "تفصيل"),
    "case.description": _("Description", "تفصیل", "تفصيل"),
    "case.source_type": _("Source", "ذریعہ", "ذريعو"),
    "case.readings": _("Readings", "ریڈنگز", "ريڊنگون"),
    "case.cause": _("Cause (set by reviewer)", "وجہ (جائزہ کار کی رائے)", "سبب (جائزو وٺندڙ جي راءِ)"),
    "cause.pipe": _("Pipe leak", "پائپ لیکیج", "پائپ ليڪيج"),
    "cause.rain": _("Rainwater", "بارش کا پانی", "مينهن جو پاڻي"),
    "cause.sewage": _("Sewage overflow", "سیوریج کا بہاؤ", "گٽر جو وهڪرو"),
    "cause.unclear": _("Unclear, site visit needed", "غیر واضح، موقع کا معائنہ ضروری", "غير واضح، موقعي جو معائنو ضروري"),
    "case.photos": _("Photos", "تصاویر", "تصويرون"),
    "case.before": _("Before", "پہلے", "اڳ"),
    "case.after": _("After", "بعد میں", "پوءِ"),
    "case.photo_private": _("The photo stays private until a reviewer approves it.", "جائزہ کار کی منظوری تک تصویر نجی رہتی ہے۔", "جائزو وٺندڙ جي منظوري تائين تصوير ذاتي رهي ٿي."),
    "case.no_photo": _("No photo.", "کوئی تصویر نہیں۔", "ڪا تصوير ناهي."),
    "case.location": _("Location", "مقام", "جڳهه"),
    "case.location_rounded": _("Shown to the nearest {size} to protect privacy.", "رازداری کے لیے تقریباً {size} تک دکھایا گیا ہے۔", "رازداري لاءِ لڳ ڀڳ {size} تائين ڏيکاريو ويو آهي."),
    "case.ngo_section": _("NGO action", "این جی او کی کارروائی", "اين جي او جي ڪارروائي"),
    "case.waiting_ngo": _("Approved and waiting for a verified NGO or local office to take it on.", "منظور شدہ، کسی تصدیق شدہ این جی او یا مقامی دفتر کا منتظر۔", "منظور ٿيل، ڪنهن تصديق ٿيل اين جي او يا مقامي آفيس جو منتظر."),
    "case.ngo": _("NGO", "این جی او", "اين جي او"),
    "case.verified": _("Registration {reg} checked with {authority} on {date}.", "رجسٹریشن {reg} کی {authority} سے {date} کو تصدیق کی گئی۔", "رجسٽريشن {reg} جي {authority} سان {date} تي تصديق ڪئي وئي."),
    "case.estimate": _("Cost estimate", "تخمینۂ لاگت", "لاڳت جو اندازو"),
    "case.plan": _("Plan", "منصوبہ", "منصوبو"),
    "case.spent": _("Reported spending", "رپورٹ کردہ خرچ", "رپورٽ ڪيل خرچ"),
    "case.payment": _("To donate, use the NGO's official channel", "عطیہ کے لیے این جی او کا سرکاری ذریعہ استعمال کریں", "عطيي لاءِ اين جي او جو سرڪاري ذريعو استعمال ڪريو"),
    "case.payment_warn": _("AquaGuard does not collect or hold money. Check this channel on the NGO's own website before giving.",
                           "ایکوا گارڈ رقم جمع یا اپنے پاس نہیں رکھتا۔ عطیہ دینے سے پہلے این جی او کی اپنی ویب سائٹ پر یہ ذریعہ چیک کریں۔",
                           "ايڪوا گارڊ رقم گڏ يا پاڻ وٽ نٿو رکي. عطيو ڏيڻ کان اڳ اين جي او جي پنهنجي ويب سائيٽ تي هي ذريعو چيڪ ڪريو."),
    "case.pledges": _("Simulated pledges (demo)", "فرضی وعدے (ڈیمو)", "فرضي واعدا (ڊيمو)"),
    "case.pledge_total": _("Rs {total} pledged by {n} people. Simulated: no money moved.", "{n} افراد نے {total} روپے کا وعدہ کیا۔ فرضی: کوئی رقم منتقل نہیں ہوئی۔", "{n} ماڻهن {total} رپين جو واعدو ڪيو. فرضي: ڪا رقم منتقل نه ٿي."),
    "case.pledge_amount": _("Amount (Rs)", "رقم (روپے)", "رقم (رپيا)"),
    "case.pledge_btn": _("Record a simulated pledge", "فرضی وعدہ درج کریں", "فرضي واعدو درج ڪريو"),
    "case.retest": _("Retest after the fix", "مرمت کے بعد دوبارہ ٹیسٹ", "مرمت کان پوءِ ٻيهر ٽيسٽ"),
    "case.followup": _("Is the repair still working?", "کیا مرمت اب بھی قائم ہے؟", "ڇا مرمت اڃا قائم آهي؟"),
    "case.followup_opens": _("Community follow-up opens on {date}.", "کمیونٹی فالو اَپ {date} کو کھلے گا۔", "ڪميونٽي فالو اَپ {date} تي کلندو."),
    "case.working": _("Still working", "اب بھی ٹھیک ہے", "اڃا ٺيڪ آهي"),
    "case.returned": _("Problem returned", "مسئلہ واپس آ گیا", "مسئلو واپس آيو"),
    "case.followup_counts": _("{working} say still working; {returned} say the problem returned.", "{working} کے مطابق ٹھیک ہے؛ {returned} کے مطابق مسئلہ واپس آ گیا۔", "{working} مطابق ٺيڪ آهي؛ {returned} مطابق مسئلو واپس آيو."),
    "case.reopened": _("This case was reopened {n} time(s) after people reported the problem returned.", "لوگوں کی اطلاع پر کہ مسئلہ واپس آ گیا، یہ کیس {n} بار دوبارہ کھولا گیا۔", "ماڻهن جي اطلاع تي ته مسئلو واپس آيو، هي ڪيس {n} دفعا ٻيهر کوليو ويو."),
    "case.merged_note": _("This report was merged into {code}, which tracks the same problem.", "یہ رپورٹ {code} میں شامل کر دی گئی، جو اسی مسئلے کو دیکھ رہی ہے۔", "هيءَ رپورٽ {code} ۾ شامل ڪئي وئي، جيڪا ساڳئي مسئلي کي ڏسي رهي آهي."),
    "case.rejected_note": _("A reviewer rejected this report. It is not shown on the public map.", "جائزہ کار نے یہ رپورٹ مسترد کر دی۔ یہ عوامی نقشے پر نہیں دکھائی جاتی۔", "جائزو وٺندڙ هيءَ رپورٽ رد ڪري ڇڏي. اها عوامي نقشي تي نٿي ڏيکاري وڃي."),

    # ---------------------------------------------------- timeline acts
    "act.submitted": _("Report submitted", "رپورٹ جمع ہوئی", "رپورٽ جمع ٿي"),
    "act.approved": _("Approved by a reviewer", "جائزہ کار نے منظور کیا", "جائزو وٺندڙ منظور ڪيو"),
    "act.merge_target": _("Another report of this problem was merged in", "اسی مسئلے کی ایک اور رپورٹ شامل ہوئی", "ساڳئي مسئلي جي هڪ ٻي رپورٽ شامل ٿي"),
    "act.claimed": _("Claimed by an NGO with a plan and estimate", "این جی او نے منصوبے اور تخمینے کے ساتھ ذمہ داری لی", "اين جي او منصوبي ۽ اندازي سان ذميواري کنئي"),
    "act.fixed": _("Fix reported by the NGO", "این جی او نے مرمت کی اطلاع دی", "اين جي او مرمت جي اطلاع ڏني"),
    "act.confirmed": _("Fix confirmed by a reviewer", "جائزہ کار نے مرمت کی تصدیق کی", "جائزو وٺندڙ مرمت جي تصديق ڪئي"),
    "act.sent_back": _("Fix failed the check and was sent back", "مرمت جانچ میں ناکام، واپس بھیجی گئی", "مرمت جانچ ۾ ناڪام، واپس موڪلي وئي"),
    "act.reopened": _("Reopened after the community reported the problem returned", "کمیونٹی کی اطلاع پر دوبارہ کھولا گیا", "ڪميونٽي جي اطلاع تي ٻيهر کوليو ويو"),

    # ------------------------------------------------------------ track
    "track.title": _("Track a report", "رپورٹ دیکھیں", "رپورٽ ڏسو"),
    "track.lead": _("Enter the code you got when you sent the report, for example AG-3F9A1C.", "رپورٹ بھیجتے وقت ملنے والا کوڈ درج کریں، مثلاً AG-3F9A1C۔", "رپورٽ موڪليندي مليل ڪوڊ درج ڪريو، مثال طور AG-3F9A1C."),
    "track.code": _("Report code", "رپورٹ کوڈ", "رپورٽ ڪوڊ"),
    "track.go": _("Show report", "رپورٹ دکھائیں", "رپورٽ ڏيکاريو"),
    "error.title": _("Something went wrong", "کچھ غلط ہو گیا", "ڪجهه غلط ٿي ويو"),
    "error.home": _("Back to the map", "نقشے پر واپس", "نقشي تي واپس"),

    # ------------------------------------------- screening reasons: leaks
    "r.spread_1": _("Water covers a small patch (+1).", "پانی ایک چھوٹے حصے پر ہے (+1)۔", "پاڻي هڪ ننڍي حصي تي آهي (+1)."),
    "r.spread_2": _("Water covers part of the street (+2).", "پانی گلی کے کچھ حصے پر ہے (+2)۔", "پاڻي گهٽيءَ جي ڪجهه حصي تي آهي (+2)."),
    "r.spread_3": _("Water covers the whole street (+3).", "پانی پوری گلی پر ہے (+3)۔", "پاڻي سڄي گهٽيءَ تي آهي (+3)."),
    "r.blocked": _("The road or path is blocked (+2).", "سڑک یا راستہ بند ہے (+2)۔", "رستو يا واٽ بند آهي (+2)."),
    "r.nearby": _("{count} other open leak report(s) within 100 m (+{points}).", "100 میٹر کے اندر لیکیج کی {count} دیگر کھلی رپورٹیں (+{points})۔", "100 ميٽرن اندر ليڪيج جون {count} ٻيون کليل رپورٽون (+{points})."),
    "r.total": _("Total score {total}. High is 5 or more, medium is 3 or 4.", "کل اسکور {total}۔ 5 یا زیادہ اعلیٰ، 3 یا 4 درمیانہ۔", "ڪل اسڪور {total}. 5 يا وڌيڪ اعليٰ، 3 يا 4 وچولو."),

    # ------------------------------------------- screening reasons: water
    "r.ph_out": _("pH is {value}; the reference range is 6.5 to 8.5.", "pH {value} ہے؛ حوالہ حد 6.5 سے 8.5 ہے۔", "pH {value} آهي؛ حوالي جي حد 6.5 کان 8.5 آهي."),
    "r.ph_far": _("pH is {value}, far outside the reference range of 6.5 to 8.5.", "pH {value} ہے، جو 6.5 سے 8.5 کی حوالہ حد سے بہت باہر ہے۔", "pH {value} آهي، جيڪو 6.5 کان 8.5 جي حوالي جي حد کان گهڻو ٻاهر آهي."),
    "r.tds_out": _("TDS is {value} mg/L; the reference limit is 1,000 mg/L.", "TDS {value} mg/L ہے؛ حوالہ حد 1,000 mg/L ہے۔", "TDS {value} mg/L آهي؛ حوالي جي حد 1,000 mg/L آهي."),
    "r.tds_far": _("TDS is {value} mg/L, at least twice the reference limit of 1,000 mg/L.", "TDS {value} mg/L ہے، جو 1,000 mg/L کی حوالہ حد کا کم از کم دوگنا ہے۔", "TDS {value} mg/L آهي، جيڪو 1,000 mg/L جي حوالي جي حد جو گهٽ ۾ گهٽ ٻيڻو آهي."),
    "r.turb_out": _("Turbidity is {value} NTU; the reference limit is 5 NTU.", "گدلاپن {value} NTU ہے؛ حوالہ حد 5 NTU ہے۔", "ڌنڌلاپڻ {value} NTU آهي؛ حوالي جي حد 5 NTU آهي."),
    "r.turb_far": _("Turbidity is {value} NTU, at least twice the reference limit of 5 NTU.", "گدلاپن {value} NTU ہے، جو 5 NTU کی حوالہ حد کا کم از کم دوگنا ہے۔", "ڌنڌلاپڻ {value} NTU آهي، جيڪو 5 NTU جي حوالي جي حد جو گهٽ ۾ گهٽ ٻيڻو آهي."),
    "r.field_bacteria": _("Field test: bacteria detected.", "فیلڈ ٹیسٹ: بیکٹیریا پائے گئے۔", "فيلڊ ٽيسٽ: بيڪٽيريا مليا."),
    "r.field_arsenic": _("Field test: arsenic above the kit limit.", "فیلڈ ٹیسٹ: آرسینک کٹ کی حد سے زیادہ۔", "فيلڊ ٽيسٽ: آرسينڪ ڪٽ جي حد کان وڌيڪ."),
    "r.field_fluoride": _("Field test: fluoride above the kit limit.", "فیلڈ ٹیسٹ: فلورائیڈ کٹ کی حد سے زیادہ۔", "فيلڊ ٽيسٽ: فلورائيڊ ڪٽ جي حد کان وڌيڪ."),
    "r.inside": _("The readings given are inside the reference limits. This does not rule out bacteria, arsenic or fluoride.",
                  "دی گئی ریڈنگز حوالہ حدود کے اندر ہیں۔ اس سے بیکٹیریا، آرسینک یا فلورائیڈ کی موجودگی رد نہیں ہوتی۔",
                  "ڏنل ريڊنگون حوالي جي حدن اندر آهن. ان سان بيڪٽيريا، آرسينڪ يا فلورائيڊ جي موجودگي رد نٿي ٿئي."),
    "r.none": _("No readings were given, so nothing could be checked.", "کوئی ریڈنگ نہیں دی گئی، اس لیے کچھ جانچا نہیں جا سکا۔", "ڪا ريڊنگ نه ڏني وئي، تنهنڪري ڪجهه به جانچي نه سگهيو."),

    # ------------------------------------------------------- next steps
    "s.high_1": _("Do not drink this water untreated. Boil or treat it first.", "یہ پانی صاف کیے بغیر نہ پیئیں۔ پہلے ابالیں یا صاف کریں۔", "هي پاڻي صاف ڪرڻ کان سواءِ نه پيئو. پهريان اُباريو يا صاف ڪريو."),
    "s.high_2": _("Get a laboratory test within 7 days.", "7 دن کے اندر لیبارٹری ٹیسٹ کروائیں۔", "7 ڏينهن اندر ليبارٽري ٽيسٽ ڪرايو."),
    "s.high_3": _("A reviewer will route this to an NGO or local office.", "جائزہ کار اسے کسی این جی او یا مقامی دفتر کو بھیجے گا۔", "جائزو وٺندڙ هن کي ڪنهن اين جي او يا مقامي آفيس ڏانهن موڪليندو."),
    "s.medium_1": _("Treat the water before drinking.", "پینے سے پہلے پانی صاف کریں۔", "پيئڻ کان اڳ پاڻي صاف ڪريو."),
    "s.medium_2": _("Arrange a laboratory test.", "لیبارٹری ٹیسٹ کا انتظام کریں۔", "ليبارٽري ٽيسٽ جو بندوبست ڪريو."),
    "s.unflagged_1": _("A laboratory or field test for bacteria, arsenic and fluoride is still needed.", "بیکٹیریا، آرسینک اور فلورائیڈ کے لیے لیبارٹری یا فیلڈ ٹیسٹ اب بھی ضروری ہے۔", "بيڪٽيريا، آرسينڪ ۽ فلورائيڊ لاءِ ليبارٽري يا فيلڊ ٽيسٽ اڃا ضروري آهي."),
    "s.unknown_1": _("Take pH, TDS or turbidity readings, or use a field test kit.", "pH، TDS یا گدلاپن کی ریڈنگ لیں، یا فیلڈ ٹیسٹ کٹ استعمال کریں۔", "pH، TDS يا ڌنڌلاپڻ جي ريڊنگ وٺو، يا فيلڊ ٽيسٽ ڪٽ استعمال ڪريو."),
}


def translate(lang, key, **params):
    entry = T.get(key)
    if entry is None:
        text = key
    else:
        text = entry.get(lang) or entry["en"]
    return text.format(**params) if params else text


# Text for the social feed, campaigns, volunteering and the AI workflow.
from .i18n_extra import T_EXTRA  # noqa: E402

T.update(T_EXTRA)
from .i18n_v3 import T_V3  # noqa: E402

T.update(T_V3)
