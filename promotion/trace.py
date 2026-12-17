import json
from pathlib import Path
from uuid import uuid4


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
        return {row["id"]: row for row in map(json.loads, stream)}
