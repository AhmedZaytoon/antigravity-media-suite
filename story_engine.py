import os
import re
import time
import shutil
import datetime
from curl_cffi import requests

def parse_cookies_from_file(cookie_path, domain_filter=None):
    """Fast parser for Netscape format cookies.txt."""
    cookies = {}
    if not cookie_path or not os.path.exists(cookie_path):
        return cookies

    try:
        with open(cookie_path, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                parts = line.split('\t')
                if len(parts) >= 7:
                    dom = parts[0]
                    name = parts[5]
                    val = parts[6]
                    if domain_filter:
                        if any(df in dom for df in domain_filter):
                            cookies[name] = val
                    else:
                        cookies[name] = val
    except Exception:
        pass
    return cookies

def shortcode_to_media_id(shortcode):
    """Converts an Instagram shortcode (from /p/CODE or /reel/CODE) to numeric media ID."""
    alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
    media_id = 0
    for char in shortcode:
        media_id = media_id * 64 + alphabet.index(char)
    return str(media_id)

def download_instagram_story(url, save_dir, cookie_path, progress_cb=None, log_cb=None):
    """
    Downloads an Instagram story (video or photo) directly using session cookies.
    Supports both direct story URLs (/stories/user/id/) and profile stories (/stories/user/).
    """
    def log(msg):
        if log_cb:
            try:
                log_cb(msg)
            except Exception:
                pass
        else:
            try:
                print(msg)
            except Exception:
                pass

    def prog(pct, msg):
        if progress_cb:
            progress_cb(pct, msg)

    log("🔍 جارٍ فحص وتحليل رابط ستوري إنستجرام...")
    prog(0.1, "قراءة كوكيز الحساب وتجهيز الاتصال...")

    cookies = parse_cookies_from_file(cookie_path, domain_filter=['instagram.com'])
    if not cookies or 'sessionid' not in cookies:
        return False, "ملف cookies.txt غير موجود أو لا يحتوي على كوكيز إنستجرام (sessionid). يرجى تحديده من إعدادات الكوكيز."

    session = requests.Session(impersonate='chrome120')
    for name, val in cookies.items():
        session.cookies.set(name, val, domain='.instagram.com')

    headers = {
        'X-IG-App-ID': '936619743392459',
        'X-ASBD-ID': '359341',
        'X-Requested-With': 'XMLHttpRequest',
        'Referer': 'https://www.instagram.com/',
        'Origin': 'https://www.instagram.com',
    }

    # 1. Check if direct story ID is in URL
    m_id = re.search(r'/stories/[^/]+/(\d+)', url)
    target_media_ids = []
    username = "instagram_user"

    m_user = re.search(r'/stories/([^/?#]+)', url)
    if m_user:
        username = m_user.group(1)

    if m_id:
        target_media_ids.append(m_id.group(1))
        log(f"📌 تم استخراج معرّف الستوري: {m_id.group(1)}")
    else:
        log(f"📌 رابط حساب ستوري: @{username}، جارٍ البحث عن الستوريات النشطة...")
        prog(0.2, f"البحث عن ستوريات @{username} النشطة...")

        try:
            r_tray = session.get('https://www.instagram.com/api/v1/feed/reels_tray/', headers=headers, timeout=20)
            if r_tray.status_code == 200:
                tray_data = r_tray.json()
                for tray_item in tray_data.get('tray', []):
                    u_item = tray_item.get('user', {})
                    if u_item.get('username', '').lower() == username.lower():
                        media_ids = tray_item.get('media_ids', [])
                        if media_ids:
                            target_media_ids.extend([str(x) for x in media_ids])
                            log(f"✅ تم العثور على {len(media_ids)} ستوري نشطة للمستخدم @{username}")
                        break
        except Exception as e:
            log(f"ملاحظة أثناء فحص الشريط: {e}")

        if not target_media_ids:
            try:
                prof_r = session.get(f'https://www.instagram.com/{username}/', timeout=20)
                if prof_r.status_code == 200:
                    m_prof = re.search(r'"profile_id":"(\d+)"', prof_r.text)
                    if m_prof:
                        uid = m_prof.group(1)
                        m_headers = headers.copy()
                        m_headers['User-Agent'] = 'Instagram 278.0.0.19.115 Android (33/13; 420dpi; 1080x2400; Xiaomi; Redmi Note 10 Pro)'
                        r_m = session.get(f'https://i.instagram.com/api/v1/feed/reels_media/?reel_ids={uid}', headers=m_headers, timeout=20)
                        if r_m.status_code == 200:
                            reels = r_m.json().get('reels', {})
                            u_reels = reels.get(str(uid), {}).get('items', [])
                            for it in u_reels:
                                if 'id' in it:
                                    target_media_ids.append(str(it['id']).split('_')[0])
            except Exception as e:
                log(f"ملاحظة أثناء استعلام الملف: {e}")

    if not target_media_ids:
        return False, f"لم يتم العثور على أي ستوري نشطة حالياً للمستخدم @{username}. قد تكون الستوري انتهت مدتها (أكثر من 24 ساعة) أو أن الحساب خاص."

    log(f"🚀 جارٍ استخراج وتحميل {len(target_media_ids)} ستوري...")
    downloaded_files = []

    for idx, s_id in enumerate(target_media_ids, 1):
        prog(0.3 + (0.6 * (idx / len(target_media_ids))), f"جارٍ تحميل ستوري {idx} من {len(target_media_ids)}...")
        api_url = f'https://www.instagram.com/api/v1/media/{s_id}/info/'
        try:
            r_info = session.get(api_url, headers=headers, timeout=20)
            if r_info.status_code != 200:
                log(f"⚠️ تعذر جلب معلومات الستوري {s_id} (كود: {r_info.status_code})")
                continue

            data = r_info.json()
            items = data.get('items', [])
            if not items:
                continue

            item = items[0]
            is_video = 'video_versions' in item and bool(item['video_versions'])
            media_url = item['video_versions'][0]['url'] if is_video else item['image_versions2']['candidates'][0]['url']
            ext = '.mp4' if is_video else '.jpg'

            taken_at = item.get('taken_at', int(time.time()))
            dt_str = datetime.datetime.fromtimestamp(taken_at).strftime('%Y%m%d_%H%M%S')
            u_name = item.get('user', {}).get('username', username)
            filename = f"ستوري_انستجرام_{u_name}_{dt_str}_{s_id}{ext}"
            out_file = os.path.join(save_dir, filename)

            log(f"📥 بدء تنزيل {'الفيديو' if is_video else 'الصورة'}: {filename}...")
            resp = session.get(media_url, timeout=120)
            if resp.status_code == 200:
                with open(out_file, 'wb') as f:
                    f.write(resp.content)
                size_mb = len(resp.content) / (1024 * 1024)
                log(f"✅ تم حفظ الستوري بنجاح: {filename} ({size_mb:.2f} MB)")
                downloaded_files.append(out_file)
            else:
                log(f"⚠️ فشل تنزيل ملف الميديا للستوري {s_id}")

        except Exception as ex:
            log(f"⚠️ خطأ أثناء معالجة الستوري {s_id}: {ex}")

    if downloaded_files:
        prog(1.0, f"تم تحميل {len(downloaded_files)} ستوري بنجاح!")
        return True, downloaded_files
    else:
        return False, "تعذر تحميل ملفات الستوري. قد تكون انتهت صلاحيتها أو تم حذفها."

def download_instagram_post(url, save_dir, cookie_path, progress_cb=None, log_cb=None):
    """
    Downloads any Instagram post: Single Photo, Single Video, or Multi-slide Carousel (Album).
    Works on /p/CODE/ and /reel/CODE/ URLs.
    """
    def log(msg):
        if log_cb:
            try:
                log_cb(msg)
            except Exception:
                pass
        else:
            try:
                print(msg)
            except Exception:
                pass

    def prog(pct, msg):
        if progress_cb:
            progress_cb(pct, msg)

    m = re.search(r'/(?:p|reel)/([^/?#&]+)', url)
    if not m:
        return False, "لم يتم العثور على معرّف المنشور (Shortcode) في الرابط."

    shortcode = m.group(1)
    media_id = shortcode_to_media_id(shortcode)
    log(f"📌 معرّف منشور إنستجرام: {shortcode} (ID: {media_id})")
    prog(0.15, "الاتصال بإنستجرام واستخراج بيانات الصور والفيديو...")

    cookies = parse_cookies_from_file(cookie_path, domain_filter=['instagram.com'])
    session = requests.Session(impersonate='chrome120')
    for k, v in cookies.items():
        session.cookies.set(k, v, domain='.instagram.com')

    headers = {
        'X-IG-App-ID': '936619743392459',
        'X-ASBD-ID': '359341',
        'X-Requested-With': 'XMLHttpRequest',
        'Referer': f'https://www.instagram.com/p/{shortcode}/',
        'Origin': 'https://www.instagram.com',
    }

    api_url = f'https://www.instagram.com/api/v1/media/{media_id}/info/'
    r = session.get(api_url, headers=headers, timeout=20)
    if r.status_code != 200:
        return False, f"فشل استخراج المنشور من إنستجرام (كود الاستجابة: {r.status_code})."

    data = r.json()
    items = data.get('items', [])
    if not items:
        return False, "المنشور غير متاح أو قد تم حذفه أو أن الحساب خاص."

    post = items[0]
    username = post.get('user', {}).get('username', 'instagram')
    taken_at = post.get('taken_at', int(time.time()))
    dt_str = datetime.datetime.fromtimestamp(taken_at).strftime('%Y%m%d_%H%M%S')

    media_targets = []
    carousel = post.get('carousel_media')

    if carousel:
        log(f"🎠 تم اكتشاف ألبوم كاروسيل (Carousel) يحتوي على {len(carousel)} عنصر (صور وفيديوهات)...")
        for idx, slide in enumerate(carousel, 1):
            is_v = 'video_versions' in slide and bool(slide['video_versions'])
            m_url = slide['video_versions'][0]['url'] if is_v else slide['image_versions2']['candidates'][0]['url']
            ext = '.mp4' if is_v else '.jpg'
            fname = f"إنستجرام_{username}_{dt_str}_{shortcode}_سلايد_{idx}{ext}"
            media_targets.append({
                'url': m_url,
                'is_video': is_v,
                'filename': fname,
                'desc': f"سلايد {idx} ({'فيديو' if is_v else 'صورة'})"
            })
    else:
        is_v = 'video_versions' in post and bool(post['video_versions'])
        m_url = post['video_versions'][0]['url'] if is_v else post['image_versions2']['candidates'][0]['url']
        ext = '.mp4' if is_v else '.jpg'
        fname = f"إنستجرام_{username}_{dt_str}_{shortcode}{ext}"
        media_targets.append({
            'url': m_url,
            'is_video': is_v,
            'filename': fname,
            'desc': 'فيديو' if is_v else 'صورة'
        })

    saved_files = []
    total = len(media_targets)
    for idx, target in enumerate(media_targets, 1):
        prog(0.2 + (0.75 * (idx / total)), f"جارٍ تحميل {target['desc']} ({idx} من {total})...")
        log(f"📥 جارٍ تنزيل {target['desc']}: {target['filename']}...")
        out_path = os.path.join(save_dir, target['filename'])
        try:
            resp = session.get(target['url'], timeout=120)
            if resp.status_code == 200:
                with open(out_path, 'wb') as f:
                    f.write(resp.content)
                size_mb = len(resp.content) / (1024 * 1024)
                log(f"✅ تم حفظ: {target['filename']} ({size_mb:.2f} MB)")
                saved_files.append(out_path)
            else:
                log(f"⚠️ تعذر تنزيل {target['desc']}")
        except Exception as ex:
            log(f"⚠️ خطأ أثناء تنزيل {target['desc']}: {ex}")

    if saved_files:
        prog(1.0, f"تم تنزيل {len(saved_files)} ملف بنجاح!")
        return True, saved_files
    else:
        return False, "تعذر تنزيل ملفات المنشور."

def download_facebook_photo(url, save_dir, cookie_path=None, progress_cb=None, log_cb=None):
    """Downloads a Facebook Photo post directly at full resolution."""
    def log(msg):
        if log_cb:
            try:
                log_cb(msg)
            except Exception:
                pass
    def prog(pct, msg):
        if progress_cb:
            progress_cb(pct, msg)

    log("🔍 فحص صفحة صورة فيسبوك...")
    prog(0.2, "الاتصال بفيسبوك واستخراج رابط الصورة الأصلية...")

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
    }
    session = requests.Session(impersonate="chrome120")
    if cookie_path and os.path.exists(cookie_path):
        cookies = parse_cookies_from_file(cookie_path, domain_filter=['facebook.com'])
        for k, v in cookies.items():
            session.cookies.set(k, v, domain='.facebook.com')

    try:
        r = session.get(url, headers=headers, timeout=20)
        img_url = None
        m_og = re.search(r'<meta\s+property=["\']og:image["\']\s+content=["\']([^"\']+)["\']', r.text)
        if not m_og:
            m_og = re.search(r'content=["\']([^"\']+)["\']\s+property=["\']og:image["\']', r.text)
        if m_og:
            img_url = m_og.group(1).replace('&amp;', '&')

        if not img_url:
            scontent_matches = re.findall(r'https://scontent[^\s"\'<>]+\.(?:jpg|png|webp)[^\s"\'<>]*', r.text)
            if scontent_matches:
                img_url = scontent_matches[0]

        if not img_url:
            return False, "تعذر استخراج رابط الصورة من صفحة فيسبوك. قد تكون الصورة في مجموعة خاصة."

        prog(0.6, "تنزيل الصورة بالجودة الكاملة...")
        resp = session.get(img_url, timeout=60)
        if resp.status_code == 200:
            dt_str = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
            fname = f"صورة_فيسبوك_{dt_str}.jpg"
            out_path = os.path.join(save_dir, fname)
            with open(out_path, 'wb') as f:
                f.write(resp.content)
            size_mb = len(resp.content) / (1024 * 1024)
            log(f"✅ تم حفظ صورة فيسبوك بنجاح: {fname} ({size_mb:.2f} MB)")
            prog(1.0, "تم تنزيل الصورة بنجاح!")
            return True, [out_path]
        else:
            return False, "فشل تنزيل ملف الصورة من خوادم فيسبوك."
    except Exception as e:
        return False, f"خطأ أثناء معالجة صورة فيسبوك: {e}"

