# LangGraph workbench agent example

`examples/langgraph_agent.py` runs the agent loop and an OpenAI-compatible Red Hat MaaS client in the RHOAI
workbench. When the model calls `run_python_in_openshell`, the existing
`wb_openshell.tools.langchain_tool(runner)` executes that Python in one reusable OpenShell sandbox. The outer
session deletes the sandbox when the run succeeds or raises an exception. It uses `langchain.agents.create_agent`,
the current replacement for LangGraph's deprecated `langgraph.prebuilt.create_react_agent`.

## Environment

Set the [client-library environment](client-library.md#environment-contract-for-p5), including a Python-capable,
allowlisted `OPENSHELL_CODE_TEMPLATE`. Also set:

| Variable | Meaning |
|---|---|
| `MAAS_BASE_URL` | OpenAI-compatible model endpoint, such as `https://<maas-host>/v1` |
| `MAAS_MODEL` | MaaS model identifier |
| `MAAS_API_KEY_FILE` | Mounted file containing only the MaaS API key |

Install and run from the repository checkout in the workbench:

```console
python -m pip install -e 'python[langgraph]'
python examples/langgraph_agent.py "Use Python to calculate the sum of the squares from 1 through 100."
```

Set `MLFLOW_TRACKING_URI` and install MLflow to enable the library's optional, content-redacting parent and
sandbox lifecycle spans. Without both, tracing is a no-op.

## Security boundary

The API key is read from the path in `MAAS_API_KEY_FILE`; it is never accepted on the command line or printed.
The runner caps retained tool output before it reaches the model. OpenShell sandbox policy applies only to code
executed by the tool inside the sandbox. The agent loop, model call, and all other script code run in the
workbench and remain subject to the workbench's controls, not the sandbox policy.
