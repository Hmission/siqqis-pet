"""siqqis_core.bindings — L1 绑定装饰器（ADR-0007.2 §E Wave 2）。

把 symbol 反向绑到业务一等公民（agent / endpoint / pipeline 节点 / KG 概念 /
能力 pack），生成可被 `code_facts` extractor 静态抓取的元数据——
**完全零运行时开销**：装饰器原样返回被装饰对象，不包裹、不 monkey-patch、不
生成代理类。所有信息都由 `scripts/search/builders/code_facts.py` 在 AST 阶段
读出（`@siqqis_core.binds(k=v, ...)` → 规范化 `siqqis_core.binds[k=v,...]` 写入 `decorates`
表），M2 查询面用 `CodeFactQuery.bindings(anchor)` / `whoami(anchor).bindings`
暴露给 agent。

用法（推荐写全名 `@siqqis_core.binds(...)`，extractor 只识别该形式，详见 ADR-0007.2 §E）：

    import siqqis_core

    @siqqis_core.binds(agent="hong-yan", kg_node="planning_brain")
    def plan_route(task: str) -> str:
        ...

    @siqqis_core.binds(endpoint="/api/execution/run", pipeline="execution")
    class ExecutionRunner:
        ...

参数约定（统一为字符串或 None；不支持复杂对象——它们在 AST 阶段会被
extractor 记作 ``<expr>`` 并降级为 name-only 匹配，M2 查询面无法识别）：

    agent     业务 agent 代号（如 "hong-yan" / "lao-gui"）
    endpoint  HTTP 端点路径（如 "/api/v1/foo"）
    pipeline  pipeline 节点 id
    kg_node   知识图谱概念节点 id
    pack      能力 pack 标识

未在此列表中的 kwargs 也会被 extractor 照常抓取并规范化（稳定字母序排列），
便于业务方在 ADR-0008+ 引入新维度时**无需改动本装饰器与 extractor**即可生效。

## 设计不变式

- 装饰器**绝不改变**被装饰对象（`id(foo) == id(decorated_foo)`）；
- 关键字参数**只在源码中显式出现**时才有效——不要从变量里拼 kwargs，extractor
  看不到运行时展开结果（ADR-0007.2 §E 边界，M2 明示不做的事）；
- 只支持**字面量值**（str / int / float / bool / None）；其它会在抽取时被记
  作 ``<expr>``（透传，不报错），但查询侧会把这类绑定当作**未识别**；
- 装饰器本身没有任何副作用——放 import time 使用也零成本。
"""

from __future__ import annotations

from typing import Any, Callable, TypeVar

__all__ = ["binds"]

_T = TypeVar("_T", bound=Callable[..., Any] | type)


def binds(**_kwargs: Any) -> Callable[[_T], _T]:
    """L1 绑定装饰器。**运行时零开销**：原样返回被装饰对象。

    所有语义全部由 ``code_facts`` extractor 在 AST 阶段抓取并写入 ``decorates``
    表（见 ADR-0007.2 §E Wave 2）。运行时调用本函数**不会**读取 ``_kwargs``、
    不会记录到任何 registry、不会影响导入顺序。

    参数：任意关键字参数（推荐 ``agent`` / ``endpoint`` / ``pipeline`` /
    ``kg_node`` / ``pack``，见模块 docstring）。

    Returns:
        Callable[[T], T]: 装饰器，接收函数或类原样返回。
    """

    def _identity(obj: _T) -> _T:
        return obj

    return _identity
