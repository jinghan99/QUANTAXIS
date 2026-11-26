"""缠论模块单元测试。

为避免导入 ``QUANTAXIS`` 顶层包时触发 MongoDB 连接（本项目已知的
import 副作用），测试直接以 ``chan`` 包导入纯计算模块。

生产代码请使用 ``from QUANTAXIS.QAIndicator.chan import ...``。
"""
