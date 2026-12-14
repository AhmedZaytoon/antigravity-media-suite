# ⚡ Antigravity Media Suite Pro

تطبيق سطح مكتب متكامل لنظام ويندوز (Windows) بواجهة عربية حديثة لتحميل الفيديوهات والصور والستوريات من مختلف المنصات، بالإضافة إلى استخراج حالات تطبيق واتساب للويندوز وميديا المتصفح بضغطة زر.

---

## ✨ المميزات الرئيسية

- **مُحمّل الروابط الشامل (`yt-dlp` + محرك مدمج):**
  - تحميل فيديوهات وصوتيات (MP3) من **YouTube، TikTok، X (Twitter)، Facebook، Instagram** بجودات متعددة (Best / 1080p / 720p / 480p / MP3).
  - **دعم منشورات وألبومات إنستجرام (Posts & Carousels & Reels):** تحميل الصور المفردة والفيديوهات وألبومات الكاروسيل متعددة الشرائح بالكامل.
  - **ستوريات إنستجرام وفيسبوك:** تحميل ستوريات إنستجرام مباشرة عبر الكوكيز، ونافذة معاينة تفاعلية لاختيار وحفظ ستوريات وصور فيسبوك.
- **ساحب حالات واتساب ويندوز الحصري (WhatsApp Desktop):**
  - قراءة مباشرة وآمنة من كاش وذاكرة تطبيق **WhatsApp Desktop** على ويندوز (صور وفيديوهات) مع تمييز الحالات المؤكدة (`Status`) ومعاينتها قبل الحفظ.
- **قسم ميديا الفيسبوك والمتصفح (Chrome Cache):**
  - استخراج الفيديوهات والصور التي شاهدتها مؤخراً في متصفح Chrome ومعاينتها وحفظها.

---

## 📋 المتطلبات

- نظام التشغيل: **Windows 10 / Windows 11**
- **Python 3.10+** (مع تفعيل خيار `Add Python to PATH` أثناء التثبيت)
- **FFmpeg** (مطلوب لدمج الجودات العالية 1080p+ والتحويل إلى MP3 ومعاينة مصغرات الفيديو):
  ```powershell
  winget install Gyan.FFmpeg
  ```

---

## 🚀 التشغيل السريع (بضغطة واحدة)

1. حمّل أو انسخ مجلد المشروع إلى جهازك.
2. اضغط مرتين على ملف **`run.bat`**.
3. في التشغيل الأول، سيقوم `run.bat` تلقائياً بإنشاء بيئة افتراضية (`venv`) وتثبيت المكتبات من `requirements.txt` ثم تشغيل التطبيق مباشرة.

*(اختياري)* للتشغيل اليدوي من الطرفية:
```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
venv\Scripts\pythonw.exe video_downloader.pyw
```

---

## 🔐 طريقة استخراج `cookies.txt` لستوريات إنستجرام وفيسبوك

لتحميل الستوريات أو المنشورات الخاصة على إنستجرام وفيسبوك:
1. افتح متصفح **Google Chrome** وثبّت إضافة **[Get cookies.txt LOCALLY](https://chromewebstore.google.com/)** (أو أي إضافة موثوقة لتصدير الكوكيز بصيغة Netscape).
2. سجّل الدخول إلى حسابك في **Instagram** و **Facebook** داخل المتصفح.
3. اضغط على أيقونة الإضافة واختر **Export** لحفظ ملف `cookies.txt` (مثلاً في مجلد `Downloads`).
4. من داخل التطبيق في تبويب التحميل، فعّل خيار **"تفعيل كوكيز الحساب المسجلة"** واختر ملف `cookies.txt` عبر زر **"تحديد ملف cookies.txt"**.

> ⚠️ **تنبيه أمني:** لا تشارك ملف `cookies.txt` مع أي شخص أو ترفعه على GitHub؛ فهو يحتوي على جلسة تسجيل دخولك (تم تجاهله تلقائياً في `.gitignore`).

---

## 🟢 طريقة استخدام تبويب حالات واتساب ويندوز (WhatsApp Desktop)

1. افتح تطبيق **WhatsApp Desktop** (تطبيق ويندوز الرسمي من متجر مايكروسوفت) على جهازك.
2. **شاهد الحالات أولاً** داخل تطبيق واتساب (وبالنسبة للفيديوهات، انتظر لحظات حتى يكتمل تشغيلها/تحميلها).
3. انتقل إلى تبويب **"حالات واتساب ويندوز (WhatsApp Desktop)"** في التطبيق واضغط **"فحص وتحديث حالات الواتساب"**.
4. يمكنك تصفية النتائج (الحالات فقط / كل وسائط واتساب، فيديو / صور، المدة الزمنية)، ومعاينة أي ملف أو حفظه في مجلد `Downloads\حالات_الواتساب`.

---

## 🌐 English Overview

**Antigravity Media Suite Pro** is a Windows desktop media utility built with `customtkinter` featuring:
- **Universal Downloader:** Downloads videos and MP3 audio from **YouTube, Instagram (Posts, Reels, Carousels & Stories), Facebook (Videos, Photos & Stories), TikTok, and X**.
- **WhatsApp Desktop Status Saver:** Reads WhatsApp Desktop's local Windows cache and IndexedDB to preview and save viewed photo/video statuses in original quality.
- **Browser Media Sniffer:** Extracts recently viewed media from Google Chrome's local cache.

### Quick Start (Windows)
1. Ensure **Python 3.10+** and **FFmpeg** (`winget install Gyan.FFmpeg`) are installed.
2. Double-click **`run.bat`** — it automatically creates a `venv`, installs `requirements.txt` (`customtkinter`, `Pillow`, `curl_cffi`, `yt-dlp`) on first run, and launches `video_downloader.pyw`.
3. For **Instagram/Facebook Stories**, export your session cookies to `cookies.txt` using a local Netscape cookie exporter extension in Chrome and select it in the app.
4. For **WhatsApp Desktop Statuses**, view the statuses inside the Windows WhatsApp Desktop app first, then open the WhatsApp tab and click Scan.
