#!/usr/bin/env python3
"""إعادة فحص رخص الأفلام دورياً (آخر وضع للحقوق).
لكل فيلم مصدره في archive.org: يجلب البيانات الحالية ويقارن رابط الرخصة المخزّن بما في الأرشيف الآن.
يكتب في details_scene: license_checked_at، وlicense_alert عند: إخفاء المادة، حذفها، تغيّر الرخصة، أو زوال الرخصة.
لا يحذف شيئاً ولا يغيّر الرخصة؛ ينبّه فقط. التنبيهات تُلخَّص في stats/license_alerts.json."""
import json, os, re, sys, time, urllib.request, datetime

FILE = 'data_films.json'
UA = {'User-Agent': 'khayal-data/1.0 (license recheck)'}
FORCE = os.environ.get('FORCE', '0') == '1'
TODAY = datetime.date.today().isoformat()
MAX_AGE = 25  # يعيد الفحص لمن مضى عليه أكثر من هذا (أيام)


def archive_id(d):
    for k in ('source_url', 'video_url'):
        m = re.search(r'archive\.org/(?:details|download|embed|metadata)/([^/?#\s]+)', d.get(k, '') or '')
        if m:
            return m.group(1)
    return None


def fetch(i):
    req = urllib.request.Request(f'https://archive.org/metadata/{i}', headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {'_http': e.code}
    except Exception as e:
        return {'_err': str(e)}


def norm(u):
    return re.sub(r'^https?://|/+$', '', (u or '').strip().lower())


def first(v):
    return (v[0] if v else '') if isinstance(v, list) else (v or '')


def main():
    films = json.load(open(FILE, encoding='utf-8'))
    alerts, changed = [], 0
    for f in films:
        d = f.get('details_scene') or {}
        i = archive_id(d)
        if not i:
            continue
        last = d.get('license_checked_at', '')
        if not FORCE and last:
            try:
                if (datetime.date.today() - datetime.date.fromisoformat(last)).days < MAX_AGE:
                    continue
            except ValueError:
                pass
        j = fetch(i)
        time.sleep(1)
        alert = ''
        if '_err' in j:
            continue  # خطأ شبكة مؤقت: لا نغيّر شيئاً
        if j.get('_http') == 404 or (not j.get('metadata') and not j.get('is_dark')):
            alert = 'المادة لم تعد موجودة في archive.org'
        elif j.get('is_dark'):
            alert = 'المادة أُخفيت (dark) في archive.org: غالباً بسبب شكوى حقوق'
        elif j.get('metadata'):
            now = first(j['metadata'].get('licenseurl'))
            old = d.get('license_url', '')
            if not now and old:
                alert = 'أزال الأرشيف رابط الرخصة عن المادة'
            elif now and old and norm(now) != norm(old):
                alert = f'تغيّرت الرخصة في الأرشيف: كانت {old} وصارت {now}'
        if d.get('license_alert', '') != alert:
            changed += 1
        d['license_checked_at'] = TODAY
        if alert:
            d['license_alert'] = alert
            alerts.append({'id': f.get('id'), 'title': (f.get('main_scene') or {}).get('title_en', ''), 'alert': alert, 'source': i})
        else:
            d.pop('license_alert', None)
        f['details_scene'] = d
    json.dump(films, open(FILE, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    os.makedirs('stats', exist_ok=True)
    json.dump({'checked_at': TODAY, 'alerts': alerts}, open('stats/license_alerts.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print(f'تنبيهات: {len(alerts)}')
    for a in alerts:
        print('⚠️', a['id'], a['title'], '-', a['alert'])


if __name__ == '__main__':
    main()
