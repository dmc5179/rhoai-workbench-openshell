# MLflow tracing from a workbench

## Local design

`wb_openshell.notebook_trace()` opens one parent span for a notebook cell. Calls made through the same
`SandboxRunner` while that context is active add `openshell.sandbox.create`, `openshell.sandbox.exec`, and
`openshell.sandbox.delete` child spans. Create includes readiness wait time. Every child records only:

- `sandbox.name` and `sandbox.template`
- `sandbox.step`
- `exit_code` (`0` for a successful lifecycle operation and `-1` for an exception)
- `duration_s`
- `truncated` (meaningful for exec; always false for create and delete)

`sandbox.name` is `<prefix>-<6 hex>`. The prefix is the first 12 characters of `NB_PREFIX` (usually
`notebook-` plus the start of the namespace) or, without it, of the pod host name (the workbench name). If
workbench or namespace names identify a person, anyone who can read the MLflow experiment can link sandbox
activity to them.

When a cell or sandbox step raises, the span is marked `ERROR` with an `error.type` attribute holding only the
exception class name. The library keeps the exception out of MLflow's span context and re-raises it afterwards,
so MLflow does not record the exception message or stacktrace (either can contain secrets). The caller still
gets the original exception.

The tracer does not attach commands, code/stdin, output, tokens, credentials, or environment values. If
`MLFLOW_TRACKING_URI` is absent or `mlflow` cannot be imported, the parent and child contexts are no-ops and
sandbox behavior is unchanged.

The workbench integration is supplied by Red Hat OpenShift AI, not this library. A Notebook annotated with
`opendatahub.io/mlflow-instance` is mutated to receive `MLFLOW_TRACKING_URI`,
`MLFLOW_K8S_INTEGRATION=true`, and `MLFLOW_TRACKING_AUTH=kubernetes-namespaced`; its service account receives
the corresponding namespace-scoped RoleBinding. Source: Red Hat OpenShift AI 3.6,
[Integrate MLflow with workbenches](https://docs.redhat.com/en/documentation/red_hat_openshift_ai/3.6/develop-mlflow_workbench_integration),
sections "How the integration works" and "Environment variables" (read 2026-12-28).

## Notebook cell

```python
from wb_openshell import from_env, notebook_trace

runner = from_env(template="python-safe")
with notebook_trace(name="openshell.workbench.live-test"):
    result = runner.run(code="print(45)")
assert result.exit_code == 0
assert result.stdout.strip() == "45"
```

Keep the parent context outside `runner.run()`: an implicit session performs create, exec, and delete during
that one call. The trace name must be 1-128 letters, digits, `.`, `_` or `-` (anything else raises `ValueError`). Do not put credentials in the trace name or in a template name.

## Later live test

Use `tests/live/mlflow_trace_cell.py.example` as the cell body after the approved workbench, gateway,
workspace, Python template, and MLflow integration exist. The live test will verify:

1. the three webhook variables exist without printing their values;
2. MLflow is importable and one sandbox run prints `45`;
3. no sandbox is retained after the cell;
4. under **Observe & monitor > Agent traces**, the project experiment contains one
   `openshell.workbench.live-test` trace with create, exec, and delete children;
5. each child has the bounded attributes above, and no command, output, key, token, or environment value.

The UI location and trace inspection workflow are documented in Red Hat OpenShift AI 3.6,
[Agent trace inspection with MLflow](https://docs.redhat.com/en/documentation/red_hat_openshift_ai/3.6/develop-agent_trace_inspection_with_mlflow),
sections "GenAI experiments and agent traces" and "Find and inspect agent traces" (read 2026-12-28).

This is prepared locally only. No live trace or OpenShift AI 3.6 behavior has been verified yet.
