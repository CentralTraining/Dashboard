"""One explicitly requested leader-only sample. Never queues or restores KPI jobs."""
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

import requests
from campaign_deadlines import campaign_range, aggregate_progress, campaign_pace
from github_daily import validate_configuration, StateError
from kpi import SupabaseKpiSource, KpiSourceError
from tracker import DingTalkSender, DeliveryError, VIETNAM

TRIGGER = 'automation/ollie/campaign-preview-trigger.json'
COMMIT_MESSAGE = 'Preview Ollie campaign deadline for leader'


def verify_request(environ, now):
    if (environ.get('GITHUB_REPOSITORY') != 'CentralTraining/Dashboard'
            or environ.get('GITHUB_REF') != 'refs/heads/main'
            or environ.get('GITHUB_EVENT_NAME') != 'push'
            or environ.get('GITHUB_RUN_ATTEMPT') != '1'
            or environ.get('GITHUB_WORKFLOW_REF') != 'CentralTraining/Dashboard/.github/workflows/ollie-kpi.yml@refs/heads/main'):
        raise StateError('preview_context_or_rerun_rejected')
    root = Path(environ['GITHUB_WORKSPACE'])
    value = json.loads((root / TRIGGER).read_text())
    if set(value) != {'request_id', 'requested_at', 'vietnam_date', 'mode'} or value['mode'] != 'leader-only':
        raise StateError('preview_request_invalid')
    if not re.fullmatch(r'[a-f0-9]{32}', str(value['request_id'])) or value['vietnam_date'] != now.date().isoformat():
        raise StateError('preview_request_date_invalid')
    requested = datetime.fromisoformat(value['requested_at'].replace('Z', '+00:00'))
    if requested.tzinfo is None or not -120 <= (now - requested).total_seconds() <= 1800:
        raise StateError('preview_request_expired')
    result = requests.get('https://api.github.com/repos/CentralTraining/Dashboard/commits/' + environ['GITHUB_SHA'],
                          headers={'Authorization': 'Bearer ' + environ['GITHUB_TOKEN'], 'Accept': 'application/vnd.github+json'}, timeout=20)
    if not result.ok:
        raise StateError('preview_commit_unverified')
    commit = result.json()
    if commit.get('commit', {}).get('message') != COMMIT_MESSAGE or [f['filename'] for f in commit.get('files', [])] != [TRIGGER]:
        raise StateError('preview_commit_scope_invalid')
    return value


def message(source, snapshot, now, dashboard_url):
    candidates = []
    for c in snapshot.data.get('campaigns', []):
        interval = campaign_range(c)
        if interval and c.get('completed') is not True and 0 <= (interval[1] - now.date()).days <= 3:
            candidates.append((c, interval))
    candidates.sort(key=lambda x: (x[1][1], str(x[0]['name'])))
    snapshots = {snapshot.month: snapshot}; seen = set()
    lines = ['🧪 OLLIE_MT · XEM TRƯỚC NHẮC DEADLINE', 'Phạm vi: toàn miền Trung · ' + now.strftime('%d/%m/%Y'), '']
    for c, interval in candidates:
        if str(c['id']) in seen:
            continue
        seen.add(str(c['id']))
        if c['month'] not in snapshots:
            try:
                snapshots[c['month']] = source.snapshot(c['month'])
            except KpiSourceError:
                snapshots[c['month']] = None
        percentage, reason = aggregate_progress(snapshots[c['month']], c)
        remaining = (interval[1] - now.date()).days
        lines.extend(['• ' + ' '.join(c['name'].split())[:180],
                      'Bắt đầu ' + interval[0].strftime('%d/%m/%Y') + ' → Hạn ' + interval[1].strftime('%d/%m/%Y') + ' cuối ngày',
                      '⏳ ' + ('Đến hạn hôm nay' if remaining == 0 else f'Còn {remaining} ngày'),
                      'Tiến độ tổng vùng: ' + (str(percentage) + '%' if percentage is not None else reason),
                      'Nhận định: ' + campaign_pace(interval, percentage, now), ''])
    if not seen:
        lines.extend(['Hiện không có chiến dịch đến hạn trong 0–3 ngày tới.', ''])
    lines.extend(['Bản KPI hằng ngày sẽ nhắc đúng tiến độ của từng Trainer. Đây là 1 tin xem trước riêng cho anh.', '🔗 Home / Timeline', dashboard_url])
    return '\n'.join(lines)


def send_preview(config, now):
    validate_configuration(config)
    source = SupabaseKpiSource(config['source'])
    snapshot = source.snapshot(now.strftime('%Y-%m'))
    if {t['id'] for t in snapshot.trainers} != set(config['settings']['trainer_recipients']):
        raise KpiSourceError('trainer_mapping_incomplete')
    body = message(source, snapshot, now, 'https://centraltraining.github.io/Test/?timeline=20261206-fold')
    receipt = DingTalkSender(config['credentials'], config['state']).send('dm', config['state']['leader_staff_id'], body)
    if not receipt:
        raise DeliveryError('missing_send_receipt', ambiguous=True)
    return {'mode': 'campaign_deadline_preview', 'leader_private_accepted': 1, 'trainer_sent': 0, 'group_sent': 0,
            'receipt_present': True, 'receipt_sha256': hashlib.sha256(str(receipt).encode()).hexdigest(), 'kpi_ledger_changed': False}


def main():
    try:
        now = datetime.now(VIETNAM)
        verify_request(os.environ, now)
        config = json.loads(os.environ['OLLIE_KPI_CONFIG_JSON'])
        result = send_preview(config, now)
        print(json.dumps(result))
        return 0
    except (StateError, KpiSourceError, DeliveryError) as e:
        print(json.dumps({'mode': 'campaign_deadline_preview', 'accepted': False,
                          'uncertain': isinstance(e, DeliveryError) and e.ambiguous, 'error': str(e)}))
        return 1
    except Exception as e:
        print(json.dumps({'mode': 'campaign_deadline_preview', 'accepted': False, 'error': 'runtime_' + type(e).__name__}))
        return 1


if __name__ == '__main__':
    sys.exit(main())
