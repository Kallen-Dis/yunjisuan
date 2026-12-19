import json
from pathlib import Path
from uuid import uuid4

from .data import unique_fields


class Trace:
    def __init__(self):
        self.run_id = uuid4().hex[:12]
        self.records = []
        self.index = {}

    def add(self, kind, payload, refs=(), record_id=None):
        record_id = record_id or f"r{len(self.records) + 1:04d}"
        refs = list(dict.fromkeys(refs))
        if record_id in self.index:
            prior = self.index[record_id]
            if (prior["kind"], prior["data"], prior["refs"]) != (kind, payload, refs):
                raise ValueError(f"已有不同内容的证据 ID：{record_id}")
            return record_id
        for ref in refs:
            if ref not in self.index:
                raise ValueError(f"证据引用不存在：{ref}")
        record = {
            "seq": len(self.records) + 1,
            "id": record_id,
            "kind": kind,
            "data": payload,
            "refs": refs,
        }
        self.records.append(record)
        self.index[record_id] = record
        return record_id

    def walk(self, record_id):
        return walk_records(self.index, record_id)

    def write(self, directory):
        folder = Path(directory) / self.run_id
        folder.mkdir(parents=True, exist_ok=False)
        path = folder / "trace.jsonl"
        with path.open("w", encoding="utf-8") as stream:
            for record in self.records:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        return path


def walk_records(index, record_id):
    stack = [record_id]
    seen = set()
    result = []
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        record = index[current]
        result.append(record)
        stack.extend(reversed(record["refs"]))
    return result


def read_trace(path):
    with Path(path).open(encoding="utf-8-sig") as stream:
        records = {}
        for seq, line in enumerate(stream, 1):
            row = json.loads(line, object_pairs_hook=unique_fields)
            rid = row["id"]
            if rid in records or row["seq"] != seq or any(ref not in records for ref in row["refs"]):
                raise ValueError(f"第 {seq} 行记录编号重复、顺序错误或引用无效：{rid}")
            records[rid] = row
        return records
