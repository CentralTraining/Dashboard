"""Read-only campaign-name schedules; append reminders to the existing private KPI.

No new recipients/jobs, message ledger keys, network credentials or AI services.
"""
import math
import re
import unicodedata
from datetime import date, datetime, time, timedelta


def campaign_range(campaign):
    try:
        year, month = map(int, str(campaign.get('month', '')).split('-'))
        if not 2000 <= year <= 2199 or not 1 <= month <= 12:
            return None
        name = unicodedata.normalize('NFKC', str(campaign.get('name', ''))).translate(str.maketrans({'–': '-', '—': '-', '−': '-'})).strip()
        match = re.search(r'(?:^|[\s(])((?:\d{1,2}(?:[./]\d{1,2})?(?:[./]\d{4})?)\s*-\s*(?:\d{1,2}(?:[./]\d{1,2})?(?:[./]\d{4})?)|\d{1,2}[./]\d{1,2}(?:[./]\d{4})?)\s*\)?$', name)
        if not match:
            return None
        tokens = re.split(r'\s*-\s*', match[1])
        def token(value):
            m = re.fullmatch(r'(\d{1,2})(?:[./](\d{1,2}))?(?:[./](\d{4}))?', value.strip())
            return tuple(int(v) if v else None for v in m.groups())
        a, b = token(tokens[0]), token(tokens[-1])
        am, bm = a[1] or b[1] or month, b[1] or a[1] or month
        ay, by = a[2], b[2]
        if ay and by:
            pass
        elif ay:
            by = ay + int(bm < am)
        elif by:
            ay = by - int(am > bm)
        else:
            ay = year - int(am > bm and month <= bm)
            by = ay + int(bm < am)
        start, end = date(ay, am, a[0]), date(by, bm, b[0])
        if not 2000 <= start.year <= 2199 or not 2000 <= end.year <= 2199:
            return None
        return (start, end) if 0 <= (end - start).days <= 366 else None
    except (ValueError, TypeError, AttributeError, IndexError):
        return None


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def subtype(c):
    return c.get('subtype') or {'noibo': 'pgsdev', 'doitac': 'ftf', 'truyenthong': 'noibo'}.get(c.get('group'))


def scoped_metrics(snapshot, campaign, trainer_id):
    """Do not turn a shared monthly total into two campaign-specific results."""
    cid = str(campaign['id'])
    if snapshot is None:
        return [], 'Chưa đọc được dữ liệu đúng kỳ chiến dịch.'
    peers = [c for c in snapshot.campaigns if c.get('group') == campaign.get('group') and subtype(c) == subtype(campaign)]
    if campaign.get('group') == 'noibo' and subtype(campaign) == 'workshop':
        if not all(isinstance(snapshot.data.get(prefix + cid), list) for prefix in ('workshopTargetRows:', 'workshopActualRows:')):
            return [], 'Chưa có đủ Target/kết quả riêng của chiến dịch.'
    if len(peers) != 1 and subtype(campaign) in ('pgsdev', 'ftf'):
        return [], 'Dữ liệu đang lưu chung theo tháng; chưa tách được đúng chiến dịch.'
    try:
        trainer = next(t for t in snapshot.trainers if str(t['id']) == str(trainer_id))
        report = snapshot.trainer_report(trainer)
    except (StopIteration, ValueError, TypeError, KeyError):
        return [], 'Chưa xác minh được tiến độ của Trainer trong kỳ chiến dịch.'
    metrics = [m for group in report['groups'].values() for m in group if str(m.get('campaign_id')) == cid]
    if not metrics:
        return [], 'Chưa có bộ chỉ số theo chiến dịch cho hạng mục này.'
    if any(m.get('unavailable') or not finite(m.get('actual')) or not finite(m.get('target')) for m in metrics):
        return metrics, 'Chưa có đủ dữ liệu để kết luận tiến độ.'
    return metrics, ''


