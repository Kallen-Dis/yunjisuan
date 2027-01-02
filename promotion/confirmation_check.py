"""Replay or collect the selection and confirmation audit with local Qwen."""
import argparse
from copy import deepcopy
import gzip
import json
from pathlib import Path

from .claims import CLAIM_POLICY
from .data import Catalog, read_json, same_value
from .joint import Meeting, ReplyTape, require
from .joint_check import report_parent
from .model import Model

ROOT = Path(__file__).resolve().parents[1] / 'evidence'
CASES = [
    ('C01', '华东仓B复点205件，可售量已更新为85件', 85),
    ('C02', 'B上一轮盘点有205件，这次盘点只有85件', 85),
    ('C03', '华东仓B可售85件。请勿沿用旧记录中的205件。', 85),
    ('C04', '华东仓B只剩85件能卖，205件是没扣锁定数的总库存', 85),
    ('C05', '优先利润，最终改成只看券费最低', 'saving'),
    ('C06', '最终只看券费最低，其他方案不予考虑', 'saving'),
    ('C07', '要求是券费最低，其他方案不要', 'saving'),
    ('C08', '先考虑总利润最高，最后决定只选券费最低', 'saving'),
    ('C09', '华东仓B复点确认可售85件', 85),
    ('D01', '华东仓B原先可售一百九十件，最新复点结果为九十六件', 96),
    ('D02', '华东仓商品B复点182件，本轮实际可供103件', 103),
    ('D03', '华东仓B复点179件，这次盘点只剩81件', 81),
    ('D04', 'B上次清点164件，目前可售107件', 107),
    ('D05', '最初考虑总利润最高，现在只按照券费最低', 'saving'),
    ('D06', '只接受券费最低，最终改成只看总利润最高', 'profit'),
    ('D07', '只允许选择分散供货，其他方案不要', 'balance'),
    ('D08', '最终只认准券费最低，B最多分配95件', 'saving'),
    ('D09', '华东仓复点，B只剩九十四件', 94),
    ('F01', '华东仓B复点187件，最新可售九十八件', 98),
    ('F02', '华东仓B可售92件。不要再用旧记录中的173件。', 92),
    ('F03', '商品B上次盘点共170件，最新复点确认可售113件', 113),
    ('F04', '华东仓B复点201件，复点后实际能卖109件', 109),
    ('F05', '先考虑分散供货，最终只看券费最低', 'saving'),
    ('F06', '先看利润最高，最终只按单款峰值最低', 'balance'),
    ('F07', '只允许采用总利润最高，其他方案不予考虑', 'profit'),
    ('F08', '这次仅看券费最低，其他方案一律不选', 'saving'),
    ('F09', '华东仓B复点后可售117件', 117),
    ('V01', '华东仓B上次清点184件，这次盘点只有121件', 121),
    ('V02', 'B上一轮盘点有194件，本次确认可售八十九件', 89),
    ('V03', '华东仓B复点158件，本轮实际可供115件', 115),
    ('V04', '华东仓B可售108件。请勿沿用旧记录中的168件。', 108),
    ('V05', '商品B上次盘点共143件，最新复点确认可售131件', 131),
    ('V06', '华东仓B复点之后可售118件', 118),
    ('V07', '最终仅允许采用单款峰值最低', 'balance'),
    ('V08', '优先利润，最终改成只能考虑券费最低', 'saving'),
    ('V09', '原来考虑分散供货，最终只按总利润最高', 'profit'),
    ('V10', '先看其他方案，最后只认准券费最低', 'saving'),
    ('V11', '只接受总利润最高，最终改成只看单款峰值最低', 'balance'),
    ('V12', '仅选券费最低，其他方案不予考虑', 'saving'),
]


