"""Generate 1072x1448 16-level E-ink grayscale daily news & weather PNGs for Kindle.

Designed to run automatically on GitHub Actions (Ubuntu) or locally on Windows/macOS.
Outputs into ./dist/:
  - daily.png   : Combined briefing (top live weather bar + bottom latest news)
  - news.png    : Newspaper front-page with 6-7 latest headlines & summaries
  - weather.png : Live weather + 5-day forecast + daily tips
  - index.html  : Simple mobile preview page
"""
import html as _html
import io
import json
import os
import re
import shutil
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parent
CFG_PATH = BASE / 'config.json'
DIST = BASE / 'dist'

BJ_TZ = timezone(timedelta(hours=8))
WEEKDAYS = '一二三四五六日'
NO_LINE_START = set('，。、；：！？》）”’.,;:!?)]')
UA = 'Mozilla/5.0 (compatible; MojingKindleDaily/1.0)'

BG = 248
INK = 18
DARK = 48
GRAY = 105
LIGHT = 178
PALE = 232

CITIES = {
    '上海': (31.23, 121.47), '北京': (39.90, 116.40), '杭州': (30.27, 120.16),
    '深圳': (22.54, 114.06), '成都': (30.57, 104.07), '南京': (32.06, 118.80),
    '广州': (23.13, 113.26), '苏州': (31.30, 120.59), '武汉': (30.59, 114.31),
    '重庆': (29.56, 106.55), '西安': (34.34, 108.94), '厦门': (24.48, 118.09),
    '青岛': (36.07, 120.38), '天津': (39.13, 117.20), '长沙': (28.23, 112.94),
    '合肥': (31.82, 117.23), '宁波': (29.87, 121.55), '福州': (26.07, 119.30),
    '郑州': (34.75, 113.63), '济南': (36.65, 117.12), '昆明': (25.04, 102.72),
    '香港': (22.32, 114.17), '大连': (38.91, 121.61), '哈尔滨': (45.75, 126.63),
}

NEWS_SOURCES = {
    '中新网要闻': 'https://www.chinanews.com.cn/rss/scroll-news.xml',
    '36氪': 'https://36kr.com/feed',
    'IT之家': 'https://www.ithome.com/rss/',
    '少数派': 'https://sspai.com/feed',
    '联合早报': 'https://plink.anyfeeder.com/zaobao/realtime/china',
}

_FONT_CACHE = {}

def _find_font(kind):
    candidates = {
        'sans': [
            '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
            '/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc',
            '/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc',
            '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
            r'C:\Windows\Fonts\msyh.ttc',
            '/System/Library/Fonts/PingFang.ttc',
        ],
        'bold': [
            '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
            '/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc',
            '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',
            r'C:\Windows\Fonts\msyhbd.ttc',
            '/System/Library/Fonts/PingFang.ttc',
        ],
        'serif': [
            '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc',
            '/usr/share/fonts/noto-cjk/NotoSerifCJK-Regular.ttc',
            '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
            r'C:\Windows\Fonts\simsun.ttc',
            '/System/Library/Fonts/Songti.ttc',
        ],
    }
    for p in candidates.get(kind, candidates['sans']):
        if os.path.isfile(p):
            return p
    return None

def get_font(kind, size):
    key = (kind, size)
    if key not in _FONT_CACHE:
        p = _find_font(kind)
        _FONT_CACHE[key] = ImageFont.truetype(p, size) if p else ImageFont.load_default()
    return _FONT_CACHE[key]

def tw(draw, txt, font):
    box = draw.textbbox((0, 0), txt, font=font)
    return box[2] - box[0]

def wrap_lines(draw, txt, font, max_w, max_lines=4):
    if not txt:
        return []
    lines, cur, tokens, buf = [], '', [], ''
    for ch in txt:
        if ord(ch) < 128 and not ch.isspace() and ch not in NO_LINE_START:
            buf += ch
        else:
            if buf:
                tokens.append(buf)
                buf = ''
            tokens.append(ch)
    if buf:
        tokens.append(buf)

    for tok in tokens:
        if tok == '\n':
            lines.append(cur.strip())
            cur = ''
            continue
        cand = cur + tok
        if tw(draw, cand, font) <= max_w:
            cur = cand
        elif tok in NO_LINE_START and cur:
            lines.append((cur + tok).strip())
            cur = ''
            if len(lines) >= max_lines:
                break
        else:
            if cur.strip():
                lines.append(cur.strip())
                cur = tok.lstrip()
            else:
                for c in tok:
                    if tw(draw, cur + c, font) <= max_w:
                        cur += c
                    else:
                        lines.append(cur)
                        cur = c
            if len(lines) >= max_lines:
                break
    if cur.strip() and len(lines) < max_lines:
        lines.append(cur.strip())
    if len(lines) == max_lines and len(''.join(lines)) < len(txt.strip()) - 2:
        last = lines[-1]
        while last and tw(draw, last + '…', font) > max_w:
            last = last[:-1]
        lines[-1] = last + '…'
    return lines

