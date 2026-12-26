# D-FORMAT:v1
"""SIQQIS_CORE 数据模块异常定义。"""


class SiqqisCoreDataError(Exception):
    """SIQQIS_CORE 数据服务异常。SQL 不可用或数据异常时抛出，不降级。"""
