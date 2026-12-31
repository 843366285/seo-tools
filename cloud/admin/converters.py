"""F.A.B. 类型转换补丁（功能清单 §6.1b）。

F.A.B. 5.3 的表单/过滤器按 ``datamodel.is_xxx(col)`` 谓词分派，内置
``FieldConverter``/``SQLAFilterConverter`` **不识别 PostgreSQL UUID / INET**：
- UUID 不是 String 子类 → 搜索框无过滤器、add/edit 表单直接丢字段（POC 期
  表现为搜索表单 KeyError 'id'）；
- INET 更彻底（连 TextArea 都没有）；
- CITEXT 反射后是 TEXT（String 子类）→ F.A.B. 天然支持；
- JSONB 有原生 TextAreaField，但提交的是字符串，直存会把 JSON 结构写成字面量。

本模块做法（依赖集成，升级 F.A.B. 时复核此处）：
1. ``CloudSQLAInterface`` 子类：新增 ``is_uuid`` / ``is_inet`` 谓词；UUID 归入
   ``is_string``（表单按文本输入，PG 的 uuid 输入函数负责 str→uuid 往返）；
   INET **不**并入 is_string（inet 无 like 语义），单独谓词只开等值过滤。
2. ``CloudSQLAFilterConverter`` 子类：conversion_table 前置 is_uuid/is_inet
   （等值/IN 过滤），并移除 is_json（jsonb 无文本 like 语义，搜索表单不放它）。
3. ``JSONTextAreaField``：jsonb 表单字段，提交前 ``json.loads``、回显 ``json.dumps``
   美化；通过一次性替换 ``flask_appbuilder.forms.FieldConverter.conversion_table``
   的 is_json 条目生效（F.A.B. 未提供 per-app 注入点）。
"""
from __future__ import annotations

import json

import flask_appbuilder.forms as _fab_forms
from flask_appbuilder.models.sqla.filters import (
    FilterEqual,
    FilterIn,
    FilterNotEqual,
    FilterNotIn,
    SQLAFilterConverter,
)
from flask_appbuilder.models.sqla.interface import SQLAInterface, _is_sqla_type
from sqlalchemy import types as sa_types
from wtforms import TextAreaField


class JSONTextAreaField(TextAreaField):
    """JSONB 列的表单字段：提交解析为对象、回显美化缩进。"""

    def process_data(self, value) -> None:
        if isinstance(value, (dict, list)):
            self.data = json.dumps(value, ensure_ascii=False, indent=2)
        else:
            self.data = value

    def process_formdata(self, valuelist) -> None:
        super().process_formdata(valuelist)
        raw = self.data
        if raw is None or raw == "":
            self.data = None
            return
        try:
            value = json.loads(raw)
        except ValueError as exc:
            raise ValueError(f"不是合法 JSON: {exc}") from exc
        # 必须回传解析后的对象：SQLAlchemy JSONB 的 bind processor 会再
        # json.dumps 一次。若这里保留原始字符串，存进去的就是被双重编码的
        # JSON 字符串（读回 str '"[...]"'）而非数组——smoke 写检查已复现。
        self.data = value


def _install_field_patch() -> None:
    table = list(_fab_forms.FieldConverter.conversion_table)
    for i, (marker, _field, _widget) in enumerate(table):
        if marker == "is_json":
            # widget 走字段自带默认（textarea），故传 None
            table[i] = ("is_json", JSONTextAreaField, None)
    _fab_forms.FieldConverter.conversion_table = tuple(table)


_install_field_patch()


class CloudSQLAInterface(SQLAInterface):
    filter_converter_class = None  # 下方赋值，避免循环引用顺序问题

    def _col_type(self, col_name: str):
        try:
            return self.list_columns[col_name].type
        except KeyError:
            return None

    def is_uuid(self, col_name: str) -> bool:
        t = self._col_type(col_name)
        return t is not None and (
            _is_sqla_type(t, sa_types.Uuid) or t.__class__.__name__ == "UUID"
        )

    def is_inet(self, col_name: str) -> bool:
        t = self._col_type(col_name)
        return t is not None and t.__class__.__name__ in ("INET", "CIDR")

    def is_string(self, col_name: str) -> bool:
        if self.is_uuid(col_name):
            return True  # 表单按文本输入；过滤请走 is_uuid（先于本谓词判定）
        return super().is_string(col_name)


class CloudSQLAFilterConverter(SQLAFilterConverter):
    conversion_table = tuple(
        [
            ("is_uuid", [FilterEqual, FilterNotEqual, FilterIn, FilterNotIn]),
            ("is_inet", [FilterEqual, FilterNotEqual, FilterIn, FilterNotIn]),
        ]
        + [
            entry
            for entry in SQLAFilterConverter.conversion_table
            if entry[0] != "is_json"
        ]
    )


CloudSQLAInterface.filter_converter_class = CloudSQLAFilterConverter
