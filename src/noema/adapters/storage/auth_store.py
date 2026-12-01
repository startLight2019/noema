"""SQLite-backed RBAC/RLS/Column-Mask role store and dynamic AuthProvider."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from noema.adapters.interfaces import AuthProvider
from noema.core.models import (
    ColumnMask,
    FrozenModel,
    RowPolicy,
    SemanticDomain,
    UserContext,
)


class RolePolicyConfig(FrozenModel):
    """Serializable role permission definition managed via UI and enforced in compiler."""

    role_id: str
    display_name: str
    description: str = ""
    allowed_datasets: tuple[str, ...] | None = None
    allow_exploratory_sql: bool = False
    row_policies: tuple[RowPolicy, ...] = ()
    column_masks: tuple[ColumnMask, ...] = ()
    builtin: bool = False


def build_default_roles(domain: SemanticDomain | None = None) -> list[RolePolicyConfig]:
    """Create sensible built-in RBAC/RLS demonstration roles for the active domain."""
    datasets = domain.dataset_map() if domain is not None else {}
    if "sale_detail" in datasets:
        analyst_rls = (RowPolicy(dataset="sale_detail", expression="performance_region_name = '西南'"),)
        analyst_masks = (ColumnMask(dataset="sale_detail", column="sale_cost", action="hide"),)
        analyst_ds: tuple[str, ...] = ("sale_detail",)
        analyst_desc = "仅限查看西南大区生鲜明细，自动注入行级权限并关闭自由 SQL 探索"
    elif "sales_order" in datasets:
        analyst_rls = (RowPolicy(dataset="sales_order", expression="region_name = '华东'"),)
        analyst_masks = (
            ColumnMask(dataset="sales_order", column="secret_cost", action="hide"),
            ColumnMask(dataset="sales_order", column="phone", action="mask_phone"),
        )
        analyst_ds = ("sales_order",)
        analyst_desc = "仅限查看华东大区订单，手机号脱敏并隐藏成本列"
    else:
        ds_names = tuple(datasets.keys())
        analyst_rls = ()
        analyst_masks = ()
        analyst_ds = ds_names
        analyst_desc = "已授权数据集只读分析角色（关闭探索 SQL）"

    return [
        RolePolicyConfig(
            role_id="ADMIN",
            display_name="全局管理员 (ADMIN)",
            description="全量数据集可读、无行级过滤与列脱敏限制，允许自由 SQL 探索",
            allowed_datasets=None,
            allow_exploratory_sql=True,
            builtin=True,
        ),
        RolePolicyConfig(
            role_id="REGIONAL_ANALYST",
            display_name="区域业务分析师 (受限行权限)",
            description=analyst_desc,
            allowed_datasets=analyst_ds,
            allow_exploratory_sql=False,
            row_policies=analyst_rls,
            column_masks=analyst_masks,
            builtin=False,
        ),
        RolePolicyConfig(
            role_id="GUEST_VIEWER",
            display_name="未授权访客 (验证拦截)",
            description="无任何数据集访问权限，提问将触发内核 403 权限拦截",
            allowed_datasets=(),
            allow_exploratory_sql=False,
            builtin=False,
        ),
    ]


class SqliteRoleAuthStore:
    """Persists configurable RBAC/RLS/ColumnMask roles in SQLite."""

    def __init__(self, db_path: str = ":memory:", *, domain: SemanticDomain | None = None) -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS auth_roles (
                role_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL
            )
            """
        )
        self._conn.commit()
        if not self.list_roles():
            for role in build_default_roles(domain):
                self.save_role(role)

    def close(self) -> None:
        self._conn.close()

    def list_roles(self) -> list[RolePolicyConfig]:
        rows = self._conn.execute("SELECT payload_json FROM auth_roles ORDER BY rowid ASC").fetchall()
        return [RolePolicyConfig.model_validate(json.loads(r["payload_json"])) for r in rows]

    def get_role(self, role_id: str) -> RolePolicyConfig | None:
        row = self._conn.execute(
            "SELECT payload_json FROM auth_roles WHERE role_id = ?", (role_id,)
        ).fetchone()
        if row is None:
            return None
        return RolePolicyConfig.model_validate(json.loads(row["payload_json"]))

    def save_role(self, role: RolePolicyConfig) -> RolePolicyConfig:
        self._conn.execute(
            """
            INSERT INTO auth_roles (role_id, payload_json)
            VALUES (?, ?)
            ON CONFLICT(role_id) DO UPDATE SET payload_json = excluded.payload_json
            """,
            (role.role_id, role.model_dump_json()),
        )
        self._conn.commit()
        return role

    def delete_role(self, role_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM auth_roles WHERE role_id = ?", (role_id,))
        self._conn.commit()
        return cur.rowcount > 0


class DynamicRoleAuthProvider(AuthProvider):
    """AuthProvider resolving UserContext from x-user-role against SqliteRoleAuthStore."""

    def __init__(self, store: SqliteRoleAuthStore) -> None:
        self.store = store

    def authenticate(self, headers: Any) -> UserContext:
        user_id = "dev_user"
        role_id = "ADMIN"
        if hasattr(headers, "get"):
            user_id = str(headers.get("x-user-id") or "dev_user")
            role_id = str(headers.get("x-user-role") or "ADMIN").strip() or "ADMIN"

        role = self.store.get_role(role_id)
        if role is None:
            return UserContext(
                user_id=user_id,
                roles=(role_id,),
                allowed_datasets=frozenset(),
                allow_exploratory_sql=False,
            )
        return UserContext(
            user_id=user_id,
            roles=(role.role_id,),
            allowed_datasets=(
                None if role.allowed_datasets is None else frozenset(role.allowed_datasets)
            ),
            allow_exploratory_sql=role.allow_exploratory_sql,
            row_policies=role.row_policies,
            column_masks=role.column_masks,
        )
