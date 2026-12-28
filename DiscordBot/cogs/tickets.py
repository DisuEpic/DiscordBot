import asyncio
import io
from typing import Any, Dict, List, Optional

import disnake
from disnake.ext import commands

from api import api
from config import ACCENT_GOLD, BRAND_COLOR, COMBAT_RED, GUILD_ONLY, TACTICAL_GREEN, UNIFIED_FOOTER, log
from utils import build_log_embed, format_user, resolve_member_label, send_log

TOPIC_LABELS: Dict[str, str] = {
    "question": "Вопрос",
    "complaint": "Жалоба",
    "partner": "Сотрудничество",
    "other": "Другое",
}

MAX_TRANSCRIPT_MESSAGES = 500
SAFE_MENTIONS = disnake.AllowedMentions.none()


def _normalize_tickets_cfg(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    src = raw or {}
    return {
        "enabled": bool(src.get("enabled", False)),
        "categoryId": src.get("categoryId"),
        "supportRoleId": src.get("supportRoleId"),
        "logChannelId": src.get("logChannelId"),
        "maxOpenPerUser": max(1, min(5, int(src.get("maxOpenPerUser", 1)))),
        "nextTicketNumber": max(1, int(src.get("nextTicketNumber", 1))),
    }


def _is_support(
    member: disnake.Member, guild: disnake.Guild, t_cfg: Dict[str, Any]
) -> bool:
    if (
        member.id == guild.owner_id
        or member.guild_permissions.administrator
        or member.guild_permissions.manage_channels
    ):
        return True
    role_id = t_cfg.get("supportRoleId")
    if role_id and str(role_id).isdecimal():
        target_id = int(role_id)
        return any(r.id == target_id for r in member.roles)
    return False


class TicketPanelView(disnake.ui.View):
    """Персистентная панель выбора категории обращения."""

    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(
            disnake.ui.Select(
                placeholder="Выберите категорию обращения",
                custom_id="ticket_topic_select",
                options=[
                    disnake.SelectOption(
                        label="Вопрос",
                        value="question",
                        description="Помощь по серверу или боту",
                    ),
                    disnake.SelectOption(
                        label="Жалоба",
                        value="complaint",
                        description="Сообщить о нарушении участника",
                    ),
                    disnake.SelectOption(
                        label="Сотрудничество",
                        value="partner",
                        description="Партнёрство, реклама или предложения",
                    ),
                    disnake.SelectOption(
                        label="Другое",
                        value="other",
                        description="Любой другой запрос к администрации",
                    ),
                ],
            )
        )


class TicketControlView(disnake.ui.View):
    """Персистентные кнопки внутри открытого тикета."""

    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(
            disnake.ui.Button(
                label="Взять в работу",
                style=disnake.ButtonStyle.primary,
                custom_id="ticket_ctrl_claim",
            )
        )
        self.add_item(
            disnake.ui.Button(
                label="Закрыть тикет",
                style=disnake.ButtonStyle.danger,
                custom_id="ticket_ctrl_close",
            )
        )


class CreateTicketModal(disnake.ui.Modal):
    def __init__(self, cog: "Tickets", topic_key: str):
        self.cog = cog
        self.topic_key = topic_key
        topic_label = TOPIC_LABELS.get(topic_key, "Другое")

        components = [
            disnake.ui.TextInput(
                label="Опишите ваш запрос",
                placeholder="Кратко укажите суть обращения (5–500 символов)...",
                custom_id="ticket_subject",
                style=disnake.TextInputStyle.paragraph,
                min_length=5,
                max_length=500,
                required=True,
            )
        ]
        super().__init__(title=f"Обращение: {topic_label}", components=components)

    async def callback(self, inter: disnake.ModalInteraction):
        await inter.response.defer(ephemeral=True)
        subject = inter.text_values.get("ticket_subject", "").strip()
        await self.cog._open_ticket(inter, self.topic_key, subject)


class CloseTicketModal(disnake.ui.Modal):
    def __init__(self, cog: "Tickets", channel: disnake.TextChannel, ticket: Dict[str, Any]):
        self.cog = cog
        self.channel = channel
        self.ticket = ticket
        ticket_num = int(ticket.get("ticketNumber") or 0)

        components = [
            disnake.ui.TextInput(
                label="Итог / решение вопроса",
                placeholder="Этот текст получит автор тикета в личные сообщения...",
                custom_id="resolution_note",
                style=disnake.TextInputStyle.paragraph,
                required=False,
                max_length=1000,
            )
        ]
        super().__init__(title=f"Закрыть тикет #{ticket_num:04d}", components=components)

    async def callback(self, inter: disnake.ModalInteraction):
        await inter.response.defer(ephemeral=True)
        resolution = inter.text_values.get("resolution_note", "").strip() or None
        await self.cog._finalize_close(inter, self.channel, self.ticket, resolution)


class Tickets(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _open_ticket(
        self, inter: disnake.ModalInteraction, topic_key: str, subject: str
    ):
        guild = inter.guild
        if not guild or not isinstance(inter.author, disnake.Member):
            return

        guild_id = str(guild.id)
        cfg = await api.get_guild_config(guild_id) or {}
        t_cfg = _normalize_tickets_cfg(cfg.get("tickets"))
        if not t_cfg["enabled"]:
            await inter.edit_original_response(content="Система тикетов сейчас отключена.")
            return

        status, reserve_data = await api.reserve_ticket(guild_id, str(inter.author.id))
        if status != 200 or not isinstance(reserve_data, dict):
            err_msg = (
                reserve_data.get("message")
                if isinstance(reserve_data, dict)
                else "Не удалось создать тикет: API недоступно."
            )
            await inter.edit_original_response(content=err_msg)
            return

        ticket_num = int(reserve_data["ticketNumber"])
        topic_label = TOPIC_LABELS.get(topic_key, "Другое")

        category: Optional[disnake.CategoryChannel] = None
        if t_cfg["categoryId"] and str(t_cfg["categoryId"]).isdecimal():
            maybe_cat = guild.get_channel(int(t_cfg["categoryId"]))
            if isinstance(maybe_cat, disnake.CategoryChannel):
                category = maybe_cat

        overwrites: Dict[Any, disnake.PermissionOverwrite] = {
            guild.default_role: disnake.PermissionOverwrite(view_channel=False),
            inter.author: disnake.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
            ),
        }
        support_role: Optional[disnake.Role] = None
        if t_cfg["supportRoleId"] and str(t_cfg["supportRoleId"]).isdecimal():
            support_role = guild.get_role(int(t_cfg["supportRoleId"]))
            if support_role:
                overwrites[support_role] = disnake.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True,
                    attach_files=True,
                    embed_links=True,
                )
        if guild.me:
            overwrites[guild.me] = disnake.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_messages=True,
                attach_files=True,
                embed_links=True,
            )

        channel_name = f"ticket-{ticket_num:04d}"
        try:
            channel = await guild.create_text_channel(
                name=channel_name,
                category=category,
                overwrites=overwrites,
                topic=f"Тикет #{ticket_num:04d} • {topic_label} • Автор: {inter.author.id}",
                reason=f"Создан тикет #{ticket_num:04d} ({inter.author})",
            )
        except disnake.Forbidden:
            await inter.edit_original_response(
                content="У бота недостаточно прав для создания канала тикета."
            )
            return
        except disnake.HTTPException as error:
            await inter.edit_original_response(content=f"Ошибка Discord API: {error}")
            return

        created = await api.create_ticket(
            guild_id=guild_id,
            ticket_number=ticket_num,
            author_id=str(inter.author.id),
            channel_id=str(channel.id),
            topic=topic_key,
            subject=subject,
        )
        if created is None:
            try:
                await channel.delete(reason="Не удалось сохранить тикет в базе данных")
            except disnake.HTTPException:
                pass
            await inter.edit_original_response(
                content="API не подтвердило создание тикета. Повтори попытку позже."
            )
            return

        embed = disnake.Embed(
            title=f"Тикет #{ticket_num:04d} • {topic_label}",
            description=(
                f"**Автор:** {format_user(inter.author)}\n"
                f"**Описание:**\n{subject}"
            ),
            color=BRAND_COLOR,
            timestamp=disnake.utils.utcnow(),
        )
        embed.set_thumbnail(url=inter.author.display_avatar.url)
        embed.add_field(name="Статус", value="Ожидает ответа поддержки", inline=False)
        embed.set_footer(text=UNIFIED_FOOTER)

        ping_parts = [inter.author.mention]
        if support_role:
            ping_parts.append(support_role.mention)

        await channel.send(
            content=" ".join(ping_parts),
            embed=embed,
            view=TicketControlView(),
            allowed_mentions=disnake.AllowedMentions(users=True, roles=True, everyone=False),
        )
        await inter.edit_original_response(
            content=f"Тикет создан: {channel.mention}"
        )

    async def _build_transcript(self, channel: disnake.TextChannel, ticket: Dict[str, Any]) -> disnake.File:
        lines: List[str] = [
            f"Транскрипт тикета #{int(ticket.get('ticketNumber') or 0):04d}",
            f"Сервер: {channel.guild.name} ({channel.guild.id})",
            f"Канал: #{channel.name} ({channel.id})",
            f"Категория: {TOPIC_LABELS.get(str(ticket.get('topic')), 'Другое')}",
            f"Автор ID: {ticket.get('authorId')}",
            f"Взял в работу ID: {ticket.get('claimedById') or '-'}",
            f"Закрыл ID: {ticket.get('closedById') or '-'}",
            f"Решение: {ticket.get('resolutionNote') or 'Не указано'}",
            "-" * 60,
            "",
        ]

        try:
            async for msg in channel.history(limit=MAX_TRANSCRIPT_MESSAGES, oldest_first=True):
                ts = msg.created_at.strftime("%Y-%m-%d %H:%M:%S UTC")
                author_label = f"{msg.author.name} ({msg.author.id})"
                body = msg.content.replace("\n", "\n    ") if msg.content else ""
                if msg.attachments:
                    att_urls = ", ".join(a.url for a in msg.attachments)
                    body = f"{body} [Вложения: {att_urls}]".strip()
                if not body and msg.embeds:
                    body = "[Embed-сообщение]"
                lines.append(f"[{ts}] {author_label}: {body}")
        except disnake.HTTPException:
            lines.append("[Не удалось полностью выгрузить историю канала]")

        raw = "\n".join(lines).encode("utf-8")
        filename = f"ticket-{int(ticket.get('ticketNumber') or 0):04d}.txt"
        return disnake.File(io.BytesIO(raw), filename=filename)

    async def _finalize_close(
        self,
        inter: disnake.ModalInteraction,
        channel: disnake.TextChannel,
        ticket: Dict[str, Any],
        resolution: Optional[str],
    ):
        guild = channel.guild
        guild_id = str(guild.id)
        ticket_num = int(ticket.get("ticketNumber") or 0)
        topic_label = TOPIC_LABELS.get(str(ticket.get("topic")), "Другое")

        status, closed_data = await api.close_ticket(
            str(channel.id), str(inter.author.id), resolution
        )
        if status != 200 or not isinstance(closed_data, dict):
            err_msg = (
                closed_data.get("message")
                if isinstance(closed_data, dict)
                else "API не подтвердило закрытие тикета."
            )
            await inter.edit_original_response(content=err_msg)
            return

        # 1. Собираем транскрипт до удаления канала
        transcript_file = await self._build_transcript(channel, closed_data)

        # 2. Логируем в канал логов тикетов (или общий канал логов сервера)
        cfg = await api.get_guild_config(guild_id) or {}
        t_cfg = _normalize_tickets_cfg(cfg.get("tickets"))
        target_log_id = t_cfg.get("logChannelId") or cfg.get("logChannelId")

        author_id = closed_data.get("authorId")
        author_label = await resolve_member_label(self.bot, guild, author_id)
        resolution_text = resolution or "Не указано"

        log_embed = build_log_embed(
            guild,
            f"Тикет #{ticket_num:04d} закрыт",
            TACTICAL_GREEN,
            footer_text="Обновлено",
        )
        log_embed.add_field(
            name="Информация",
            value=(
                f"**Категория:** {topic_label}\n"
                f"**Автор:** {author_label}\n"
                f"**Закрыл:** {format_user(inter.author)}"
            ),
            inline=False,
        )
        if closed_data.get("claimedById"):
            claimed_label = await resolve_member_label(self.bot, guild, closed_data["claimedById"])
            log_embed.add_field(name="Исполнитель", value=claimed_label, inline=False)
        log_embed.add_field(name="Решение", value=resolution_text[:1024], inline=False)

        sent_to_ticket_log = False
        if target_log_id and str(target_log_id).isdecimal():
            log_ch = guild.get_channel(int(target_log_id))
            if isinstance(log_ch, disnake.TextChannel):
                try:
                    await log_ch.send(embed=log_embed, file=transcript_file)
                    sent_to_ticket_log = True
                except disnake.HTTPException:
                    log.exception("Не удалось отправить транскрипт тикета #%s", ticket_num)

        if not sent_to_ticket_log:
            await send_log(guild, log_embed)

        # 3. Уведомляем автора в ЛС о решении вопроса
        if author_id and str(author_id).isdecimal():
            author_user = self.bot.get_user(int(author_id))
            if author_user is None:
                try:
                    author_user = await self.bot.fetch_user(int(author_id))
                except disnake.HTTPException:
                    author_user = None
            if author_user:
                dm_embed = disnake.Embed(
                    title=f"Тикет #{ticket_num:04d} закрыт ({guild.name})",
                    color=TACTICAL_GREEN,
                    timestamp=disnake.utils.utcnow(),
                )
                if guild.icon:
                    dm_embed.set_thumbnail(url=guild.icon.url)
                dm_embed.add_field(name="Категория", value=topic_label, inline=True)
                dm_embed.add_field(name="Закрыл", value=inter.author.display_name, inline=True)
                dm_embed.add_field(name="Решение", value=resolution_text[:1024], inline=False)
                dm_embed.set_footer(text=UNIFIED_FOOTER)
                try:
                    await author_user.send(embed=dm_embed)
                except disnake.Forbidden:
                    pass

        await inter.edit_original_response(content="Тикет закрыт, транскрипт сохранён.")
        try:
            await channel.send("Тикет закрыт. Канал будет удалён через 5 секунд.")
        except disnake.HTTPException:
            pass

        await asyncio.sleep(5)
        try:
            await channel.delete(reason=f"Тикет #{ticket_num:04d} закрыт ({inter.author})")
        except disnake.HTTPException:
            pass

    @commands.Cog.listener("on_dropdown")
    async def on_ticket_topic_select(self, inter: disnake.MessageInteraction):
        if inter.component.custom_id != "ticket_topic_select":
            return
        if not inter.guild or not inter.values:
            return

        topic_key = inter.values[0]
        if topic_key not in TOPIC_LABELS:
            topic_key = "other"

        await inter.response.send_modal(CreateTicketModal(self, topic_key))

    @commands.Cog.listener("on_button_click")
    async def on_ticket_button(self, inter: disnake.MessageInteraction):
        cid = inter.component.custom_id
        if cid not in ("ticket_ctrl_claim", "ticket_ctrl_close"):
            return
        if not inter.guild or not isinstance(inter.channel, disnake.TextChannel) or not isinstance(inter.author, disnake.Member):
            return

        ticket = await api.get_ticket_by_channel(str(inter.channel.id))
        if not ticket:
            await inter.response.send_message(
                "Данные этого тикета не найдены в базе.", ephemeral=True
            )
            return

        cfg = await api.get_guild_config(str(inter.guild_id)) or {}
        t_cfg = _normalize_tickets_cfg(cfg.get("tickets"))
        is_staff = _is_support(inter.author, inter.guild, t_cfg)
        is_author = str(inter.author.id) == str(ticket.get("authorId"))

        if cid == "ticket_ctrl_claim":
            if not is_staff:
                await inter.response.send_message(
                    "Взять тикет в работу может только сотрудник поддержки.", ephemeral=True
                )
                return

            await inter.response.defer(ephemeral=True)
            status, data = await api.claim_ticket(str(inter.channel.id), str(inter.author.id))
            if status != 200:
                err_msg = data.get("message") if isinstance(data, dict) else "Не удалось взять тикет."
                await inter.edit_original_response(content=err_msg)
                return

            if inter.message and inter.message.embeds:
                old_embed = inter.message.embeds[0]
                new_embed = old_embed.copy()
                new_embed.color = ACCENT_GOLD
                new_embed.clear_fields()
                new_embed.add_field(name="Статус", value=f"В работе у {inter.author.mention}", inline=False)
                try:
                    await inter.message.edit(embed=new_embed)
                except disnake.HTTPException:
                    pass

            await inter.channel.send(
                f"Тикет взял в работу {inter.author.mention}.",
                allowed_mentions=SAFE_MENTIONS,
            )
            await inter.edit_original_response(content="Тикет закреплён за тобой.")

        elif cid == "ticket_ctrl_close":
            if not (is_staff or is_author):
                await inter.response.send_message(
                    "Закрыть тикет может только автор обращения или поддержка.", ephemeral=True
                )
                return
            await inter.response.send_modal(CloseTicketModal(self, inter.channel, ticket))

    # ------------------------------------------------------------------
    # Команды категории /тикеты
    # ------------------------------------------------------------------
    @commands.slash_command(
        contexts=GUILD_ONLY,
        name="тикеты",
        description="Управление системой тикетов и обращений",
    )
    async def tickets_group(self, inter: disnake.ApplicationCommandInteraction):
        pass

    @tickets_group.sub_command_group(name="панель")
    async def tickets_panel_group(self, inter: disnake.ApplicationCommandInteraction):
        pass

    @tickets_group.sub_command(
        name="настроить",
        description="Настроить систему тикетов (только администраторы)",
    )
    @commands.has_guild_permissions(administrator=True)
    async def configure_cmd(
        self,
        inter: disnake.ApplicationCommandInteraction,
        enabled: Optional[bool] = commands.Param(
            name="включена", default=None, description="Включить или выключить тикеты"
        ),
        category: Optional[disnake.CategoryChannel] = commands.Param(
            name="категория", default=None, description="Категория для каналов тикетов"
        ),
        support_role: Optional[disnake.Role] = commands.Param(
            name="роль_поддержки", default=None, description="Роль, которая видит и закрывает тикеты"
        ),
        log_channel: Optional[disnake.TextChannel] = commands.Param(
            name="канал_логов", default=None, description="Канал для транскриптов закрытых тикетов"
        ),
        max_open: Optional[int] = commands.Param(
            name="лимит", default=None, description="Макс. открытых тикетов на участника (1-5)", ge=1, le=5
        ),
    ):
        await inter.response.defer(ephemeral=True)
        guild_id = str(inter.guild_id)
        cfg = await api.get_guild_config_for_update(guild_id)
        if cfg is None:
            await inter.edit_original_response(content="API не вернуло настройки.")
            return

        t_cfg = _normalize_tickets_cfg(cfg.get("tickets"))
        if enabled is not None:
            t_cfg["enabled"] = enabled
        if category is not None:
            t_cfg["categoryId"] = str(category.id)
        if support_role is not None:
            t_cfg["supportRoleId"] = str(support_role.id)
        if log_channel is not None:
            t_cfg["logChannelId"] = str(log_channel.id)
        if max_open is not None:
            t_cfg["maxOpenPerUser"] = max_open

        payload = {
            "enabled": t_cfg["enabled"],
            "categoryId": t_cfg["categoryId"],
            "supportRoleId": t_cfg["supportRoleId"],
            "logChannelId": t_cfg["logChannelId"],
            "maxOpenPerUser": t_cfg["maxOpenPerUser"],
        }
        if not await api.update_tickets_config(guild_id, payload):
            await inter.edit_original_response(content="API не подтвердило сохранение настроек тикетов.")
            return

        embed = disnake.Embed(title="Настройки тикетов сохранены", color=TACTICAL_GREEN)
        embed.add_field(name="Статус", value="Включена" if t_cfg["enabled"] else "Выключена", inline=True)
        embed.add_field(name="Лимит на участника", value=f"`{t_cfg['maxOpenPerUser']}`", inline=True)
        embed.add_field(
            name="Категория",
            value=f"<#{t_cfg['categoryId']}>" if t_cfg["categoryId"] else "Не задана",
            inline=False,
        )
        embed.add_field(
            name="Роль поддержки",
            value=f"<@&{t_cfg['supportRoleId']}>" if t_cfg["supportRoleId"] else "Только администраторы",
            inline=False,
        )
        embed.add_field(
            name="Канал транскриптов",
            value=f"<#{t_cfg['logChannelId']}>" if t_cfg["logChannelId"] else "Общий канал логов",
            inline=False,
        )
        embed.set_footer(text=UNIFIED_FOOTER)
        await inter.edit_original_response(embed=embed)

    @tickets_panel_group.sub_command(
        name="отправить",
        description="Отправить панель создания тикетов в текущий канал",
    )
    @commands.has_guild_permissions(administrator=True)
    async def send_panel_cmd(
        self,
        inter: disnake.ApplicationCommandInteraction,
        title: str = commands.Param(
            name="заголовок", default="Поддержка сервера", description="Заголовок панели"
        ),
        description: Optional[str] = commands.Param(
            name="описание", default=None, description="Текст описания"
        ),
    ):
        await inter.response.defer(ephemeral=True)
        desc = description or (
            "Выберите подходящую категорию в меню ниже, чтобы создать приватное обращение.\n"
            "После закрытия тикета вы получите уведомление с решением в личные сообщения."
        )
        embed = disnake.Embed(title=title, description=desc, color=BRAND_COLOR)
        if inter.guild.icon:
            embed.set_thumbnail(url=inter.guild.icon.url)
        embed.set_footer(text=UNIFIED_FOOTER)

        await inter.channel.send(embed=embed, view=TicketPanelView())
        await inter.edit_original_response(content="Панель тикетов отправлена.")

    @tickets_group.sub_command(
        name="добавить",
        description="Добавить участника в текущий тикет",
    )
    async def add_user_cmd(
        self,
        inter: disnake.ApplicationCommandInteraction,
        member: disnake.Member = commands.Param(name="участник", description="Кого добавить в тикет"),
    ):
        await inter.response.defer(ephemeral=True)
        ticket = await api.get_ticket_by_channel(str(inter.channel_id))
        if not ticket:
            await inter.edit_original_response(content="Эту команду можно использовать только внутри тикета.")
            return

        cfg = await api.get_guild_config(str(inter.guild_id)) or {}
        t_cfg = _normalize_tickets_cfg(cfg.get("tickets"))
        if not _is_support(inter.author, inter.guild, t_cfg):
            await inter.edit_original_response(content="Недостаточно прав для управления участниками тикета.")
            return

        try:
            await inter.channel.set_permissions(
                member,
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
            )
            await inter.edit_original_response(content=f"{member.mention} добавлен в тикет.")
        except disnake.Forbidden:
            await inter.edit_original_response(content="У бота недостаточно прав на изменение разрешений канала.")

    @tickets_group.sub_command(
        name="убрать",
        description="Убрать участника из текущего тикета",
    )
    async def remove_user_cmd(
        self,
        inter: disnake.ApplicationCommandInteraction,
        member: disnake.Member = commands.Param(name="участник", description="Кого убрать из тикета"),
    ):
        await inter.response.defer(ephemeral=True)
        ticket = await api.get_ticket_by_channel(str(inter.channel_id))
        if not ticket:
            await inter.edit_original_response(content="Эту команду можно использовать только внутри тикета.")
            return

        cfg = await api.get_guild_config(str(inter.guild_id)) or {}
        t_cfg = _normalize_tickets_cfg(cfg.get("tickets"))
        if not _is_support(inter.author, inter.guild, t_cfg):
            await inter.edit_original_response(content="Недостаточно прав для управления участниками тикета.")
            return

        if str(member.id) == str(ticket.get("authorId")):
            await inter.edit_original_response(content="Нельзя убрать автора обращения из его же тикета.")
            return

        try:
            await inter.channel.set_permissions(member, overwrite=None)
            await inter.edit_original_response(content=f"{member.mention} убран из тикета.")
        except disnake.Forbidden:
            await inter.edit_original_response(content="У бота недостаточно прав на изменение разрешений канала.")


def setup(bot: commands.Bot):
    bot.add_cog(Tickets(bot))