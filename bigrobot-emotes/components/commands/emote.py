"""/emote 命令：查看表情/梗图库状态、检索、添加、删除（仅机器人管理员）。"""
from __future__ import annotations

from typing import AsyncGenerator

from langbot_plugin.api.definition.components.command.command import Command
from langbot_plugin.api.entities.builtin.command.context import ExecuteContext, CommandReturn

_ADMIN_ONLY = "需要机器人管理员权限（在 BigRobot 的机器人设置里添加管理员）才能使用 /emote。"


class Emote(Command):
    def __init__(self):
        super().__init__()

        @self.subcommand(name="", help="查看表情与梗图库状态", usage="emote")
        async def root(self, context: ExecuteContext) -> AsyncGenerator[CommandReturn, None]:
            if context.privilege < 2:
                yield CommandReturn(text=_ADMIN_ONLY)
                return
            await self.plugin.ensure_ready()
            yield CommandReturn(text=self.plugin.status_text())

        @self.subcommand(name="status", help="查看表情与梗图库状态", usage="emote status", aliases=["s"])
        async def status(self, context: ExecuteContext) -> AsyncGenerator[CommandReturn, None]:
            if context.privilege < 2:
                yield CommandReturn(text=_ADMIN_ONLY)
                return
            await self.plugin.ensure_ready()
            yield CommandReturn(text=self.plugin.status_text())

        @self.subcommand(name="list", help="列出梗图库条目（带序号）", usage="emote list [条数]", aliases=["ls"])
        async def list_cmd(self, context: ExecuteContext) -> AsyncGenerator[CommandReturn, None]:
            if context.privilege < 2:
                yield CommandReturn(text=_ADMIN_ONLY)
                return
            await self.plugin.ensure_ready()
            args = list(context.crt_params or [])
            limit = 20
            if args:
                try:
                    limit = max(1, min(100, int(args[0])))
                except ValueError:
                    yield CommandReturn(text="用法：/emote list [条数]")
                    return
            yield CommandReturn(text=self.plugin.format_list(limit))

        @self.subcommand(name="search", help="按关键词检索梗图库", usage="emote search <关键词>", aliases=["find"])
        async def search(self, context: ExecuteContext) -> AsyncGenerator[CommandReturn, None]:
            if context.privilege < 2:
                yield CommandReturn(text=_ADMIN_ONLY)
                return
            args = list(context.crt_params or [])
            await self.plugin.ensure_ready()
            payload = self.plugin.search_payload(" ".join(args))
            yield CommandReturn(text=payload["note"])

        @self.subcommand(name="add", help="添加一张梗图（图片 URL 或本地路径）", usage="emote add <关键词> <URL或路径>", aliases=["a"])
        async def add(self, context: ExecuteContext) -> AsyncGenerator[CommandReturn, None]:
            if context.privilege < 2:
                yield CommandReturn(text=_ADMIN_ONLY)
                return
            args = list(context.crt_params or [])
            if len(args) < 2:
                yield CommandReturn(text="用法：/emote add <关键词> <图片URL 或 本地路径>")
                return
            await self.plugin.ensure_ready()
            text = self.plugin.add_from_command(args[0], " ".join(args[1:]))
            if text.startswith("已添加"):
                await self.plugin.persist()
            yield CommandReturn(text=text)

        @self.subcommand(name="del", help="按序号删除一条收藏（序号见 /emote list）", usage="emote del <序号>", aliases=["delete", "rm"])
        async def delete(self, context: ExecuteContext) -> AsyncGenerator[CommandReturn, None]:
            if context.privilege < 2:
                yield CommandReturn(text=_ADMIN_ONLY)
                return
            args = list(context.crt_params or [])
            if not args:
                yield CommandReturn(text="用法：/emote del <序号>（序号用 /emote list 查看）")
                return
            await self.plugin.ensure_ready()
            try:
                idx = int(args[0])
            except ValueError:
                yield CommandReturn(text="序号必须是数字。")
                return
            removed = self.plugin.library.remove_at(idx)
            if removed is None:
                yield CommandReturn(text=f"没有第 {idx} 条（当前共 {len(self.plugin.library.items)} 条）。")
                return
            await self.plugin.persist()
            yield CommandReturn(text=f"已删除第 {idx} 条：{self.plugin.library.label(removed)}")

        @self.subcommand(name="test", help="试一下某个关键词会挑到哪张图（不真的发送）", usage="emote test <关键词>", aliases=["t"])
        async def test_pick(self, context: ExecuteContext) -> AsyncGenerator[CommandReturn, None]:
            if context.privilege < 2:
                yield CommandReturn(text=_ADMIN_ONLY)
                return
            args = list(context.crt_params or [])
            await self.plugin.ensure_ready()
            yield CommandReturn(text=self.plugin.test_pick(" ".join(args)))

        @self.subcommand(
            name="protocol",
            help="查看并切换聊天协议（auto / onebot11 / telegram / discord / lark 等 18 种）",
            usage="emote protocol [auto|协议名|reset]",
            aliases=["proto", "协议"],
        )
        async def protocol_cmd(self, context: ExecuteContext) -> AsyncGenerator[CommandReturn, None]:
            if context.privilege < 2:
                yield CommandReturn(text=_ADMIN_ONLY)
                return
            await self.plugin.ensure_ready()
            args = list(context.crt_params or [])
            session = getattr(context, "session", None)
            bot_uuid = str(getattr(session, "bot_uuid", "") or "") if session is not None else ""
            if not args or str(args[0]).lower() in ("status", "show", "list", "ls", "查看"):
                yield CommandReturn(text=await self.plugin.protocol_status_text(bot_uuid))
                return
            ok, msg = await self.plugin.set_protocol_override(str(args[0]))
            if not ok:
                yield CommandReturn(text=msg)
                return
            yield CommandReturn(text=msg + "\n" + await self.plugin.protocol_status_text(bot_uuid))

        @self.subcommand(name="reload", help="丢弃内存中的库并从插件存储重新读取", usage="emote reload")
        async def reload_cmd(self, context: ExecuteContext) -> AsyncGenerator[CommandReturn, None]:
            if context.privilege < 2:
                yield CommandReturn(text=_ADMIN_ONLY)
                return
            await self.plugin.load_state()
            st = self.plugin.library.stats()
            yield CommandReturn(text=f"已重新读取：共 {st['total']} 条可发送图片。")