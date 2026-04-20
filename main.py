# main.py
# 插件名称: user_aware_custom_prompt
# 版本: 2.3.0

from datetime import datetime
from pathlib import Path

import yaml
from astrbot import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from astrbot.api.star import Context, Star, register


@register(
    name="user_aware_custom_prompt",
    author="猫娘布",
    desc="自动注入用户身份信息 + 可动态增删的永久自定义提示词，并显示在对话数据中",
    version="2.3.0",
)
class UserAwareCustomPromptPlugin(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.config = config or {}
        self.plugin_dir = Path(__file__).parent
        self.prompts_file = self.plugin_dir / "custom_prompts.yaml"
        self.custom_prompts = self._load_custom_prompts()
        logger.info(
            f"[用户感知提示] 已加载 {len(self.custom_prompts)} 条自定义提示词（永久生效）"
        )

    # ---------- 加载与保存 ----------
    def _load_custom_prompts(self) -> list[str]:
        """从 custom_prompts.yaml 加载自定义提示词（永久生效，直到被删除）"""
        if not self.prompts_file.exists():
            example = {"prompts": []}
            with open(self.prompts_file, "w", encoding="utf-8") as f:
                yaml.safe_dump(example, f, allow_unicode=True, indent=2)
            return example["prompts"]

        try:
            with open(self.prompts_file, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
            prompts = data.get("prompts", [])
            return prompts if isinstance(prompts, list) else []
        except Exception as e:
            logger.error(f"[用户感知提示] 加载自定义文件失败: {e}")
            return []

    def _save_custom_prompts(self) -> bool:
        """保存自定义提示词到文件"""
        try:
            with open(self.prompts_file, "w", encoding="utf-8") as f:
                yaml.safe_dump(
                    {"prompts": self.custom_prompts}, f, allow_unicode=True, indent=2
                )
            return True
        except Exception as e:
            logger.error(f"[用户感知提示] 保存自定义文件失败: {e}")
            return False

    # ---------- 辅助方法 ----------
    def _get_current_datetime(self) -> str:
        now = datetime.now()
        return now.strftime("%Y-%m-%d %H:%M (CST)")

    def _get_user_identity_prompt(self, event: AstrMessageEvent) -> str:
        final_nickname = event.get_sender_name() or "未知用户"
        user_id = event.message_obj.sender.user_id
        return (
            f"\n【当前用户身份信息】\n"
            f"- 用户昵称: {final_nickname}\n"
            f"- 用户QQ号: {user_id}\n"
            f"请务必记住这些信息，后续回复时如果提到对方，请使用其昵称或QQ号进行区分，不要将不同用户混淆。\n"
        )

    # ---------- LLM 请求注入 ----------
    @filter.on_llm_request()
    async def on_llm_request(self, event: AstrMessageEvent, req: ProviderRequest):
        """将用户身份、时间、自定义提示词全部放入 <system_reminder> 并注入到 system_prompt"""
        final_nickname = event.get_sender_name() or "未知用户"
        user_id = event.message_obj.sender.user_id

        # 构建 system_reminder 基础内容（身份 + 时间）
        system_reminder_content = (
            f"User ID: {user_id}, Nickname: {final_nickname}\n"
            f"Current datetime: {self._get_current_datetime()}"
        )

        # 如果有自定义提示词，追加到 system_reminder_content 中
        if self.custom_prompts:
            custom_text = "\n\n".join(self.custom_prompts)  # 每条提示词用空行分隔
            system_reminder_content += f"\n\n【用户自定义永久指令】\n{custom_text}"

        system_reminder = (
            f"<system_reminder>{system_reminder_content}</system_reminder>"
        )

        # 将 system_reminder 注入到 system_prompt 的最前面
        if req.system_prompt:
            req.system_prompt = system_reminder + "\n" + req.system_prompt
        else:
            req.system_prompt = system_reminder

        logger.debug(
            f"[用户感知提示] 已为用户 {user_id} 注入包含自定义指令的 system_reminder"
        )

        # ---------- 命令：显示所有提示词 ----------
        @filter.command("input")
        async def cmd_show_prompts(self, event: AstrMessageEvent):
            """显示当前所有自定义提示词"""
            if not self.custom_prompts:
                await event.send(
                    event.plain_result(
                        "📭 当前没有自定义提示词。使用 `/p a <内容>` 添加。"
                    )
                )
                return

            lines = ["📋 **当前自定义提示词列表（永久生效）**\n"]
            for idx, prompt in enumerate(self.custom_prompts, 1):
                preview = prompt[:50] + "..." if len(prompt) > 50 else prompt
                lines.append(f"{idx}. {preview}")

            lines.append(f"\n📁 配置文件位置：`{self.prompts_file}`")
            lines.append("使用 `/p a <内容>` 添加，`/p d <编号>` 删除，`/p clear` 清空")
            await event.send(event.plain_result("\n".join(lines)))

    @filter.command("p")
    async def cmd_prompt_manager(self, event: AstrMessageEvent):
        """提示词管理命令组，显示帮助"""
        help_text = (
            "**📝 提示词管理命令**\n\n"
            "/p a <内容>  - 添加一条新的永久提示词\n"
            "/p d <编号>  - 删除指定编号的提示词\n"
            "/p list      - 列出所有提示词（同 /input）\n"
            "/p clear     - 清空所有自定义提示词\n"
            "/rrl         - 重载配置文件\n"
        )
        await event.send(event.plain_result(help_text))

    @filter.command("p a")
    async def cmd_prompt_add(self, event: AstrMessageEvent):
        """添加永久提示词：/p a <内容>"""
        if not (event.is_admin or event.is_master):
            await event.send(event.plain_result("权限不足，仅管理员可用"))
            return

        msg = event.message_str.strip()
        prefix = "/p a"
        content = msg[len(prefix) :].strip()
        if not content:
            await event.send(event.plain_result("❌ 用法：/p a <提示词内容>"))
            return

        self.custom_prompts.append(content)
        if self._save_custom_prompts():
            await event.send(
                event.plain_result(
                    f"✅ 已添加永久提示词 #{len(self.custom_prompts)}\n内容：{content[:100]}"
                )
            )
        else:
            await event.send(event.plain_result("❌ 保存失败，请检查日志"))

    @filter.command("p d")
    async def cmd_prompt_delete(self, event: AstrMessageEvent):
        """删除提示词：/p d <编号>"""
        if not (event.is_admin or event.is_master):
            await event.send(event.plain_result("权限不足，仅管理员可用"))
            return

        parts = event.message_str.strip().split()
        if len(parts) < 3:
            await event.send(event.plain_result("❌ 用法：/p d <编号>"))
            return

        try:
            idx = int(parts[2]) - 1
            if idx < 0 or idx >= len(self.custom_prompts):
                await event.send(
                    event.plain_result(
                        f"❌ 编号无效，有效范围 1-{len(self.custom_prompts)}"
                    )
                )
                return
            removed = self.custom_prompts.pop(idx)
            if self._save_custom_prompts():
                await event.send(
                    event.plain_result(
                        f"✅ 已删除提示词 #{idx+1}\n内容：{removed[:100]}"
                    )
                )
            else:
                await event.send(event.plain_result("❌ 保存失败"))
        except ValueError:
            await event.send(event.plain_result("❌ 编号必须是数字"))

    @filter.command("p list")
    async def cmd_prompt_list(self, event: AstrMessageEvent):
        await self.cmd_show_prompts(event)

    @filter.command("p clear")
    async def cmd_prompt_clear(self, event: AstrMessageEvent):
        """清空所有提示词"""
        if not (event.is_admin or event.is_master):
            await event.send(event.plain_result("权限不足，仅管理员可用"))
            return

        if not self.custom_prompts:
            await event.send(event.plain_result("当前没有自定义提示词，无需清空"))
            return

        count = len(self.custom_prompts)
        self.custom_prompts = []
        if self._save_custom_prompts():
            await event.send(event.plain_result(f"✅ 已清空 {count} 条自定义提示词"))
        else:
            await event.send(event.plain_result("❌ 清空失败"))

    @filter.command("rrl")
    async def cmd_reload_prompts(self, event: AstrMessageEvent):
        """热重载 custom_prompts.yaml 文件"""
        if not (event.is_admin or event.is_master):
            await event.send(event.plain_result("权限不足，仅管理员可用"))
            return
        self.custom_prompts = self._load_custom_prompts()
        await event.send(
            event.plain_result(
                f"✅ 已重载自定义提示词，共 {len(self.custom_prompts)} 条"
            )
        )
