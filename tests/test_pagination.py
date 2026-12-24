import unittest
from types import SimpleNamespace

from app.pagination import pages


class PaginationTests(unittest.TestCase):
    def collect(self, responses, pools=('02',)):
        def query(**kw):
            ids, total = responses[kw['xklxdm']][kw['page'] - 1]
            result = dict(rows=[dict(kcrwdm=k) for k in ids])
            if total is not None:
                result['total'] = total
            return result

        return pages(SimpleNamespace(session_id='s'), pools, query, 2, 'kcrwdm')

    def test_inconsistent_pages(self):
        for batches in [
            [('AB', 3), ('B', 3)], [('AB', None), ('B', None)],
            [('AB', 4), ('C', 3)], [('AB', 3), ('', None)],
            [('AB', 1)], [('A', 'invalid')], [('AA', 2)], [([None], 1)],
        ]:
            with self.subTest(batches=batches):
                self.assertLess(self.collect({'02': batches})['code'], 0)

    def test_counts_are_local_to_pool(self):
        result = self.collect({'02': [('AB', '2')], '06': [('BC', None), ('D', 3)]},
                              ['02', '06'])
        self.assertEqual(result['code'], 0)
        self.assertEqual([r['kcrwdm'] for r in result['rows']], list('ABCD'))
