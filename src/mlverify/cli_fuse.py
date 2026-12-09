"""``mlverify fuse``: fusion-layer commands. Every command ends with a VERDICT line."""

from __future__ import annotations

from typing import Annotated

import typer
from pydantic import ValidationError

from mlverify.cli_common import (
    CmdResult,
    ConfigsRootOpt,
    DataRootOpt,
    JsonOpt,
    parse_csv,
    parse_opts,
    replaced_report,
    run_command,
)
from mlverify.core.errors import ValidationFailed
from mlverify.core.log import FieldValue, Status
from mlverify.core.paths import DatasetPaths, validate_new_name
from mlverify.core.time import stamp
from mlverify.data.dataset import Dataset
from mlverify.data.split import load_plan
from mlverify.fuse.ablate import AblateSpec, ablate_recipe
from mlverify.fuse.build import BuildSpec, build_run, default_run_id
from mlverify.fuse.fusers import get_fuser, require_payload, resolve_params
from mlverify.fuse.members import check_members, check_plan, parse_member
from mlverify.fuse.recipes import save_recipe
from mlverify.fuse.schema import Recipe
from mlverify.measure.plugins import load_plugins

fuse_app = typer.Typer(no_args_is_help=True, help="fusion commands")

DatasetOpt = Annotated[str, typer.Option("--dataset", help="dataset name")]
RecipeOpt = Annotated[str, typer.Option("--recipe", help="recipe id")]
PluginOpt = Annotated[
    list[str] | None,
    typer.Option("--plugin", help="python module to import (registers fusers / metrics)"),
]


@fuse_app.command("recipe")
def recipe_cmd(
    dataset: DatasetOpt,
    recipe_id: Annotated[str, typer.Option("--id", help="recipe id (path-safe)")],
    plan: Annotated[str, typer.Option("--plan", help="plan every member was ingested under")],
    method: Annotated[str, typer.Option("--method", help="registered fuser name")],
    member: Annotated[
        list[str], typer.Option("--member", help="RUN[:WEIGHT], repeatable; order is kept")
    ],
    params: Annotated[
        list[str] | None, typer.Option("--params", help="fuser param key=value (repeatable)")
    ] = None,
    notes: Annotated[str, typer.Option("--notes")] = "",
    plugin: PluginOpt = None,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Write a fusion recipe (git) after checking every member against the dataset and plan."""

    def fn() -> CmdResult:
        load_plugins(plugin)
        paths = DatasetPaths.resolve(dataset, data_root=data_root, configs_root=configs_root)
        ds = Dataset.load(dataset, data_root=data_root, configs_root=configs_root)
        check_plan(load_plan(paths, plan), ds)
        fuser = get_fuser(method)
        require_payload(fuser, ds.card.task)
        effective = resolve_params(fuser, parse_opts(params, "--params"))
        members = [parse_member(item) for item in member]
        validate_new_name(recipe_id)  # the command only writes a new recipe
        try:
            recipe = Recipe(
                recipe_id=recipe_id,
                dataset=dataset,
                plan_id=plan,
                method=method,
                params=effective,
                members=members,
                notes=notes,
                created_at=stamp(),
            )
        except ValidationError as e:
            raise ValidationFailed(str(e), location="mlverify fuse recipe") from e
        check_members(recipe.members, data_root=paths.data_root, dataset=ds, plan_id=plan)
        path = save_recipe(paths, recipe)
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "recipe": recipe_id,
            "method": method,
            "members": len(members),
            "path": str(path),
        }
        payload = {"recipe": recipe.model_dump(mode="json"), "path": str(path)}
        return "OK", fields, payload, [f"wrote recipe {recipe_id} -> {path}"]

    run_command(
        "fuse.recipe",
        json_mode,
        data_root,
        fn,
        context={"dataset": dataset, "recipe": recipe_id, "plan": plan},
    )


@fuse_app.command("build")
def build_cmd(
    dataset: DatasetOpt,
    recipe_id: RecipeOpt,
    run: Annotated[str | None, typer.Option("--run", help="run id; default fuse-<recipe>")] = None,
    subsets: Annotated[
        str | None,
        typer.Option("--subsets", help="comma-separated; default: subsets every member has"),
    ] = None,
    replace: Annotated[
        bool, typer.Option("--replace", help="overwrite an existing, different output")
    ] = False,
    plugin: PluginOpt = None,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """Fuse the recipe's members into a run (nothing is written unless every subset validates)."""

    def fn() -> CmdResult:
        load_plugins(plugin)
        res = build_run(
            BuildSpec(
                dataset=dataset,
                recipe_id=recipe_id,
                run_id=run,
                subsets=parse_csv(subsets),
                replace=replace,
                data_root=data_root,
                configs_root=configs_root,
            )
        )
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "run": res.run.run_id,
            "recipe": recipe_id,
            "method": res.recipe.method,
            "members": len(res.recipe.members),
            "subsets": ",".join(res.subsets),
            "built": res.built,
            "cached": res.cached,
        }
        replaced_fields, replaced_lines = replaced_report(
            dataset, {f"{res.run.run_id}/{s}": found for s, found in res.replaced_claims.items()}
        )
        fields.update(replaced_fields)
        payload = {
            "run_id": res.run.run_id,
            "recipe_id": recipe_id,
            "trained_on": res.run.trained_on,
            "subsets": {s: o.model_dump(mode="json") for s, o in res.subsets.items()},
            "replaced_claims": res.replaced_claims,
        }
        human = [
            f"{s}: {'cached' if o.cached else 'built'} {o.samples} rows ({o.empty} empty) "
            f"sha {o.sha256[:12]}"
            for s, o in res.subsets.items()
        ]
        status: Status = "WARN" if replaced_fields else "OK"
        return status, fields, payload, [*human, *replaced_lines]

    run_command(
        "fuse.build",
        json_mode,
        data_root,
        fn,
        context={"dataset": dataset, "recipe": recipe_id, "run": run or default_run_id(recipe_id)},
    )


