"""§6.7 BI / Superset 嵌入集成（P3）。

- ``guest_token``：按 Superset embedded 约定签发 guest JWT（HS256）；
- 部署侧：``cloud/deploy/superset/``（compose、只读账号、配置样例）；
- 后台：``cloud/admin/bi_embed_view.py`` 渲染 iframe 承载页。

安全边界：BI 侧一律走只读角色 ``bi_ro``；行级隔离由 guest token 的 ``rls``
子句表达，Superset 在查询时把 clause 注入数据集，**不依赖**共享账号权限。
"""
