"""网页与后台任务共用的分页和去重逻辑。"""

POOLS = ("02", "06", "07", "08")


def pages(client, pools, query, size, key=None, checkpoint=None):
    rows, seen = [], set()

    def failure(code, message):
        return dict(code=code, message=message, rows=rows, total=len(rows),
                       partial=bool(rows))

    for pool in dict.fromkeys(pools):
        # 同一教学班可同时出现在不同课程池。先分池校验，再全局去重。
        pool_ids = set()
        expected = None
        for page in range(1, 101):
            if checkpoint:
                checkpoint()
            result = query(xklxdm=pool, page=page, rows=size)
            if not isinstance(result, dict):
                return failure(-502, '分页响应异常')
            code = result.get('code', 0)
            if type(code) is not int:
                return failure(-502, '分页响应码异常')
            if code < 0 or code == 429:
                return failure(-429 if code == 429 else code, result.get('message') or '查询失败')
            if result.get('partial'):
                return failure(-502, '上游查询结果不完整')
            batch = result.get('rows')
            if not isinstance(batch, list) or not all(isinstance(r, dict) for r in batch):
                return failure(-502, '分页数据缺失')
            if 'total' in result:
                raw = str(result['total']).strip()
                if not raw.isdecimal() or len(raw) > 18:
                    return failure(-502, '分页总数异常')
                if expected is not None and expected != int(raw):
                    return failure(-502, '查询过程中课程总数发生变化')
                expected = int(raw)
            if len(batch) > size:
                return failure(-502, '分页数据超过请求条数')
            for row in batch:
                value = row.get(key or 'kcrwdm')
                if type(value) not in (str, int) or not str(value).strip():
                    return failure(-502, '分页数据缺少有效课程编号')
                identity = str(value).strip()
                if identity in pool_ids:
                    return failure(-502, '同一课程池返回重复记录')
                pool_ids.add(identity)
                if key and identity in seen:
                    continue
                seen.add(identity)
                rows.append({**row, '_xklxdm': pool})
            if expected is not None:
                if len(pool_ids) > expected:
                    return failure(-502, '返回条数超过已声明的总数')
                if len(pool_ids) == expected:
                    break
                if len(batch) < size:
                    return failure(-502, '返回条数少于已声明的总数')
            elif len(batch) < size:
                break
        else:
            return failure(-502, '超过分页上限，请缩小查询范围')
    return dict(code=0, rows=rows, total=len(rows), session_id=client.session_id)
