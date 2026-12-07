import base64
import copy
from datetime import datetime
import json
import os
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from daily_digest import compact_links, format_deadline_digest, MarkdownMessage
from announcements import parse_announcement
from deadline_scheduler import configure_deadline_policy
from deadline_source import DeadlineSource, import_sources
from kpi import KpiSourceError
from tracker import Tracker, VIETNAM, DingTalkSender
from github_daily import deliver_jobs


def stamp(day, hour=12):
    return datetime(2026, 10, day, hour, tzinfo=VIETNAM).timestamp()


class DeadlineChecks(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.state = {'leader_staff_id': 'leader', 'leader_name': 'CENTRAL - T. Nghĩa',
                      'conversation_id': 'group', 'robot_code': 'bot', 'audience_staff_ids': ['do', 'cam']}
        self.tracker = Tracker(self.db, self.state)
        configure_deadline_policy(self.tracker)

    def tearDown(self): self.db.close()

    def test_next_morning_does_not_wait_for_four_day_window_or_send_same_morning(self):
        for hour in (7, 12):
            self.assertEqual(self.tracker.first_reminder(stamp(30), stamp(12, hour)), stamp(13, 8))

    def test_morning_digest_is_private_and_retires_older_group_jobs(self):
        incoming=SimpleNamespace(sender_staff_id='leader',create_at=None,conversation_type='2',conversation_id='group')
        self.tracker.handle('Thông báo\nMỗi Trainer nộp báo cáo trước 17h ngày 20/10/2026',incoming,'notice',now=stamp(12))
        self.tracker.add_job('old-group','daily','2026-10-13','group','group',stamp(13,8))
        self.tracker.prepare_jobs(stamp(13,8))
        jobs=self.tracker.next_jobs(stamp(13,8))
        private=[j for j in jobs if j[3]=='dm']
        self.assertEqual({j[4] for j in private},{'do','cam','leader'})
        self.assertTrue(all(self.tracker.job_content(j,stamp(13,8)) is None for j in jobs if j[3]=='group'))
        self.assertNotIn('gửi nhóm',self.tracker.handle('bật nhắc việc',incoming,'enable',now=stamp(12)))

    def test_rotating_wish_is_stable_today_and_different_tomorrow(self):
        tasks = [(1, 'Nộp báo cáo', stamp(20), ['do'])]
        first = format_deadline_digest('ĐẶNG ANH ĐÔ', tasks, stamp(12))
        self.assertIsInstance(first, MarkdownMessage)
        self.assertIn('Xin chào Đô!', first)
        self.assertEqual(first, format_deadline_digest('ĐẶNG ANH ĐÔ', tasks, stamp(12, 8)))
        self.assertNotEqual(first.splitlines()[1], format_deadline_digest('Đô', tasks, stamp(13)).splitlines()[1])

    def test_complete_zoom_destination_id_and_passcode_survive_short_link(self):
        url = 'https://zoom.us/j/123?pwd=secret%2Btoken.1&source=team'
        text = compact_links(f'Họp Trainer\nLink Zoom: [{url}]({url})\nID cuộc họp: 123 456\nMật mã: 001901')
        self.assertEqual(text.count(url), 1)
        self.assertIn(f'**[Link]({url})**', text)
        self.assertIn('ID cuộc họp: 123 456', text)
        self.assertIn('Mật mã: 001901', text)

    def test_two_deadlines_share_one_daily_message_per_person_and_keep_scope(self):
        incoming = SimpleNamespace(sender_staff_id='leader', original_text='Synthetic notice')
        for event, content, due, recipients in (
            ('late', 'Nộp 2 video', stamp(20, 17), ['do', 'cam', 'leader']),
            ('early', 'Điền báo cáo', stamp(20, 9), ['do', 'cam', 'leader']),
            ('private', 'Việc chỉ giao Cảm', stamp(21, 17), ['cam', 'leader']),
        ):
            self.tracker.save_task(content, due, incoming, event, stamp(12), recipients)
        now = stamp(13, 8)
        self.tracker.prepare_jobs(now)
        self.tracker.prepare_jobs(now)
        jobs = self.tracker.next_jobs(now)
        self.assertEqual(len(jobs), 3, 'one outbox entry per day/person, not per task')
        self.assertTrue(all(job[3] == 'dm' for job in jobs))
        messages = {job[4]: self.tracker.job_content(job, now) for job in jobs}
        self.assertIn('1. Điền báo cáo', messages['do'])
        self.assertIn('2. Nộp 2 video', messages['do'])
        self.assertLess(messages['do'].index('Điền báo cáo'), messages['do'].index('Nộp 2 video'))
        self.assertNotIn('Việc chỉ giao Cảm', messages['do'])
        self.assertIn('3. Việc chỉ giao Cảm', messages['cam'])
        self.assertEqual(messages['leader'].count('Điền báo cáo'), 1)
        sender = Mock()
        sender.send.return_value = 'synthetic-receipt'
        self.assertEqual(deliver_jobs(self.tracker, sender, Mock(), now)['accepted'], 3)
        self.assertEqual(deliver_jobs(self.tracker, sender, Mock(), now)['accepted'], 0)
        self.assertEqual(sender.send.call_count, 3)

    def test_repeated_notice_with_same_links_appears_once_in_private_digest(self):
        form = 'https://example.invalid/form?id=training'
        guide = 'https://example.invalid/guide'
        due = stamp(20, 15)
        original = f'Cập nhật chương trình\n{form}\n{guide}\nLưu ý: Nộp 2 mục'
        copy = f'📌 **Cập nhật   chương trình**\n[Link 1]({form})\n[Link 2]({guide})\nLưu ý: Nộp 2 mục'
        incoming = SimpleNamespace(sender_staff_id='leader', original_text='Synthetic notice')
        recipients = ['do', 'cam', 'leader']
        self.tracker.save_task(original, due, incoming, 'notice-first', stamp(12, 10), recipients)
        self.tracker.save_task(copy, due, incoming, 'notice-copy', stamp(12, 11), recipients)
        self.tracker.save_task('Nộp báo cáo tuần', stamp(20, 17), incoming, 'notice-other', stamp(12, 12), recipients)

        now = stamp(13, 8)
        self.tracker.prepare_jobs(now)
        jobs = self.tracker.next_jobs(now)
        self.assertEqual(len(jobs), len(recipients))
        for job in jobs:
            self.assertEqual(job[3], 'dm')
            message = self.tracker.job_content(job, now)
            self.assertEqual(message.count('Cập nhật chương trình'), 1)
            self.assertEqual(message.count(form), 1)
            self.assertEqual(message.count(guide), 1)
            self.assertIn('2. Nộp báo cáo tuần', message)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM tasks').fetchone()[0], 3)

    def test_same_title_keeps_different_deadlines_links_and_notes(self):
        form = 'https://example.invalid/form?id=first'
        other_form = 'https://example.invalid/form?id=second'
        content = 'Điền biểu mẫu'
        first = f'{content}\n{form}\nLưu ý: Mã Ab1'
        tasks = [
            (1, first, stamp(20, 15), ['do']),
            (2, f'{content}\n{other_form}\nLưu ý: Mã Ab1', stamp(20, 15), ['do']),
            (3, f'{content}\n{form}\nLưu ý: Mã ab1', stamp(20, 15), ['do']),
            (4, first, stamp(20, 16), ['do']),
        ]
        message = format_deadline_digest('Trainer', tasks, stamp(13, 8))
        self.assertEqual(message.count(content), 4)
        self.assertIn(other_form, message)
        self.assertIn('Mã ab1', message)
        self.assertIn('16:00 · 20/10/2026', message)

    def test_digest_keeps_work_notes_deadline_and_complete_form_link(self):
        url = 'https://example.test/forms/report?entry=2&token=abc%2B123#section'
        content = ('📢 THÔNG BÁO\nDear anh em Trainer,\n'
                   'Nội dung công việc: Mỗi Trainer nộp 2 video A7 Pro\n'
                   'Deadline: 20/10/2026 17:00\n'
                   'Lưu ý:\n- Giữ tên file theo mẫu\n- Không sửa số liệu\n'
                   f'Link điền: [{url}]({url})\nCảm ơn mọi người!')
        text = format_deadline_digest('Đô', [(1, content, stamp(20, 17), ['do'])], stamp(13, 8))
        self.assertIn('1. Mỗi Trainer nộp 2 video A7 Pro', text)
        self.assertIn('⏰ Hạn: 17:00 · 20/10/2026', text)
        self.assertIn('📝 Lưu ý: Giữ tên file theo mẫu; Không sửa số liệu', text)
        self.assertEqual(text.count(url), 1)
        self.assertIn(f'**[Link]({url})**', text)
        for boilerplate in ('Dear anh em', 'THÔNG BÁO', 'Cảm ơn mọi người', 'Deadline:'):
            self.assertNotIn(boilerplate, text)

    def test_inline_form_instructions_and_multiple_destinations_are_preserved(self):
        first = 'https://example.test/form_(team)?entry=2&token=abc%2B123'
        second = 'https://example.test/guide?file=12#page-3'
        content, due = parse_announcement(
            f'THÔNG BÁO\nĐiền [báo cáo ngày]({first}) và nộp 2 ảnh\n'
            f'Tài liệu: {second}\nHạn cuối: 20/10/2026 17:00', stamp(12))
        text = format_deadline_digest('Đô', [(1, content, due, ['do'])], stamp(13, 8))
        self.assertIn('Điền báo cáo ngày và nộp 2 ảnh', text)
        self.assertEqual(text.count(first), 1)
        self.assertEqual(text.count(second), 1)

    def test_meeting_codes_and_all_requirements_are_not_cut_by_compaction(self):
        url = 'https://example.zoom.us/j/12345678901?pwd=' + 'a' * 900
        requirements = '; '.join(f'Yêu cầu {i}: nộp {i} ảnh' for i in range(1, 12))
        content = f'Họp Trainer — A7 Pro, Buds3s\n{requirements}\nID cuộc họp: 123 4567 8901\nMật mã: 000019\nLink Zoom: {url}'
        text = format_deadline_digest('Đô', [(1, content, stamp(20, 14), ['do'])], stamp(13, 8))
        self.assertIn(requirements, text)
        self.assertIn('ID cuộc họp: 123 4567 8901', text)
        self.assertIn('Mật mã: 000019', text)
        self.assertEqual(text.count(url), 1)

    def test_notice_has_original_and_durable_completion_event(self):
        incoming = SimpleNamespace(sender_staff_id='leader', sender_nick='Nghĩa', create_at=None,
                                   original_text='Original notice', at_users=[], chatbot_user_id='bot')
        self.tracker.handle('THÔNG BÁO TRIỂN KHAI\n- Mỗi Trainer nộp 2 video\nDeadline: 20/10/2026', incoming, 'create', now=stamp(12))
        self.assertEqual(self.db.execute('SELECT first_reminder_at FROM tasks').fetchone()[0], stamp(13,8))
        event=json.loads(self.db.execute('SELECT payload FROM task_events').fetchone()[0])
        self.assertEqual(event['original'], 'Original notice')
        self.tracker.complete_task(1, 'do', 'complete-do', stamp(13))
        event=json.loads(self.db.execute("SELECT payload FROM task_events WHERE event_id='complete-do'").fetchone()[0])
        self.assertIn('do',event['done'])
        self.assertNotIn('cam',event['done'])

    def test_dashboard_assignment_completion_and_edit_are_idempotent(self):
        task={'id':'abc','content':'Nộp 2 video','created_at':'2026-10-12T07:00:00+07:00',
              'deadline':'2026-10-20T17:00:00+07:00','trainer_ids':['a','b']}
        records=[{'key':'ollieTask:abc','value':task}]
        done={'ollieDone:abc:a':{'done':True}}
        source=SimpleNamespace(events=lambda:[],dashboard_tasks=lambda:(records,done))
        mapping={'a':{'target':'do'},'b':{'target':'cam'}}
        for _ in range(2): import_sources(self.tracker,source,mapping,{'a':'Đô','b':'Cảm'},stamp(13))
        self.assertEqual(self.db.execute('SELECT count(*) FROM tasks').fetchone()[0],1)
        self.assertEqual(self.tracker.pending_tasks('do'),[])
        self.assertEqual(len(self.tracker.pending_tasks('cam')),1)
        task['cancelled']=True
        import_sources(self.tracker,source,mapping,{},stamp(14))
        self.assertEqual(self.tracker.pending_tasks(),[])

    def test_missing_dashboard_deadline_is_not_invented(self):
        value={'id':'abc','content':'Nộp báo cáo','trainer_ids':['a'],'created_at':'2026-10-12T07:00:00+07:00'}
        source=SimpleNamespace(events=lambda:[],dashboard_tasks=lambda:([{'key':'ollieTask:abc','value':value}],{}))
        with self.assertRaisesRegex(KpiSourceError,'missing_deadline'):
            import_sources(self.tracker,source,{'a':{'target':'do'}},{},stamp(13))
        self.assertEqual(self.db.execute('SELECT count(*) FROM tasks').fetchone()[0],0)

    def test_leader_pause_is_persisted_without_changing_assignments(self):
        event={'event_id':'pause','operation':'settings','author':'leader','recorded_at':stamp(12),'enabled':False}
        source=SimpleNamespace(events=lambda:[event],dashboard_tasks=lambda:([],{}))
        import_sources(self.tracker,source,{}, {},stamp(13))
        self.assertFalse(self.tracker.settings()['enabled'])
        event={**event,'event_id':'resume','enabled':True}
        import_sources(self.tracker,source,{}, {},stamp(14))
        self.assertTrue(self.tracker.settings()['enabled'])

    def test_delivery_drains_more_than_twenty_destinations_once(self):
        for i in range(30):
            self.db.execute('INSERT INTO alerts (source_event,content,staff_id,due_at) VALUES (?,?,?,?)',
                            (str(i),'Content','do',1))
            self.tracker.add_job(str(i),'alert',str(i+1),'dm','do',1)
        self.db.commit()
        sender=Mock();sender.send.return_value='receipt';store=Mock()
        self.assertEqual(deliver_jobs(self.tracker,sender,store,stamp(13))['accepted'],30)
        self.assertEqual(deliver_jobs(self.tracker,sender,store,stamp(13))['accepted'],0)
        self.assertEqual(sender.send.call_count,30)


class NoticeCryptoChecks(unittest.TestCase):
    def test_private_original_round_trip_and_tampering_or_wrong_group_rejected(self):
        key=base64.b64encode(os.urandom(32)).decode()
        config={'url':'https://example.supabase.co','table':'kv_store','anon_key':'public'}
        source=DeadlineSource(config,key,'group')
        event={'event_id':'one','original':'Private Zoom password 000001'}
        sealed=source.seal(event)
        self.assertNotIn('000001',json.dumps(sealed))
        self.assertEqual(source.open(sealed),event)
        with self.assertRaisesRegex(KpiSourceError,'integrity'):
            DeadlineSource(config,key,'other-group').open(sealed)
        bad=copy.deepcopy(sealed);bad['sealed']=bad['sealed'][:-10]+'AAAAAAAAAA'
        with self.assertRaisesRegex(KpiSourceError,'integrity'): source.open(bad)


if __name__ == '__main__': unittest.main()

