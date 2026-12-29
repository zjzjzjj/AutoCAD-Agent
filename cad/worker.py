"""Bounded child process for plans supplied by a model, stdin/stdout only."""

import json
import sys

from cad.design import Design
from cad.intent import clean, extract, validate
from cad.program import compile_program, rebuild


def resolve(raw, text, previous):
    old = Design.model_validate(previous)
    s = clean(text)
    explicit = extract(s, ["length", "width", "rise", "inset", "deck"], old)
    if set(raw) == {"changes"} and old.kind == "program":
        delta = raw["changes"]
        if not isinstance(delta, dict) or not delta:
            raise ValueError("缺少修改参数")
        explicit.update(extract(s, old.params, old))
        if explicit and set(delta) - explicit.keys():
            raise ValueError("只有用户本轮指定的参数可以改变")
        target = rebuild(old, delta)
    else:
        target = validate(
            compile_program(raw, dict.fromkeys(explicit, "用户输入"), "云端开放式设计")
        )
        if old.kind == "program" and any(
            k in s for k in ["保持", "改为", "提高", "降低", "修改", "增加", "调整"]
        ):
            raise ValueError("参数修改只能返回 changes，必须沿用已有视图与关联")
    for key, value in explicit.items():
        if target.params.get(key) != value or not target.program["measures"].get(key):
            raise ValueError(f"{key} 必须是 {value:g} mm，且必须有实测绑定")
    if not target.stats:
        raise ValueError("请至少绑定一项可独立实测的要求 measures")
    return target


def expand(raw, origins, source, partial):
    return validate(compile_program(raw, origins, source, partial=partial))


if __name__ == "__main__":
    try:
        data = json.load(sys.stdin)
        result = expand(**data) if "partial" in data else resolve(**data)
        sys.stdout.write(result.model_dump_json())
    except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError) as exc:
        sys.stdout.write(
            json.dumps({"error": str(exc)[:900], "issue": getattr(exc, "issue", None)})
        )
