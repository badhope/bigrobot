"""防篡改审计哈希链（移植自 BigRobot `core/store.py` 的 _audit_hash / AuditChain）。

每条记录保存 `payload` 的规范化 JSON 文本，哈希把前一条的 hash 串进来：
    hash = sha256(f"{prev}|{ts}|{actor}|{kind}|{payload_json}")
`verify()` 从创世（或裁剪后的锚点）重算整条链，任何一条被改动都会在断点暴露。

与 BigRobot 的差异：存储从 SQLite 换成插件 KV（JSON），因此带 `anchor` 与 `next_id`；
超过 `max_entries` 时丢最旧的一条并把它的 hash 记为新的锚点（验证仍能通过）。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Optional


def audit_hash(prev: str, ts: str, actor: str, kind: str, payload_json: str) -> str:
    material = f"{prev}|{ts}|{actor}|{kind}|{payload_json}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def canonical_payload(payload: Any) -> str:
    return json.dumps(payload if payload is not None else {}, ensure_ascii=False,
                      sort_keys=True, default=str)


# ---------------- Merkle 树指纹（借鉴透明日志的「根 + 包含证明」思路，独立实现） ----------------
# 对条目哈希再做一棵二叉 Merkle 树：叶子带 0x00 前缀、内部节点带 0x01 前缀（域分隔，
# 防止把内部节点当叶子重放），奇数节点原样上提。根哈希可抄到外部做锚点：
# 只要历史被裁剪或任何一条记录变动，重算出来的根就对不上。

def _leaf_digest(hash_hex: str) -> bytes:
    return hashlib.sha256(b"\x00" + bytes.fromhex(hash_hex)).digest()


def _node_digest(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + left + right).digest()


def _merkle_levels(hashes: list[str]) -> list[list[bytes]]:
    if not hashes:
        return []
    level = [_leaf_digest(h) for h in hashes]
    levels = [level]
    while len(level) > 1:
        nxt = [_node_digest(level[i], level[i + 1]) for i in range(0, len(level) - 1, 2)]
        if len(level) % 2 == 1:
            nxt.append(level[-1])
        levels.append(nxt)
        level = nxt
    return levels


def compute_merkle_root(hashes: list[str]) -> str:
    levels = _merkle_levels(hashes)
    return levels[-1][0].hex() if levels else ""


def build_inclusion_proof(hashes: list[str], index: int) -> dict:
    """返回某条记录到 Merkle 根的包含证明（index 从 0 起）。"""
    if not (0 <= index < len(hashes)):
        raise IndexError("index out of range")
    levels = _merkle_levels(hashes)
    idx = index
    terms: list[str] = []
    for level in levels[:-1]:
        sibling = idx ^ 1
        if sibling < len(level):
            terms.append(level[sibling].hex())
        idx //= 2
    return {
        "index": index,
        "size": len(hashes),
        "leaf": hashes[index],
        "proof": terms,
        "root": levels[-1][0].hex(),
    }


def verify_inclusion_proof(leaf_hash: str, index: int, size: int, proof: list[str], root: str) -> bool:
    """离线校验：叶哈希 + 位置 + 树宽 + 路径 → 根。奇数节点上提时不产生证明项。"""
    try:
        if not (0 <= index < size) or size < 1 or not root:
            return False
        node = _leaf_digest(leaf_hash)
        terms = list(proof or [])
        ti = 0
        idx = index
        level_len = size
        while level_len > 1:
            sibling = idx ^ 1
            if sibling < level_len:
                if ti >= len(terms):
                    return False
                sib = bytes.fromhex(terms[ti])
                ti += 1
                node = _node_digest(node, sib) if idx % 2 == 0 else _node_digest(sib, node)
            idx //= 2
            level_len = (level_len + 1) // 2
        return ti == len(terms) and node.hex() == root
    except (TypeError, ValueError):
        return False


class AuditChain:
    def __init__(self, max_entries: int = 2000, anchor: str = "", next_id: int = 1):
        self.max_entries = max(1, int(max_entries))
        self.anchor: str = anchor or ""
        self.next_id: int = int(next_id or 1)
        self.entries: list[dict] = []

    def __len__(self) -> int:
        return len(self.entries)

    def append(self, ts: str, actor: str, kind: str, payload: Any) -> dict:
        prev = self.entries[-1]["hash"] if self.entries else self.anchor
        body = canonical_payload(payload)
        entry = {
            "id": self.next_id,
            "ts": ts,
            "actor": actor,
            "kind": kind,
            "payload": body,
            "hash": audit_hash(prev, ts, actor, kind, body),
        }
        self.next_id += 1
        self.entries.append(entry)
        self.trim()
        return entry

    def trim(self) -> None:
        """按 max_entries 裁剪最旧记录，并把被裁掉的最后一条 hash 设为新锚点。"""
        while len(self.entries) > self.max_entries:
            removed = self.entries.pop(0)
            self.anchor = removed["hash"]

    @staticmethod
    def _fail(broken_at: Any, reason: str, checked: int) -> dict:
        return {"ok": False, "checked": checked, "broken_at": broken_at, "reason": reason}

    def verify(self) -> dict:
        """返回 {ok, checked, broken_at, reason}；从 anchor 起逐条重算，并检查结构连续性。

        除逐条哈希外还检查三件事（防「只删不改」类破坏）：
        - 创世/锚点一致性：id=1 开头时 anchor 必须为空；裁剪过（id>1 开头）时必须有锚点；
        - 记录 id 必须逐条 +1，不允许中间缺号/重号；
        - next_id 必须等于链尾 id + 1，链尾被删也能发现（单靠哈希链发现不了尾部删除）。
        """
        total = len(self.entries)
        if total == 0:
            if self.next_id != 1 or self.anchor:
                return self._fail(None, "空链状态异常（next_id/锚点不为初始值）", 0)
            return {"ok": True, "checked": 0, "broken_at": None, "reason": ""}

        first_id = self.entries[0].get("id")
        if not isinstance(first_id, int) or isinstance(first_id, bool):
            return self._fail(first_id, "链首记录编号非法", total)
        if self.anchor and first_id == 1:
            return self._fail(first_id, "锚点与创世记录矛盾（锚点应只在裁剪后存在）", total)
        if not self.anchor and first_id != 1:
            return self._fail(first_id, "链首不是创世记录且没有裁剪锚点（前缀可能被删除）", total)

        prev = self.anchor
        expect_id = first_id
        checked = 0
        for entry in self.entries:
            if entry.get("id") != expect_id:
                return self._fail(entry.get("id"), f"记录编号不连续（应为 {expect_id}）", total)
            try:
                expect = audit_hash(prev, entry["ts"], entry["actor"], entry["kind"], entry["payload"])
            except (KeyError, TypeError):
                return self._fail(entry.get("id"), "记录字段缺失", total)
            if expect != entry.get("hash"):
                return self._fail(entry.get("id"), "哈希不匹配（记录被改动或顺序错乱）", total)
            prev = entry["hash"]
            checked += 1
            expect_id += 1

        if self.next_id != expect_id:
            return self._fail(self.entries[-1].get("id"),
                              f"next_id 与链尾不衔接（链尾可能被截断，应为 {expect_id}）", total)
        return {"ok": True, "checked": checked, "broken_at": None, "reason": ""}

    def hashes(self) -> list[str]:
        return [e["hash"] for e in self.entries]

    def merkle_root(self) -> str:
        return compute_merkle_root(self.hashes())

    def inclusion_proof(self, entry_id: int) -> dict:
        for pos, entry in enumerate(self.entries):
            if entry.get("id") == entry_id:
                proof = build_inclusion_proof(self.hashes(), pos)
                proof["entry_id"] = entry_id
                return proof
        raise KeyError(entry_id)

    def fingerprint(self) -> dict:
        """可抄到外部保存的审计指纹：条数 + 链头 + Merkle 根 + 裁剪锚点。"""
        return {
            "count": len(self.entries),
            "head": self.entries[-1]["hash"] if self.entries else "",
            "merkle_root": self.merkle_root(),
            "anchor": self.anchor,
            "next_id": self.next_id,
        }

    def export_document(self) -> dict:
        """带根指纹的导出自包含文档，可用 verify_export_document 离线校验。"""
        doc = self.export_state()
        doc["count"] = len(self.entries)
        doc["merkle_root"] = self.merkle_root()
        return doc

    def tail(self, n: int = 10) -> list[dict]:
        n = max(1, int(n))
        out = []
        for entry in self.entries[-n:]:
            try:
                payload = json.loads(entry["payload"])
            except Exception:
                payload = {}
            out.append({
                "id": entry["id"],
                "ts": entry["ts"],
                "actor": entry["actor"],
                "kind": entry["kind"],
                "payload": payload,
                "hash": entry["hash"][:12],
            })
        return out

    def export_state(self) -> dict:
        # 逐条浅拷贝：调用方改动导出文档（例如测试/离线校验前修改）不能反向污染内存里的审计链。
        return {
            "max_entries": self.max_entries,
            "anchor": self.anchor,
            "next_id": self.next_id,
            "entries": [dict(e) for e in self.entries],
        }

    @classmethod
    def from_state(cls, state: Optional[dict], max_entries: int = 2000) -> "AuditChain":
        if not isinstance(state, dict):
            return cls(max_entries=max_entries)
        try:
            next_id = int(state.get("next_id") or 1)
        except (TypeError, ValueError, OverflowError):
            next_id = 1
        chain = cls(
            max_entries=max_entries,
            anchor=str(state.get("anchor") or ""),
            next_id=next_id,
        )
        entries = state.get("entries")
        if isinstance(entries, list):
            cleaned = []
            for e in entries:
                if not isinstance(e, dict):
                    continue
                try:
                    cleaned.append({
                        "id": int(e["id"]),
                        "ts": str(e["ts"]),
                        "actor": str(e["actor"]),
                        "kind": str(e["kind"]),
                        "payload": str(e["payload"]),
                        "hash": str(e["hash"]),
                    })
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
            chain.entries = cleaned
            if cleaned:
                chain.next_id = max(chain.next_id, cleaned[-1]["id"] + 1)
        return chain


def verify_export_document(doc: Any) -> dict:
    """离线校验 AuditChain.export_document() 的产物：结构链 + Merkle 根。"""
    if not isinstance(doc, dict):
        return {"ok": False, "checked": 0, "broken_at": None, "reason": "导出文档不是对象"}
    chain = AuditChain.from_state(doc)
    res = chain.verify()
    if res["ok"]:
        root = chain.merkle_root()
        claimed = doc.get("merkle_root")
        if claimed is not None and str(claimed) != root:
            res = {"ok": False, "checked": len(chain), "broken_at": None,
                   "reason": "Merkle 根不匹配（导出后被改动或根被替换）"}
        count = doc.get("count")
        if res["ok"] and count is not None:
            if isinstance(count, bool):
                res = {"ok": False, "checked": len(chain), "broken_at": None,
                       "reason": "条数字段不是有效整数"}
            else:
                try:
                    claimed_count = int(count)
                except (TypeError, ValueError, OverflowError):
                    claimed_count = None
                if claimed_count is None or claimed_count != len(chain):
                    res = {"ok": False, "checked": len(chain), "broken_at": None,
                           "reason": "条数与记录列表不一致" if claimed_count is not None else "条数字段不是有效整数"}
    res["merkle_root"] = chain.merkle_root()
    return res