@fuse_app.command("ablate")
def ablate_cmd(
    dataset: DatasetOpt,
    recipe_id: RecipeOpt,
    subsets: Annotated[
        str | None, typer.Option("--subsets", help="comma-separated; default: common subsets")
    ] = None,
    build: Annotated[bool, typer.Option("--build/--no-build", help="build the runs")] = True,
    replace: Annotated[
        bool, typer.Option("--replace", help="pass --replace to every build this triggers")
    ] = False,
    preregister: Annotated[
        bool, typer.Option("--preregister", help="write one admission claim per member")
    ] = False,
    metric: Annotated[
        str | None, typer.Option("--metric", help="metric the claims are judged on")
    ] = None,
    metric_params: Annotated[
        list[str] | None, typer.Option("--metric-params", help="metric param key=value")
    ] = None,
    bases: Annotated[str, typer.Option("--bases", help="comma-separated bases")] = "valA,valB",
    t_min: Annotated[float, typer.Option("--t-min")] = 2.0,
    min_bases: Annotated[int, typer.Option("--min-bases")] = 2,
    plugin: PluginOpt = None,
    json_mode: JsonOpt = False,
    data_root: DataRootOpt = None,
    configs_root: ConfigsRootOpt = None,
) -> None:
    """One 'recipe minus member' variant per member; optionally one admission claim each."""

    def fn() -> CmdResult:
        load_plugins(plugin)
        try:
            spec = AblateSpec(
                dataset=dataset,
                recipe_id=recipe_id,
                subsets=parse_csv(subsets),
                build=build,
                replace=replace,
                preregister=preregister,
                metric=metric,
                metric_params=parse_opts(metric_params, "--metric-params"),
                bases=parse_csv(bases),
                t_min=t_min,
                min_bases=min_bases,
                data_root=data_root,
                configs_root=configs_root,
            )
        except ValidationError as e:
            raise ValidationFailed(str(e), location="mlverify fuse ablate") from e
        res = ablate_recipe(spec)
        fields: dict[str, FieldValue] = {
            "dataset": dataset,
            "recipe": recipe_id,
            "variants": len(res.variants),
            "runs": len(res.runs),
            "built": res.built,
            "cached": res.cached,
            "preregs": len(res.preregs),
        }
        replaced_fields, replaced_lines = replaced_report(dataset, res.replaced_claims)
        fields.update(replaced_fields)
        human = [f"variant {v}" for v in res.variants] + [f"claim {p}" for p in res.preregs]
        status: Status = "WARN" if replaced_fields else "OK"
        return status, fields, res.model_dump(mode="json"), [*human, *replaced_lines]

    run_command(
        "fuse.ablate", json_mode, data_root, fn, context={"dataset": dataset, "recipe": recipe_id}
    )
