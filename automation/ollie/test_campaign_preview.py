import copy
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from campaign_preview import verify_request, send_preview, TRIGGER, COMMIT_MESSAGE
from github_daily import StateError
from kpi import KpiSnapshot
from test_kpi import fixture, rows
from tracker import VIETNAM, DeliveryError


class PreviewChecks(unittest.TestCase):
    def test_one_message_only_to_configured_leader_and_receipt_required(self):
        config={'source':{'url':'https://example.supabase.co','table':'kv_store','anon_key':'fake'},
                'settings':{'trainer_recipients':{'a':{'channel':'dm','target':'A'},'b':{'channel':'dm','target':'B'}},'hour':8,'minute':0,'timezone':'Asia/Ho_Chi_Minh'},
                'state':{'leader_staff_id':'LEADER','conversation_id':'GROUP','robot_code':'BOT'},'credentials':{'appKey':'BOT','appSecret':'FAKE'}}
        data=fixture();next(c for c in data['campaigns'] if c['id']=='nb')['name']='Video (1-15/10)';data['mediaTargets:nb']['a']=10
        snap=KpiSnapshot(rows(data),'2026-10')
        with patch('campaign_preview.SupabaseKpiSource.snapshot',return_value=snap),patch('campaign_preview.DingTalkSender.send',return_value='RECEIPT') as sender:
            result=send_preview(config,datetime(2026,10,12,12,tzinfo=VIETNAM))
            sender.assert_called_once();self.assertEqual(sender.call_args.args[:2],('dm','LEADER'));self.assertIn('Còn 3 ngày',sender.call_args.args[2]);self.assertEqual(result['leader_private_accepted'],1);self.assertEqual(result['trainer_sent'],0);self.assertEqual(result['group_sent'],0)
        with patch('campaign_preview.SupabaseKpiSource.snapshot',return_value=snap),patch('campaign_preview.DingTalkSender.send',return_value=None):
            with self.assertRaises(DeliveryError):send_preview(config,datetime(2026,10,12,12,tzinfo=VIETNAM))

    def test_preview_trigger_guard_blocks_reruns_and_modified_code_commits(self):
        now=datetime(2026,12,6,12,tzinfo=VIETNAM)
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/TRIGGER;path.parent.mkdir(parents=True);path.write_text(json.dumps({'request_id':'a'*32,'requested_at':now.isoformat(),'vietnam_date':'2026-12-06','mode':'leader-only'}))
            env={'GITHUB_REPOSITORY':'CentralTraining/Dashboard','GITHUB_REF':'refs/heads/main','GITHUB_EVENT_NAME':'push','GITHUB_RUN_ATTEMPT':'1','GITHUB_WORKFLOW_REF':'CentralTraining/Dashboard/.github/workflows/ollie-kpi.yml@refs/heads/main','GITHUB_WORKSPACE':temp,'GITHUB_SHA':'fake','GITHUB_TOKEN':'fake'}
            response=Mock(ok=True);response.json.return_value={'commit':{'message':COMMIT_MESSAGE},'files':[{'filename':TRIGGER}]}
            with patch('campaign_preview.requests.get',return_value=response):self.assertEqual(verify_request(env,now)['mode'],'leader-only')
            with patch('campaign_preview.requests.get') as network:
                with self.assertRaisesRegex(StateError,'rerun'):verify_request({**env,'GITHUB_RUN_ATTEMPT':'2'},now)
                network.assert_not_called()
            response.json.return_value['files'].append({'filename':'automation/ollie/kpi.py'})
            with patch('campaign_preview.requests.get',return_value=response):
                with self.assertRaisesRegex(StateError,'scope'):verify_request(env,now)


if __name__=='__main__':unittest.main()
