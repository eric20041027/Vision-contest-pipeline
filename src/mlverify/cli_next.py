"""`mlverify next`: which gate is open and the next legal command. Reads, never writes."""

from __future__ import annotations

from typing import Annotated

import typer

from mlverify.cli_common import CmdResult, ConfigsRootOpt, DataRootOpt, JsonOpt, run_command
from mlverify.cli_eval import PluginOpt
from mlverify.core.log import FieldValue
from mlverify.core.paths import DatasetPaths
from mlverify.gates import Item, Report, build_report, load_inputs

GATE_WIDTH = 9


def _item_json(item: Item) -> dict[str, object]:
    return {
        "gate": item.gate,
        "step": item.step,
        "subject": item.subject,
        "command": item.command,
        "why": item.why,
        "then": item.then,
    }


def _human(report: Report) -> list[str]:
    lines = [
        f"dataset {report.dataset} | plan {report.plan or 'none'} | test {report.test or 'none'}"
    ]
    for g in report.gates:
        lines.append(f"gate {g.gate} {g.name:<{GATE_WIDTH}}  {g.state}")
    first = report.next
    if first is None:
        nothing = "nothing to run; a person decides what is held" if report.held else None
        lines.append(f"next: {nothing or 'nothing; every gate is ok'}")
    else:
        lines.append(f"next: {first.command}")
        lines.append(f"      why: {first.why}")
        if first.then is not None:
            lines.append(f"      then: {first.then}")
    lines.extend(f"also: {item.command}" for item in report.also)
    lines.extend(f"held: {h.subject}: {h.why}" for h in report.held)
    return lines


def _fields(report: Report) -> dict[str, FieldValue]:
    first = report.next
    fields: dict[str, FieldValue] = {"dataset": report.dataset}
    if report.plan is not None:
        fields["plan"] = report.plan
    if report.test is not None:
        fields["test"] = report.test
    fields["gate"] = first.gate if first is not None else "done"
    fields["step"] = first.step if first is not None else "done"
    fields["pending"] = len(report.items)
    if report.held:
        fields["held"] = len(report.held)
    if report.unreadable_runs:
        fields["unreadable_runs"] = report.unreadable_runs
    if report.unreadable_profiles:
        fields["unreadable_profiles"] = report.unreadable_profiles
    return fields


def next_cmd(
    dataset: Annotated[str, typer.Option("--dataset", help="evaluation dataset name")],
    test: Annotated[
        str | None,
        typer.Option("--test", help="test dataset (default: the one whose submit.yaml names it)"),
    ] = None,
    plan: Annotated[str | None, typer.Option("--plan", help="split plan id")] = None,
    plugin: PluginOpt = None,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Which gate of the contest is open, and the next legal command. Reads, never writes."""

    def fn() -> CmdResult:
        paths = DatasetPaths.resolve(dataset, data_root=data_root, configs_root=configs_root)
        report = build_report(
            load_inputs(paths, plan_id=plan, test=test, plugins=tuple(plugin or ()))
        )
        payload = {
            "dataset": report.dataset,
            "plan": report.plan,
            "test": report.test,
            "gates": [{"gate": g.gate, "name": g.name, "state": g.state} for g in report.gates],
            "next": _item_json(report.next) if report.next is not None else None,
            "also": [_item_json(i) for i in report.also],
            "pending": len(report.items),
            "held": [{"subject": h.subject, "why": h.why} for h in report.held],
        }
        warn = report.unreadable_runs or report.unreadable_profiles or report.held
        return ("WARN" if warn else "OK"), _fields(report), payload, _human(report)

    context: dict[str, FieldValue] = {"dataset": dataset}
    if plan is not None:
        context["plan"] = plan
    if test is not None:
        context["test"] = test
    run_command("next", json_mode, data_root, fn, context=context)
