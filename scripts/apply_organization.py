#!/usr/bin/env python3
"""执行模型生成的案件材料整理方案。

脚本逐字节复制源文件，写入整理后的中文名称和材料组，生成内容卡片与总索引，
并核验 SHA-256。脚本本身不读取材料内容，也不判断材料应当如何归类。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import re
from datetime import datetime
import shutil
import sys
from pathlib import Path, PurePosixPath
from typing import Any


class PlanError(ValueError):
    """整理方案或文件路径不符合要求。"""


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_relative(value: str) -> str:
    raw = value.replace("\\", "/")
    path = PurePosixPath(raw)
    if raw.startswith("/") or ".." in path.parts or not path.parts or ":" in raw:
        raise PlanError(f"相对路径不安全：{value!r}")
    return str(path)


def safe_output_path(root: Path, relative: str) -> Path:
    normalized = normalize_relative(relative)
    target = (root / Path(*PurePosixPath(normalized).parts)).resolve()
    root_resolved = root.resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise PlanError(f"路径超出输出目录：{relative!r}")
    return target


def require_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PlanError(f"{field} 必须是非空字符串")
    return value.strip()


def load_plan(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PlanError(f"整理方案不是有效的 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise PlanError("整理方案必须是 JSON 对象")
    return data


def naming_field(data, key):
    value = data.get(key)
    if value is None:
        return ""
    value = require_string(value, key)
    if value.lower() in {"未知", "未知日期", "不详", "无", "null", "未知主体"}:
        raise PlanError(f"{key} 缺失时请省略字段，不要填写占位符")
    return value


def check_date(value):
    if not value:
        return
    parts = value.split("至")
    formats = {4: "%Y", 7: "%Y-%m", 10: "%Y-%m-%d", 17: "%Y-%m-%d-%H%M%S"}
    try:
        if len(parts) > 2 or len(parts[0]) != len(parts[-1]) or parts[0] > parts[-1]:
            raise ValueError
        for part in parts:
            if not re.fullmatch(r"[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2}(?:-[0-9]{6})?)?)?", part):
                raise ValueError
            datetime.strptime(part, formats[len(part)])
    except (KeyError, ValueError) as exc:
        raise PlanError(f"形成日期或时间范围无效：{value}") from exc


def file_component(value):
    # 仅文件名替换保留字符，卡片保留原文。
    return value.translate(str.maketrans('\\/:*?"<>|_', '＼／：＊？＂＜＞｜＿')).replace('\n', ' ').replace('\r', ' ').strip().rstrip('.')


def expand_materials(plan):
    materials = plan.get('materials')
    if not isinstance(materials, list) or not materials or 'items' in plan:
        raise PlanError('请提供非空 materials 数组，不与旧版 items 混用')
    groups, items = {}, []
    reserved = {m.get('group_id') for m in materials if isinstance(m, dict) and isinstance(m.get('group_id'), str)}
    auto_id = 1
    for n, material in enumerate(materials, 1):
        if not isinstance(material, dict):
            raise PlanError(f'第 {n} 份材料必须是对象')
        number = f'{n:03d}'
        files = material.get('files')
        if not isinstance(files, list) or not files or not all(isinstance(f, dict) for f in files):
            raise PlanError(f'材料 {number} 缺少有效的文件列表')
        date, subject, name, detail = [naming_field(material, key) for key in ('date','subject','name','detail')]
        check_date(date)
        if not name or not file_component(name) or any(ord(ch) < 32 for ch in date + subject + name + detail):
            raise PlanError(f'材料 {number} 缺少名称或含控制字符')
        if detail.startswith(('（', '(')) and detail.endswith(('）', ')')):
            raise PlanError(f'材料 {number} 区分信息无需自带外层括号')
        label = name + (f'（{detail}）' if detail else '')
        title = (date + ' ' if date else '') + subject + label
        base = '_'.join(file_component(s) for s in (number, date, subject, label) if s)
        gid = material.get('group_id')
        if gid is None:
            while f'材料组{auto_id:03d}' in reserved:
                auto_id += 1
            gid = f'材料组{auto_id:03d}'
            auto_id += 1
        if not isinstance(gid, str) or not re.fullmatch(r'(?:材料组|待复核组)[0-9]{3,}', gid):
            raise PlanError(f'材料 {number} 的组编号无效')
        groups.setdefault(gid, {'group_id': gid, 'title': title, 'member_file_ids': []})
        pages = [f.get('page') for f in files]
        if len(files) > 1:
            if any(type(v) is not int or v < 1 for v in pages) or len(set(pages)) != len(files):
                raise PlanError(f'材料 {number} 多页散件需要互不重复的正整数页序')
            files = sorted(files, key=lambda f: f['page'])
        elif pages[0] is not None:
            raise PlanError(f'材料 {number} 单文件请省略页序')
        width = max(2, len(str(files[-1].get('page')))) if len(files) > 1 else 2
        members = groups[gid]['member_file_ids']
        for file in files:
            src = normalize_relative(require_string(file.get('source_relative_path'), '原始相对路径'))
            page = file.get('page')
            tail = f'_{page:0{width}d}页' if page is not None else ''
            target = base + tail + PurePosixPath(src).suffix
            eid = f'{gid}-{len(members)+1:03d}'
            members.append(eid)
            item = {**file, **material, 'material_number': number, 'title': title,
                    'original_title': material.get('original_title'), 'page': page,
                    'source_relative_path': src, 'organized_relative_path': gid + '/' + target,
                    'evidence_id': eid, 'group_id': gid}
            item.pop('files')
            for field in ('content_summary','extracted_content','extraction_status','review_needed'):
                if field in file:
                    item[field] = file[field]
            items.append(item)
    supplied = plan.get('groups', [])
    if not isinstance(supplied, list):
        raise PlanError('groups 必须是数组')
    seen = set()
    for g in supplied:
        gid = require_string(g.get('group_id') if isinstance(g, dict) else None, '组编号')
        if gid not in groups or gid in seen:
            raise PlanError(f'组编号重复或没有成员：{gid}')
        seen.add(gid)
        groups[gid] = {**g, 'title': require_string(g.get('title'), '组标题'),
                       'member_file_ids': groups[gid]['member_file_ids']}
    return {**plan, 'items': items, 'groups': list(groups.values())}


def make_card(item: dict[str, Any], source_rel: str, organized_rel: str,
              source_hash: str, organized_hash: str, byte_identical: bool) -> dict[str, Any]:
    card = dict(item)
    card["original_name"] = PurePosixPath(source_rel).name
    card["original_relative_path"] = source_rel
    card["organized_relative_path"] = organized_rel
    card["source_sha256"] = source_hash
    card["organized_sha256"] = organized_hash
    card["byte_identical"] = byte_identical
    card.setdefault("extraction_status", "模型已读取并描述")
    card.setdefault("review_needed", [])
    return card


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def apply_plan(source_root: Path, output_root: Path, plan: dict[str, Any]) -> dict[str, Any]:
    source_root = source_root.resolve()
    output_root = output_root.resolve()
    if not source_root.is_dir():
        raise PlanError(f"找不到源文件夹：{source_root}")
    if 'materials' in plan:
        plan = expand_materials(plan)
    elif not isinstance(plan.get('items'), list):
        raise PlanError('请提供 materials 数组')
    if source_root == output_root or source_root in output_root.parents or output_root in source_root.parents:
        raise PlanError('源文件夹和输出目录必须相互独立')
    output_root.mkdir(parents=True, exist_ok=True)
    source_copy_root = output_root / "00_源文件"
    organized_root = output_root / "01_整理后"
    source_copy_root.mkdir(exist_ok=True)
    organized_root.mkdir(exist_ok=True)

    seen_sources: set[str] = set()
    seen_ids: set[str] = set()
    seen_targets: set[str] = set()
    manifest_items: list[dict[str, Any]] = []
    group_items: dict[str, list[str]] = {}

    for item_number, raw_item in enumerate(plan["items"], start=1):
        if not isinstance(raw_item, dict):
            raise PlanError(f"第 {item_number} 个文件项目必须是对象")
        item = dict(raw_item)
        evidence_id = require_string(item.get("evidence_id"), f"items[{item_number}].evidence_id")
        group_id = require_string(item.get("group_id"), f"items[{item_number}].group_id")
        source_rel = normalize_relative(require_string(item.get("source_relative_path"), f"items[{item_number}].source_relative_path"))
        organized_rel = normalize_relative(require_string(item.get("organized_relative_path"), f"items[{item_number}].organized_relative_path"))
        if evidence_id in seen_ids:
            raise PlanError(f"文件编号重复：{evidence_id}")
        if source_rel in seen_sources:
            raise PlanError(f"源文件被重复映射：{source_rel}")
        if organized_rel in seen_targets:
            raise PlanError(f"整理后路径被重复使用：{organized_rel}")
        seen_ids.add(evidence_id)
        seen_sources.add(source_rel)
        seen_targets.add(organized_rel)

        source_path = (source_root / Path(*PurePosixPath(source_rel).parts)).resolve()
        if source_root not in source_path.parents or not source_path.is_file():
            raise PlanError(f"找不到源文件，或源文件位于源文件夹之外：{source_rel}")

        source_copy_path = safe_output_path(source_copy_root, source_rel)
        organized_path = safe_output_path(organized_root, organized_rel)
        source_copy_path.parent.mkdir(parents=True, exist_ok=True)
        organized_path.parent.mkdir(parents=True, exist_ok=True)

        if source_copy_path.exists() or organized_path.exists():
            raise PlanError(f'目标文件已存在，请使用新的输出目录：{source_rel}')
        source_hash = sha256_file(source_path)
        shutil.copyfile(source_path, source_copy_path)
        shutil.copyfile(source_path, organized_path)
        copied_hash = sha256_file(source_copy_path)
        organized_hash = sha256_file(organized_path)
        if copied_hash != source_hash or organized_hash != source_hash:
            raise PlanError(f"复制后哈希值不一致：{source_rel}")

        source_rel_full = str(PurePosixPath("00_源文件") / source_rel)
        organized_rel_full = str(PurePosixPath("01_整理后") / organized_rel)
        card = make_card(item, source_rel_full, organized_rel_full,
                         source_hash, organized_hash, source_hash == organized_hash)
        card_path = organized_path.with_name(organized_path.name + ".card.json")
        write_json(card_path, card)
        group_items.setdefault(group_id, []).append(evidence_id)
        manifest_items.append({
            "evidence_id": evidence_id,
            "group_id": group_id,
            **{k: item[k] for k in ('material_number', 'original_title', 'title', 'page') if k in item},
            "original_name": source_path.name,
            "source_relative_path": source_rel_full,
            "organized_relative_path": organized_rel_full,
            "source_sha256": source_hash,
            "organized_sha256": organized_hash,
            "byte_identical": source_hash == organized_hash,
            "size_bytes": source_path.stat().st_size,
            "media_type": mimetypes.guess_type(source_path.name)[0] or "application/octet-stream",
            "card_relative_path": str(PurePosixPath("01_整理后") / Path(*card_path.relative_to(organized_root).parts)),
            "status": "已复制并完成核验",
        })

    for group in plan.get("groups", []):
        if not isinstance(group, dict):
            raise PlanError("每个材料组必须是对象")
        group_id = require_string(group.get("group_id"), "groups[].group_id")
        group_dir = safe_output_path(organized_root, group_id)
        group_dir.mkdir(parents=True, exist_ok=True)
        group_card = dict(group)
        group_card.setdefault("member_file_ids", group_items.get(group_id, []))
        group_card_path = group_dir / "_组卡片.json"
        write_json(group_card_path, group_card)

    manifest = {
        "schema_version": "2.0" if 'materials' in plan else "1.0",
        "source_root_label": source_root.name,
        "output_root": str(output_root),
        "hash_algorithm": "SHA-256",
        "source_preserved_as": "00_源文件",
        "organized_as": "01_整理后",
        "items": manifest_items,
        "groups": plan.get("groups", []),
        "unresolved": plan.get("unresolved", []),
    }
    write_json(output_root / "总索引.json", manifest)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("源文件夹", type=Path, help="原始材料所在文件夹")
    parser.add_argument("整理方案", type=Path, help="UTF-8 编码的 JSON 整理方案")
    parser.add_argument("输出目录", type=Path, help="整理结果输出目录")
    args = parser.parse_args()
    try:
        manifest = apply_plan(args.源文件夹, args.输出目录, load_plan(args.整理方案))
    except (PlanError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    print(json.dumps({"成功": True, "文件数量": len(manifest["items"]), "输出目录": str(args.输出目录.resolve())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
