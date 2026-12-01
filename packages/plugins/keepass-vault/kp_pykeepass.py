#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
kp_pykeepass.py - KeePass 高级属性 (Protected Custom Attributes) 与 Tags 原子读写辅助模块
基于 pykeepass 提供 keepassxc-cli 未原生覆盖的高级属性、标签与分组递归创建能力。
"""

from __future__ import annotations

import os
from typing import Dict, List, Optional


def _open_kp(db_path: str, master_key: str, key_file: Optional[str] = None):
    try:
        from pykeepass import PyKeePass
    except ImportError as exc:
        raise RuntimeError(
            "pykeepass 未安装，无法写入高级属性或标签。请执行: pip install pykeepass"
        ) from exc

    kf = os.path.expanduser(key_file) if key_file else None
    return PyKeePass(db_path, password=master_key or None, keyfile=kf)


def _find_entry_by_path(kp, entry_path: str):
    parts = [p for p in entry_path.strip("/").split("/") if p]
    if not parts:
        return None
    title = parts[-1]
    group_parts = parts[:-1]

    group = kp.root_group
    for gp in group_parts:
        found = kp.find_groups(name=gp, group=group, recursive=False, first=True)
        if not found:
            return None
        group = found

    return kp.find_entries(title=title, group=group, recursive=False, first=True)


def _ensure_group(kp, group_path: str):
    parts = [p for p in group_path.strip("/").split("/") if p]
    group = kp.root_group
    for gp in parts:
        found = kp.find_groups(name=gp, group=group, recursive=False, first=True)
        if not found:
            found = kp.add_group(group, gp)
        group = found
    return group


def apply_custom_and_tags(
    db_path: str,
    master_key: str,
    key_file: Optional[str],
    entry_path: str,
    custom_attributes: Optional[Dict[str, str]] = None,
    protect_custom: bool = True,
    tags: Optional[List[str]] = None,
) -> Dict[str, object]:
    """为指定条目写入受保护高级属性与标签。"""
    kp = _open_kp(db_path, master_key, key_file)
    entry = _find_entry_by_path(kp, entry_path)
    if entry is None:
        raise ValueError(f"找不到路径为 {entry_path} 的条目")

    updated_attrs: List[str] = []
    if custom_attributes:
        for k, v in custom_attributes.items():
            key_name = str(k).strip()
            if not key_name:
                continue
            entry.set_custom_property(key_name, "" if v is None else str(v), protect=protect_custom)
            updated_attrs.append(key_name)

    if tags is not None:
        entry.tags = [str(t).strip() for t in tags if str(t).strip()]

    kp.save()
    return {"custom_attributes": updated_attrs, "tags": entry.tags or []}


def move_entry_to_group(
    db_path: str,
    master_key: str,
    key_file: Optional[str],
    entry_path: str,
    target_group: str,
) -> str:
    """将条目移动到目标分组（缺失分组时自动递归创建）。"""
    kp = _open_kp(db_path, master_key, key_file)
    entry = _find_entry_by_path(kp, entry_path)
    if entry is None:
        raise ValueError(f"找不到路径为 {entry_path} 的条目")

    dst_group = _ensure_group(kp, target_group)
    kp.move_entry(entry, dst_group)
    kp.save()
    clean_group = "/" + "/".join(p for p in target_group.strip("/").split("/") if p)
    return f"{clean_group}/{entry.title}" if clean_group != "/" else f"/{entry.title}"