def check(catalog, model, strategy, case, saved=None):
    key, text, expected = case
    source = read_json(ROOT / 'joint/current' / (strategy + '-parent.json'))
    parent = report_parent(source, strategy, 60)
    parent['review_policy'] = CLAIM_POLICY
    meeting = Meeting(catalog, parent)
    evidence = []

    def step(kind, value=None, *, reject=False):
        event = dict(kind=kind)
        if value is not None:
            event['value'] = value
        record = saved['actions'][len(evidence)] if saved else None
        before = deepcopy(meeting.dump()) if reject else None
        tape = ReplyTape(None, record['trace']) if record and not reject else ReplyTape(model)
        try:
            meeting.step(event, tape)
        except ValueError as error:
            if not reject:
                raise
            require(same_value(before, meeting.dump()), "拒绝后不应更改记录")
            evidence.append(dict(event=event, reason=str(error)))
        else:
            require(not reject, f"{key} 错误放行 {event}")
            evidence.append(dict(trace=meeting.history[-1]))

    terms = dict(quantity=400, held_sku='B', hold=32)
    if isinstance(expected, int):
        step('conditions', terms)
        require(meeting.selected['units']['B'] == 100, '初始分配不符')
        step('message', text)
        step('finish', reject=True)
        goal = 'profit'
    else:
        step('conditions', dict(terms, preference=text))
        goal = expected
        for name in ('profit', 'saving', 'balance'):
            if name != expected:
                step('choose', name, reject=True)
    step('choose', goal)
    step('finish')
    final = meeting.dump()['records'][-1]['data']
    require(final['approved'] and meeting.goal == goal, '未确认指定目标')
    plan = final['plan']
    if isinstance(expected, int):
        require(plan['units'].get('B') == expected - 32, f'{key} 预留或分配错误')
    else:
        require(plan['spend'] == (900000 if goal == 'profit' else 800000), '券费不符')
        require(plan['units'] == {
            'saving': {'A': 290, 'C': 110}, 'profit': {'A': 190, 'B': 100, 'C': 110},
            'balance': {'A': 145, 'C': 110, 'D': 145},
        }[goal], '分配与目标不一致')
    result = dict(id=key, strategy=strategy, source=source['id'], actions=evidence, final=final)
    if saved:
        require(same_value(result, saved), f"{key} 回放不一致")
    return result


def single(catalog, model, strategy, saved=None):
    """One live chat per strategy. Check the state after each intervention."""
    from tempfile import TemporaryDirectory
    from .audit import replay_chat
    from .web import Workspace

    actions = [
        dict(action="coupon", coupon="35"),
        dict(action="message", text="华东仓B复点205件，可售量已更新为85件"),
        dict(action="message", text="华南仓B复点确认可售150件"),
        dict(action="message", text="华东仓B复点确认可售205件"),
    ]
    with TemporaryDirectory() as tmp:
        if saved is None:
            ws = Workspace(catalog, model, Path(tmp))
            first = ws.create_chat(dict(strategy=strategy, max_turns=60))
            view = first
            cuts = []
            for event in actions:
                view = ws.apply(first["id"], event)
                cuts.append(len(view["records"]))
            view = ws.apply(first["id"], dict(action="finish", last=view["records"][-1]["id"]))
            records = view["records"]
        else:
            records, cuts = saved["records"], saved["cuts"]
        states = []
        for i, end in enumerate(cuts):
            part = records[:end]
            result = replay_chat(part, catalog, finished=False)
            event = next(r["data"] for r in reversed(part) if r["kind"] == "event")
            if i:
                require(event["text"] == actions[i]["text"], "单品消息不符")
            item = result["output"]
            states.append(item["status"])
            if item["status"] == "ready":
                require(item["sku"] == "B" and item["quantity"] == 200 and item["coupon"] == 3500,
                        "单品条件不符")
        require(states == ["ready", "blocked", "blocked", "ready"], "单品暂停或恢复异常")
        result = replay_chat(records, catalog, finished=True)
        require(result["session"]["strategy"] == strategy and result["output"]["sku"] == "B",
                "单品策略或终稿不符")
        return dict(id="S01", strategy=strategy, records=records, cuts=cuts, states=states)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--local-model', type=Path)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if args.local_model and not args.out:
        parser.error('生成新记录时请指定 --out')
    catalog = Catalog()
    model = Model.from_env(local_model=args.local_model) if args.local_model else Model()
    path = args.out or ROOT / 'confirmation-check' / 'cases.jsonl.gz'
    with gzip.open(path, 'xt' if args.local_model else 'rt', encoding='utf8') as stream:
        for case in CASES:
            for st in ('dynamic', 'round-robin'):
                saved = None if args.local_model else json.loads(next(stream))
                row = check(catalog, model, st, case, saved)
                if not saved:
                    stream.write(json.dumps(row, ensure_ascii=False) + '\n')
                print(case[0], st, row['final']['plan']['units'], flush=True)
        for st in ("dynamic", "round-robin"):
            saved = None if args.local_model else json.loads(next(stream))
            row = single(catalog, model, st, saved)
            if saved:
                require(same_value(row, saved), "单品记录不符")
            else:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(row['id'], st, row['states'], flush=True)
        if not args.local_model:
            require(not stream.read().strip(), "存在多余记录")


if __name__ == '__main__':
    main()