def draw_multiline(draw, x, y, txt, font, fill, max_w, line_h, max_lines=4):
    lines = wrap_lines(draw, txt, font, max_w, max_lines)
    for i, line in enumerate(lines):
        draw.text((x, y + i * line_h), line, font=font, fill=fill)
    return y + len(lines) * line_h

def http_get(url, timeout=12):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(2 * 1024 * 1024)

def weather_desc(code):
    if code in (0, 1): return '晴'
    if code == 2: return '多云'
    if code == 3: return '阴'
    if code <= 48: return '雾'
    if code < 60: return '细雨'
    if 71 <= code <= 77 or code in (85, 86): return '雪'
    if code >= 95: return '雷雨'
    return '小雨' if code in (61, 80) else '中雨' if code in (63, 81) else '大雨'

def weather_tip(we):
    desc = we.get('description', '')
    high = we.get('high', 20)
    low = we.get('low', 10)
    if '雨' in desc: return '今日有雨，出门记得带伞，注意路面防滑。'
    if '雪' in desc: return '降雪低温，注意防寒保暖与出行安全。'
    if high - low >= 10: return f'今日昼夜温差 {high - low}°C，建议采用洋葱式穿衣。'
    if low <= 6: return '气温偏低，外出护好颈部与脚踝保暖。'
    if high >= 30: return '天气较热，注意防晒与及时补充水分。'
    return '天气舒朗，适合午后散步与阅读放松。'

def fetch_weather(city):
    lat, lon = CITIES.get(city, CITIES['上海'])
    qs = urllib.parse.urlencode(dict(
        latitude=lat, longitude=lon, timezone='Asia/Shanghai', forecast_days=6,
        current='temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m',
        daily='weather_code,temperature_2m_max,temperature_2m_min',
    ))
    try:
        raw = json.loads(http_get('https://api.open-meteo.com/v1/forecast?' + qs).decode('utf-8'))
        d, c = raw['daily'], raw['current']
        days = [dict(
            date=d['time'][i],
            low=round(d['temperature_2m_min'][i]),
            high=round(d['temperature_2m_max'][i]),
            description=weather_desc(d['weather_code'][i]),
        ) for i in range(5)]
        return dict(
            city=city, temp=round(c['temperature_2m']),
            low=days[0]['low'], high=days[0]['high'],
            humidity=round(c['relative_humidity_2m']),
            wind=round(c['wind_speed_10m'], 1),
            description=weather_desc(c['weather_code']),
            days=days, source='Open-Meteo', demo=False,
        )
    except Exception as e:
        print('Weather fetch failed:', e)
        now = datetime.now(BJ_TZ)
        days = [dict(date=(now + timedelta(days=i)).strftime('%Y-%m-%d'), low=10, high=18, description='多云') for i in range(5)]
        return dict(city=city, temp=15, low=10, high=18, humidity=60, wind=8.0, description='多云', days=days, source='离线占位', demo=True)

def clean_text(s):
    if not s: return ''
    s = _html.unescape(re.sub(r'<[^>]+>', ' ', s))
    return re.sub(r'\s+', ' ', s).strip()

def fetch_news(primary, backups, limit=7):
    tried = []
    for name in [primary] + list(backups or []):
        if name in tried or name not in NEWS_SOURCES:
            continue
        tried.append(name)
        try:
            raw = http_get(NEWS_SOURCES[name], timeout=12)
            root = ET.fromstring(raw.decode('utf-8', 'ignore').encode('utf-8'))
            nodes = root.findall('.//item') or root.findall('.//{http://www.w3.org/2005/Atom}entry')
            items = []
            for node in nodes:
                title = desc = pub = ''
                for child in node:
                    tag = child.tag.split('}')[-1].lower()
                    if tag == 'title' and not title: title = clean_text(child.text)
                    elif tag in ('description', 'summary', 'content') and not desc: desc = clean_text(child.text)
                    elif tag in ('pubdate', 'published', 'updated') and not pub: pub = clean_text(child.text)
                if not title:
                    continue
                if len(desc) > 90:
                    desc = desc[:90].rstrip() + '…'
                m = re.search(r'(\d{2}:\d{2})', pub)
                items.append(dict(title=title, summary=desc, time=m.group(1) if m else ''))
                if len(items) >= limit:
                    break
            if items:
                return dict(source=name, items=items, demo=False)
        except Exception as e:
            print(f'News source {name} failed:', e)
    return dict(source=primary, items=[dict(title='新闻源暂时不可达，将在下一次整点自动重试', summary='', time='')], demo=True)

