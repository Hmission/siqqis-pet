"""生图 provider 接口。

桌宠只发请求、按返回处理。排队/显存让位/模型生命周期是模型服务自己的职责，
这里不申请特权、不带授权令牌、不杀进程（见 docs/ai/TOOLCHAIN_CONTRACT.md#07）。
"""

from __future__ import annotations


class ImageProvider:
    id = "base"
    label = "未命名 provider"

    def ready(self) -> tuple[bool, str | None]:
        """(就绪?, 缺什么/怎么补)。必须真探测，不许只看配置文件里有没有键。"""
        raise NotImplementedError

    def generate(self, prompt: str, params: dict, log=print, on_submit=None) -> str:
        """产出一张图，返回本地绝对路径。params 至少含 size/n。

        on_submit(queue_id, task_type) 可选：有队列语义的 provider 用它把 id 交回调用方落盘，
        供 runner 被杀后回查真实结局；无队列的 provider 忽略它。
        """
        raise NotImplementedError