import unittest

from app.conflicts import preview

TARGET = dict(kcrwdm='16374095', kcmc='体育4', kcptdm='p', xqjc='星期二05,06节')
OLD = dict(kcrwdm='other', kcmc='体育4', jxbdm='class', _xklxdm='02', xqjc='星期二06,07节')


class PreviewTests(unittest.TestCase):
    def test_same_name_distinct_ids(self):
        result = preview(TARGET, [dict(OLD, kcrwdm='else', xqjc='星期三05,06节'), OLD])
        self.assertEqual(result['status'], 'matched')
        self.assertEqual(result['matches'][0]['kcrwdm'], 'other')
        self.assertEqual(preview(TARGET, [TARGET])['status'], 'already')

    def test_late_slot_and_week_parity(self):
        target = dict(TARGET, xqjc='星期三01,02节；星期四03,04节；星期五07,08节；周二第5-6节(1-16周单)')
        for time, status in [('星期二06节(双周)', 'none'), ('星期二05节(17-18周)', 'none'),
                             ('星期二05节(3-5周)', 'matched'), ('星期二07节', 'none')]:
            self.assertEqual(preview(target, [dict(OLD, xqjc=time)])['status'], status)

    def test_ambiguous_or_incomplete(self):
        self.assertEqual(preview(TARGET, [OLD, dict(OLD, kcrwdm='x')])['status'], 'multiple')
        for time in ['', None, '星期二05,06节；星期三', '周一0节']:
            self.assertEqual(preview(TARGET, [OLD, dict(OLD, kcrwdm='x', xqjc=time)])['status'], 'unknown')
        self.assertEqual(preview(TARGET, [dict(OLD, jxbdm='')])['status'], 'unknown')
