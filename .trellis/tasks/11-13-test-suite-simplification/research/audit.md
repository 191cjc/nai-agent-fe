# Test Source Audit

Baseline: `df5ad6c`, 2026-11-13. The initial assessment used tracked source, Python AST and applicable specs only. Implementation subsequently collected the synthetic suite in a private verification environment; execution results are recorded separately in `execution-results.md`. No real database or dataset contents were inspected.

## Inventory

| Scope | Test modules | Test functions | AST row-count estimate | Source lines |
| --- | ---: | ---: | ---: | ---: |
| `apps/api/tests/test_*.py` | 39 | 479 | 1,260 | 14,757 |
| `apps/api/tests/conftest.py` | 1 support module | 0 | 0 | 13 |
| `deploy/tests/test_prune_releases.py` | 1 | 20 | 20 | 291 |
| `apps/web` | 0 test modules found | — | — | — |

Backend test source including conftest totals **14,770 lines**. Backend production Python under `apps/api/src` totals **12,571 lines**; the ratio alone does not establish redundancy.

There are 149 parametrized backend functions. The initial estimate multiplies AST entry counts of stacked `pytest.mark.parametrize` lists/tuples. It does not evaluate starred expressions, fixture parametrization, pytest hooks, skip conditions or environment-dependent collection.

Actual baseline collection found **1,263 backend cases**. A starred comprehension at `test_advice.py:1065` expands four synthetic whitespace variants but contributed only one AST entry to the estimate, explaining the three-case difference. The approved nine-case deletion therefore targets **1,254 actual cases**, while the original AST method would report 1,251.

The five recipe modules (`test_recipe_engine`, `test_default_recipe`, `test_recipe_style`, `test_recipe_attributes`, `test_dataset_recipes`) total 1,913 lines. Generic-engine and default-template tests exercise different input/configuration contracts.

## Reproduce the Inventory

Run from the repository root; this reads source only:

```sh
python3 - <<'PY'
import ast
from pathlib import Path

for root in ('apps/api/tests', 'deploy/tests'):
    functions = cases = lines = modules = 0
    for path in sorted(Path(root).glob('*.py')):
        source = path.read_text()
        lines += len(source.splitlines())
        modules += path.name.startswith('test_')
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not node.name.startswith('test_'):
                continue
            functions += 1
            factor = 1
            for decorator in node.decorator_list:
                if (isinstance(decorator, ast.Call)
                        and isinstance(decorator.func, ast.Attribute)
                        and decorator.func.attr == 'parametrize'):
                    assert isinstance(decorator.args[1], (ast.List, ast.Tuple))
                    factor *= len(decorator.args[1].elts)
            cases += factor
    print(root, dict(modules=modules, functions=functions,
                     ast_row_estimate=cases, lines_including_support=lines))
PY
```

## Findings

1. **Duplicate schema representation.** `test_api_contract.py:34` compares the entire serialized OpenAPI document. The same function maintains a route/error map at `:43` and detailed schema literals through `:205`. Route sets, status sets, field defaults/bounds and response shapes are already snapshot data. Security invariants and schema-construction side effects have independent value and should survive.
2. **Duplicate schema secrecy test.** `test_auth.py:137` checks a synthetic MCP secret, the environment-variable name and absence of admin paths. `test_api_contract.py:17` checks these with broader sentinel configuration. `app.py:171` uses the supplied or constructed database for the same route registration; database presence does not select a different schema branch.
3. **Repeated positive model matrix.** `test_dataset_recipes.py:263` has four normalization rows. `test_recipe_style.py:26` tests normalization through `StyleEdits`, `Effects`, and `DatasetItem` serialization; `:39` tests weighted removal selectors. `generations.py:244` declares `DatasetItem.style_edits` as `StyleEdits`; `recipe_engine.py:150` delegates effects normalization to it. Actual queue wiring remains covered separately.
4. **Repeated complete API workflow.** `test_dataset_recipes.py:186` repeats database/login/sample/queue/wait/provider checks for six prefixes. Central style tests cover equivalent plain, brace, weighted, nested and length behavior. Two multi-tag weighted variants are representative for this API path. The template-persistence workflow at `test_recipe_attributes.py:201` remains distinct.
5. **Setup coupling.** There are 87 `from test_*` import statements across 28 backend modules. Whole-file deletion can break consumers. AST comparison found no identical top-level test function bodies after normalizing function names and removing decorators/docstrings. One exact helper pair exists: `legacy_run` in `test_prompt_snapshots.py:404` and `test_provider_requests.py:293` (10 lines each).

## Near-Duplicates With Distinct Coverage

- `test_recipe_engine.py:441` samples the default template with seeds 1/2/3, including conflict skips. `test_default_recipe.py:205` uses shared seed 123; `:217` checks small batches at seed 987. Deleting the former drops a separate large-batch seed sweep.
- `test_dataset_recipes.py:272` overlaps central invalid-style inputs but also covers unknown fields, mismatched/inline-comment syntax and wrapper limits. Preserve its eight rows until every contract has a surviving owner.
- `test_dataset_recipes.py:220` covers overflow from literal effects; `test_recipe_attributes.py:185` covers overflow after template expansion. These are separate producers before a shared API error mapping.
- `test_advice.py:607` checks six tool kinds at `item.started`; `:652` checks updated/completed events before and after completion. They cover different rejection dimensions.
- `test_advice.py:795` validates final output content; `:822` rejects invalid stream termination. Valid output does not establish valid lifecycle.
- Generated-result and reference-image thumbnails have different source/owner/deletion routes (`test_thumbnails.py:94`, `test_reference_thumbnails.py:22`).
- Style-run, dataset-run and GPT parallel stop/restart tests own different definitions, seed rules and in-flight accounting.

## Limits

This is a focused source audit, not proof that all remaining tests are necessary. The initial proposal did not run coverage, timings, mutation checks or pytest collection. Later verification and actual counts belong to `execution-results.md`.