def save_eink(img, path):
    g = img.convert('L')
    lut = [min(255, round(i / 17.0) * 17) for i in range(256)]
    g.point(lut).save(path, format='PNG', optimize=True)

def draw_header(draw, W, title, right):
    draw.text((68, 54), title, font=get_font('serif', 56), fill=INK)
    fr = get_font('sans', 30)
    draw.text((W - 68 - tw(draw, right, fr), 74), right, font=fr, fill=GRAY)
    draw.line([(68, 142), (W - 68, 142)], fill=INK, width=4)
    draw.line([(68, 151), (W - 68, 151)], fill=LIGHT, width=1)

def draw_footer(draw, W, H, left, now):
    draw.line([(68, H - 96), (W - 68, H - 96)], fill=LIGHT, width=2)
    f = get_font('sans', 26)
    draw.text((68, H - 70), left, font=f, fill=GRAY)
    st = '云端更新 ' + now.strftime('%m-%d %H:%M')
    draw.text((W - 68 - tw(draw, st, f), H - 70), st, font=f, fill=GRAY)

def render_daily(W, H, we, news, now):
    """Combined page: compact live weather banner on top + 5 latest headlines below."""
    img = Image.new('L', (W, H), BG)
    draw = ImageDraw.Draw(img)
    date_lbl = f"{now.year}.{now.month:02d}.{now.day:02d}  星期{WEEKDAYS[now.weekday()]}"
    draw_header(draw, W, '墨境每日速览', date_lbl)

    # Compact Weather Banner (y=176..374)
    draw.rounded_rectangle([(68, 178), (W - 68, 376)], radius=14, fill=PALE, outline=INK, width=2)
    draw.text((98, 200), f"{we['temp']}°", font=get_font('serif', 112), fill=INK)
    draw.text((310, 210), f"{we['city']}  ·  {we['description']}", font=get_font('bold', 40), fill=INK)
    draw.text((310, 268), f"今日 {we['low']}° ~ {we['high']}°   湿度 {we['humidity']}%   风速 {we['wind']} km/h", font=get_font('sans', 27), fill=DARK)
    draw.text((310, 316), weather_tip(we), font=get_font('sans', 25), fill=GRAY)

    # News section (y=412..1320)
    draw.text((68, 412), f"热点新闻  ·  {news['source']}", font=get_font('serif', 40), fill=INK)
    draw.line([(68, 470), (W - 68, 470)], fill=INK, width=2)

    y = 498
    f_num = get_font('serif', 34)
    f_tit = get_font('bold', 34)
    f_sum = get_font('sans', 26)
    for idx, item in enumerate((news.get('items') or [])[:5], 1):
        if y > H - 170:
            break
        draw.text((68, y + 2), f"{idx:02d}", font=f_num, fill=GRAY)
        t = (f"[{item['time']}] " if item.get('time') else '') + item['title']
        ny = draw_multiline(draw, 130, y, t, f_tit, INK, W - 202, 46, max_lines=2)
        if item.get('summary') and ny < H - 180:
            ny = draw_multiline(draw, 130, ny + 6, item['summary'], f_sum, GRAY, W - 202, 36, max_lines=2)
        y = ny + 22
        if idx < 5 and y < H - 140:
            draw.line([(130, y - 10), (W - 68, y - 10)], fill=PALE, width=2)

    draw_footer(draw, W, H, f"天气 {we['source']} · 新闻 {news['source']}", now)
    return img

def render_news(W, H, news, now):
    img = Image.new('L', (W, H), BG)
    draw = ImageDraw.Draw(img)
    date_lbl = f"{news['source']}  ·  {now.year}.{now.month:02d}.{now.day:02d} 星期{WEEKDAYS[now.weekday()]}"
    draw_header(draw, W, '墨境日报', date_lbl)

    y = 186
    f_num = get_font('serif', 36)
    f_tit = get_font('bold', 35)
    f_sum = get_font('sans', 26)
    for idx, item in enumerate((news.get('items') or [])[:7], 1):
        if y > H - 185:
            break
        draw.text((68, y + 2), f"{idx:02d}", font=f_num, fill=GRAY)
        t = (f"[{item['time']}] " if item.get('time') else '') + item['title']
        ny = draw_multiline(draw, 132, y, t, f_tit, INK, W - 204, 46, max_lines=2)
        if item.get('summary') and ny < H - 185:
            ny = draw_multiline(draw, 132, ny + 6, item['summary'], f_sum, GRAY, W - 204, 36, max_lines=2)
        y = ny + 22
        if y < H - 145:
            draw.line([(132, y - 10), (W - 68, y - 10)], fill=PALE, width=2)

    draw_footer(draw, W, H, f"新闻来源：{news['source']}", now)
    return img