def grab_latest_facebook_stories(max_age_minutes=60, min_size=35000):
    """
    Finds recently viewed media (Facebook stories, reels, posts) from Chrome web cache.
    Returns list of items sorted by newest first, strictly filtering out small icons/emojis.
    """
    chrome_cache = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\Default\Cache\Cache_Data")
    if not os.path.exists(chrome_cache):
        return []

    now = time.time()
    cutoff = now - (max_age_minutes * 60)
    results = []

    try:
        for f in os.listdir(chrome_cache):
            if f.startswith('data_') or f.startswith('index'):
                continue
            fp = os.path.join(chrome_cache, f)
            try:
                st = os.stat(fp)
                if st.st_size < min_size or st.st_mtime < cutoff:
                    continue

                with open(fp, 'rb') as f_in:
                    head = f_in.read(16)

                ext = None
                kind = None
                if len(head) >= 8 and head[4:8] in [b'ftyp', b'moov']:
                    ext = ".mp4"
                    kind = "فيديو ستوري (Video MP4)"
                elif head.startswith(b'\xff\xd8\xff'):
                    ext = ".jpg"
                    kind = "صورة ستوري (Photo JPG)"
                elif head.startswith(b'\x89PNG'):
                    ext = ".png"
                    kind = "صورة (PNG)"
                elif head.startswith(b'RIFF') and b'WEBP' in head:
                    ext = ".webp"
                    kind = "صورة (WEBP)"

                if ext:
                    # Calculate relative time
                    diff_sec = int(now - st.st_mtime)
                    if diff_sec < 60:
                        rel_time = f"منذ {diff_sec} ثانية"
                    elif diff_sec < 3600:
                        rel_time = f"منذ {diff_sec // 60} دقيقة"
                    else:
                        rel_time = f"منذ {diff_sec // 3600} ساعة"

                    results.append({
                        'path': fp,
                        'filename': f,
                        'ext': ext,
                        'kind': kind,
                        'size_mb': st.st_size / (1024 * 1024),
                        'size_bytes': st.st_size,
                        'mtime': st.st_mtime,
                        'rel_time': rel_time,
                        'source': 'كاش المتصفح (Chrome)'
                    })
            except Exception:
                continue
    except Exception:
        pass

    results.sort(key=lambda x: x['mtime'], reverse=True)
    return results