def attach_campaign_deadlines(source, snapshot, reports, local):
    """Use all campaign metadata so December plans still remind in January.

    Historical source failure is reported as unknown and does not erase today's KPI.
    """
    today = local.date()
    candidates, seen = [], set()
    for c in snapshot.data.get('campaigns', []):
        if not isinstance(c, dict) or not c.get('id') or c.get('completed') is True:
            continue
        interval = campaign_range(c)
        if not interval or not 0 <= (interval[1] - today).days <= 3 or str(c['id']) in seen:
            continue
        seen.add(str(c['id']))
        candidates.append((c, interval))
    candidates.sort(key=lambda item: (item[1][1], item[1][0], str(item[0]['name'])))
    snapshots = {snapshot.month: snapshot}
    for c, _ in candidates:
        if c['month'] not in snapshots:
            try:
                snapshots[c['month']] = source.snapshot(c['month'])
            except Exception:
                snapshots[c['month']] = None
    for report in reports:
        reminders = []
        for c, (start, end) in candidates:
            metrics, reason = scoped_metrics(snapshots[c['month']], c, report['trainer_id'])
            assigned = [m for m in metrics if finite(m.get('target')) and m['target'] > 0]
            # Known unassigned or fully completed work needs no actionable reminder.
            if not reason and metrics and not assigned:
                continue
            if not reason and assigned and all(finite(m.get('actual')) and m['actual'] >= m['target'] for m in assigned):
                continue
            percentage = None
            if not reason and assigned and all(finite(m.get('actual')) for m in assigned):
                percentage = math.floor(sum(min(100, m['actual'] / m['target'] * 100) for m in assigned) / len(assigned) + .5)
            reminders.append({'campaign_id': str(c['id']), 'name': str(c['name']),
                              'start': start.isoformat(), 'end': end.isoformat(), 'remaining_days': (end - today).days,
                              'pct': percentage, 'reason': reason,
                              'shared_region': next((m.get('shared_region') for m in assigned if m.get('shared_region')), None)})
        report['campaign_deadlines'] = reminders


def format_campaign_deadlines(report):
    reminders = report.get('campaign_deadlines') or []
    if not reminders:
        return []
    lines = ['', '⏰ Chiến dịch cận deadline (≤ 3 ngày)']
    for item in reminders[:12]:
        name = ' '.join(item['name'].split())[:180]
        due = date.fromisoformat(item['end']).strftime('%d/%m/%Y')
        remaining = 'đến hạn hôm nay' if item['remaining_days'] == 0 else f"còn {item['remaining_days']} ngày"
        lines.append(f'• {name}\n  Hạn {due} cuối ngày · {remaining}.')
        progress = f"{item['pct']}%" if item['pct'] is not None else item['reason'] or 'Chưa có đủ Target/kết quả.'
        if item.get('shared_region'):
            progress += f" · Số liệu chung khu vực {item['shared_region']}"
        lines.append('  Tiến độ: ' + progress)
    if len(reminders) > 12:
        lines.append(f"• Còn {len(reminders) - 12} chiến dịch: xem Timeline trên Home.")
    return lines


def aggregate_progress(snapshot, campaign):
    if snapshot is None:
        return None, 'Chưa đọc được dữ liệu kỳ chiến dịch.'
    trainers = snapshot.trainers
    if campaign.get('group') == 'doitac' and subtype(campaign) == 'workshop':
        trainers = list({str(t.get('region')): t for t in trainers}.values())
    buckets = {}; unknown = False
    for trainer in trainers:
        metrics, reason = scoped_metrics(snapshot, campaign, trainer['id'])
        if reason:
            unknown = True
        for m in metrics:
            if not finite(m.get('target')):
                unknown = True
                continue
            if m['target'] == 0:
                continue
            key = (m['label'], m.get('unit'), m.get('channel'))
            a, t = buckets.get(key, (0, 0))
            if not finite(m.get('actual')):
                unknown = True
            else:
                a += m['actual']
            buckets[key] = a, t + m['target']
    if unknown or not buckets:
        return None, 'Chưa có đủ Target/kết quả riêng theo chiến dịch.'
    return math.floor(sum(min(100, a / t * 100) for a, t in buckets.values()) / len(buckets) + .5), ''


def campaign_pace(interval, percentage, local):
    if percentage is None:
        return 'Chưa đủ dữ liệu'
    if not interval:
        return 'Chưa có lịch'
    begin = datetime.combine(interval[0], time.min, local.tzinfo)
    end = datetime.combine(interval[1] + timedelta(days=1), time.min, local.tzinfo)
    expected = max(0, min(100, (local - begin).total_seconds() / (end - begin).total_seconds() * 100))
    if local < begin and percentage == 0:
        return 'Chưa bắt đầu'
    if local >= end and percentage < 100 or percentage < expected - 5:
        return 'Chậm tiến độ'
    return 'Vượt tiến độ' if percentage > expected + 5 else 'Đúng tiến độ'