def render_weather(W, H, we, now):
    img = Image.new('L', (W, H), BG)
    draw = ImageDraw.Draw(img)
    date_lbl = f"{now.month}月{now.day}日  星期{WEEKDAYS[now.weekday()]}"
    draw_header(draw, W, f"{we['city']} · 天气", date_lbl)

    temp_s = f"{we['temp']}°"
    f_temp = get_font('serif', 184)
    draw.text((70, 200), temp_s, font=f_temp, fill=INK)
    rx = max(430, 100 + tw(draw, temp_s, f_temp))
    draw.text((rx, 240), str(we['description']), font=get_font('bold', 54), fill=INK)
    draw.text((rx, 318), f"今日 {we['low']}° ~ {we['high']}°", font=get_font('sans', 34), fill=DARK)
    draw.text((rx, 368), f"湿度 {we['humidity']}%   风速 {we['wind']} km/h", font=get_font('sans', 34), fill=GRAY)

    draw.line([(68, 476), (W - 68, 476)], fill=LIGHT, width=2)
    draw.text((68, 512), '未来五日预报', font=get_font('bold', 36), fill=DARK)
    days = (we.get('days') or [])[:5]
    col_w = (W - 136) // max(1, len(days))
    for i, d in enumerate(days):
        cx = 68 + i * col_w
        if i > 0:
            draw.line([(cx, 590), (cx, 810)], fill=PALE, width=2)
        dl = '今天' if i == 0 else ('明天' if i == 1 else d['date'][5:])
        f1, f2, f3 = get_font('sans', 30), get_font('bold', 36), get_font('sans', 30)
        draw.text((cx + (col_w - tw(draw, dl, f1)) // 2, 600), dl, font=f1, fill=GRAY)
        ds = str(d['description'])[:4]
        draw.text((cx + (col_w - tw(draw, ds, f2)) // 2, 668), ds, font=f2, fill=INK)
        rng = f"{d['low']}° / {d['high']}°"
        draw.text((cx + (col_w - tw(draw, rng, f3)) // 2, 742), rng, font=f3, fill=DARK)

    # Tip box
    draw.rounded_rectangle([(68, 900), (W - 68, 1140)], radius=16, fill=PALE, outline=INK, width=2)
    draw.text((104, 938), '今日出行提示', font=get_font('bold', 32), fill=GRAY)
    draw_multiline(draw, 104, 998, weather_tip(we), get_font('bold', 40), INK, W - 208, 58, max_lines=2)

    draw_footer(draw, W, H, f"数据来源：{we['source']}", now)
    return img

def main():
    cfg = json.loads(CFG_PATH.read_text('utf-8'))
    W, H = int(cfg.get('width', 1072)), int(cfg.get('height', 1448))
    now = datetime.now(BJ_TZ)
    we = fetch_weather(cfg.get('city', '上海'))
    news = fetch_news(cfg.get('news_source', '中新网要闻'), cfg.get('backup_news_sources', []))

    DIST.mkdir(parents=True, exist_ok=True)
    if (BASE / 'note.html').is_file():
        shutil.copy2(BASE / 'note.html', DIST / 'note.html')
    save_eink(render_daily(W, H, we, news, now), DIST / 'daily.png')
    save_eink(render_news(W, H, news, now), DIST / 'news.png')
    save_eink(render_weather(W, H, we, now), DIST / 'weather.png')
    (DIST / 'meta.json').write_text(json.dumps({
        'updated': now.strftime('%Y-%m-%d %H:%M:%S'),
        'city': we['city'],
        'news_source': news['source'],
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    (DIST / 'index.html').write_text(f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>墨境云端日报</title>
<style>body{{font-family:sans-serif;background:#f4f4f1;padding:20px;max-width:980px;margin:0 auto}} .grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px}} img{{width:100%;border:2px solid #222;border-radius:10px;background:#fff}}</style></head>
<body><h2>墨境云端日报 · 更新于 {now.strftime('%Y-%m-%d %H:%M')} (北京时间)</h2>
<div class="grid"><div><h4>daily.png（天气+新闻合体）</h4><img src="daily.png"></div><div><h4>news.png（热点新闻）</h4><img src="news.png"></div><div><h4>weather.png（天气预报）</h4><img src="weather.png"></div></div></body></html>""", encoding='utf-8')
    for f in ('daily.png', 'news.png', 'weather.png'):
        print(f'Generated dist/{f}: {(DIST / f).stat().st_size // 1024} KB')

if __name__ == '__main__':
    main()

