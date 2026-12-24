"""网页与后台任务共用的分页和去重逻辑。"""

POOLS = ("02", "06", "07", "08")


def pages(client, pools, query, size, key=None, checkpoint=None):
    rows, seen = [], set()

    def failure(code, message):
        return dict(code=code, message=message, rows=rows, total=len(rows),
                       partial=bool(rows))

    for pool in dict.fromkeys(pools):
        signatures = set()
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
            signature = tuple(str(r.get('kcrwdm') or r.get('kcptdm') or r.get('kcbh') or r)
                              for r in batch)
            if signature in signatures:
                return failure(-502, '收到重复分页，查询已停止')
            signatures.add(signature)
            for row in batch:
                value = row.get(key) if key else None
                if value and value in seen:
                    continue
                if value:
                    seen.add(value)
                rows.append({**row, '_xklxdm': pool})
            if len(batch) < size:
                total = str(result.get('total', ''))
                if total.isdecimal() and int(total) > (page - 1) * size + len(batch):
                    return failure(-502, '返回条数少于已声明的总数')
                break
        else:
            return failure(-502, '超过分页上限，请缩小查询范围')
    return dict(code=0, rows=rows, total=len(rows), session_id=client.session_id)
