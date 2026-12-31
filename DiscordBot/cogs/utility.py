import time
from typing import Optional

import disnake
from disnake.ext import commands

from api import api
from config import (
    BOT_NAME,
    BRAND_COLOR,
    GUILD_ONLY,
    TACTICAL_GREEN,
    UNIFIED_FOOTER,
    VERIFY_TIMEOUT_MINUTES,
)
from utils import DEFAULT_WELCOME_DESC, DEFAULT_WELCOME_TITLE
from views import SettingsDashboardView


class Utility(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ------------------------------------------------------------------
    # Категория /инфо (доступна всем)
    # ------------------------------------------------------------------
    @commands.slash_command(
        contexts=GUILD_ONLY,
        name="инфо",
        description="Информация о боте, сервере и участниках",
    )
    async def info_group(self, inter: disnake.ApplicationCommandInteraction):
        pass

    @info_group.sub_command(
        name="помощь",
        description=f"Список возможностей и команд {BOT_NAME}",
    )
    async def help_cmd(self, inter: disnake.ApplicationCommandInteraction):
        embed = disnake.Embed(
            title=f"Справочный центр {BOT_NAME}",
            description="Все команды распределены по категориям:",
            color=BRAND_COLOR,
        )
        if self.bot.user:
            embed.set_thumbnail(url=self.bot.user.display_avatar.url)

        embed.add_field(
            name="Информация (/инфо)",
            value=(
                "• `/инфо помощь` — список команд\n"
                "• `/инфо участник` — профиль участника\n"
                "• `/инфо сервер` — подробная статистика сервера\n"
                "• `/инфо аватар` — аватар участника\n"
                "• `/инфо пинг` — задержка Discord и статус API"
            ),
            inline=False,
        )
        embed.add_field(
            name="Опыт и уровни (/уровни)",
            value=(
                "• `/уровни ранг`, `/уровни топ` — уровень, прогресс и таблица лидеров\n"
                "• `/уровни настроить`, `/уровни награда`, `/уровни игнор`\n"
                "• `/уровни изменить`, `/уровни импорт_файл`"
            ),
            inline=False,
        )
        embed.add_field(
            name="Тикеты (/тикеты)",
            value=(
                "• `/тикеты настроить`, `/тикеты панель отправить`\n"
                "• `/тикеты добавить`, `/тикеты убрать`"
            ),
            inline=False,
        )
        if self.bot.get_cog("Music"):
            embed.add_field(
                name="Музыка (/музыка)",
                value=(
                    "• `/музыка играть`, `/музыка пауза`, `/музыка продолжить`\n"
                    "• `/музыка пропустить`, `/музыка стоп`, `/музыка громкость`\n"
                    "• `/музыка сейчас`, `/музыка очередь`"
                ),
                inline=False,
            )
        embed.add_field(
            name="ИИ-чат (/ии)",
            value=(
                f"• Упомяни {BOT_NAME} или ответь на её сообщение (понимает картинки)\n"
                "• `/ии панель`, `/ии настроить`, `/ии сброс_памяти`"
            ),
            inline=False,
        )
        embed.add_field(
            name="Модерация и автомод (/модерация, /автомод)",
            value=(
                "• `/модерация мут`, `/модерация кик`, `/модерация бан`, `/модерация разбан`\n"
                "• `/модерация очистить`, `/модерация закрыть`, `/модерация открыть`, `/модерация медленный_режим`\n"
                "• `/автомод статус`, `/автомод настроить`, `/автомод помощь`"
            ),
            inline=False,
        )
        embed.add_field(
            name="Верификация, настройки, роли и статистика",
            value=(
                "• `/верификация панель отправить | обновить`, `/верификация снять`\n"
                "• `/настройки показать | настроить | приветствие | профиль_бд | проверить_вход`\n"
                "• `/роли добавить | удалить | очистить_категорию | выдать | снять | панель ...`\n"
                "• `/статистика настроить | обновить | переключить | отключить`"
            ),
            inline=False,
        )
        embed.set_footer(text=UNIFIED_FOOTER)
        await inter.response.send_message(embed=embed, ephemeral=True)

    @info_group.sub_command(
        name="участник",
        description="Показать информацию об участнике",
    )
    async def member_info(
        self,
        inter: disnake.ApplicationCommandInteraction,
        member: Optional[disnake.Member] = commands.Param(
            name="участник", default=None, description="Чей профиль показать"
        ),
    ):
        target = member or inter.author
        await inter.response.defer()

        age_days = (disnake.utils.utcnow() - target.created_at).days
        status = "Администратор" if target.guild_permissions.administrator else "Участник"
        top_role = target.top_role.mention if not target.top_role.is_default() else "Нет"

        embed = disnake.Embed(
            title=f"Профиль участника: {target.display_name}",
            color=BRAND_COLOR,
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="ID", value=f"`{target.id}`", inline=True)
        embed.add_field(name="Статус", value=status, inline=True)
        embed.add_field(name="Высшая роль", value=top_role, inline=True)
        embed.add_field(
            name="На сервере с",
            value=target.joined_at.strftime("%d.%m.%Y") if target.joined_at else "Неизвестно",
            inline=True,
        )
        embed.add_field(
            name="Аккаунт создан",
            value=f"{target.created_at.strftime('%d.%m.%Y')} ({age_days} дн.)",
            inline=True,
        )
        embed.add_field(name="Роли", value=f"**{len(target.roles) - 1}** шт.", inline=True)
        embed.set_footer(text=UNIFIED_FOOTER)
        await inter.edit_original_response(embed=embed)

    @info_group.sub_command(
        name="сервер",
        description="Показать подробную информацию и статистику сервера",
    )
    async def server_info(self, inter: disnake.ApplicationCommandInteraction):
        await inter.response.defer()
        guild = inter.guild

        all_members = guild.member_count or len(guild.members)
        bots = online = idle = dnd = 0
        for member in guild.members:
            if member.bot:
                bots += 1
            elif member.status == disnake.Status.online:
                online += 1
            elif member.status == disnake.Status.idle:
                idle += 1
            elif member.status == disnake.Status.dnd:
                dnd += 1

        humans = max(0, all_members - bots)
        offline = max(0, humans - online - idle - dnd)
        voice_count = sum(
            1 for ch in guild.voice_channels for m in ch.members if not m.bot
        )
        channels_total = sum(
            1 for ch in guild.channels if not isinstance(ch, disnake.CategoryChannel)
        )
        roles_total = max(0, len(guild.roles) - 1)

        embed = disnake.Embed(
            title=f"Сервер: {guild.name}",
            color=BRAND_COLOR,
            timestamp=disnake.utils.utcnow(),
        )
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)

        embed.add_field(name="Владелец", value=f"<@{guild.owner_id}>", inline=True)
        embed.add_field(name="Создан", value=guild.created_at.strftime("%d.%m.%Y"), inline=True)
        embed.add_field(
            name="Бусты",
            value=f"Уровень: **{guild.premium_tier}** • Бустов: **{guild.premium_subscription_count or 0}**",
            inline=True,
        )
        embed.add_field(
            name="Участники",
            value=f"Всего: **{all_members}**\nЛюдей: **{humans}** • Ботов: **{bots}**",
            inline=True,
        )
        embed.add_field(
            name="Онлайн-активность",
            value=f"В сети: **{online}** • Отошли: **{idle}**\nНе беспокоить: **{dnd}** • Офлайн: **{offline}**",
            inline=True,
        )
        embed.add_field(
            name="Голосовые каналы",
            value=f"Сейчас общаются: **{voice_count}** чел.",
            inline=True,
        )
        embed.add_field(
            name="Структура",
            value=(
                f"Каналов: **{channels_total}** (текст: {len(guild.text_channels)}, голос: {len(guild.voice_channels)})\n"
                f"Ролей: **{roles_total}**"
            ),
            inline=True,
        )
        embed.add_field(
            name="Уровень защиты",
            value=str(guild.verification_level).capitalize(),
            inline=True,
        )
        embed.set_footer(text=UNIFIED_FOOTER)
        await inter.edit_original_response(embed=embed)

    @info_group.sub_command(
        name="аватар",
        description="Показать аватар участника",
    )
    async def avatar(
        self,
        inter: disnake.ApplicationCommandInteraction,
        member: Optional[disnake.Member] = commands.Param(
            name="участник", default=None, description="Чей аватар показать"
        ),
    ):
        target = member or inter.author
        avatar_url = target.display_avatar.url
        embed = disnake.Embed(
            title=f"Аватар: {target.display_name}",
            description=f"[Скачать оригинал]({avatar_url})",
            color=BRAND_COLOR,
        )
        embed.set_image(url=avatar_url)
        embed.set_footer(text=UNIFIED_FOOTER)
        await inter.response.send_message(embed=embed)

    @info_group.sub_command(
        name="пинг",
        description="Проверить задержку Discord и состояние API",
    )
    async def ping(self, inter: disnake.ApplicationCommandInteraction):
        await inter.response.defer()
        started = time.monotonic()
        backend_ok = await api.health()
        backend_ms = round((time.monotonic() - started) * 1000)
        backend_status = "В норме" if backend_ok else "Сбой связи"
        discord_ms = round(self.bot.latency * 1000)

        embed = disnake.Embed(title=f"Диагностика {BOT_NAME}", color=BRAND_COLOR)
        embed.add_field(name="Шлюз Discord", value=f"`{discord_ms} мс`", inline=True)
        embed.add_field(
            name="API и база данных",
            value=f"`{backend_ms} мс` ({backend_status})",
            inline=True,
        )
        embed.add_field(name="Статус", value="В сети", inline=True)
        embed.set_footer(text=UNIFIED_FOOTER)
        await inter.edit_original_response(embed=embed)

    # ------------------------------------------------------------------
    # Категория /настройки (только администраторы)
    # ------------------------------------------------------------------
    @commands.slash_command(
        contexts=GUILD_ONLY,
        name="настройки",
        description=f"Настройки {BOT_NAME}",
    )
    @commands.default_member_permissions(administrator=True)
    @commands.has_guild_permissions(administrator=True)
    async def settings_group(self, inter: disnake.ApplicationCommandInteraction):
        pass

    @settings_group.sub_command(
        name="настроить",
        description="Настроить каналы, верификацию, автокик, ловушку и временные комнаты",
    )
    async def setup_config(
        self,
        inter: disnake.ApplicationCommandInteraction,
        verification_role: Optional[disnake.Role] = commands.Param(
            name="роль_верификации",
            default=None,
            description="Роль после верификации",
        ),
        welcome_channel: Optional[disnake.TextChannel] = commands.Param(
            name="канал_приветствий",
            default=None,
            description="Канал для карточек приветствия",
        ),
        log_channel: Optional[disnake.TextChannel] = commands.Param(
            name="канал_журнала",
            default=None,
            description="Канал журнала сервера",
        ),
        trap_channel: Optional[disnake.TextChannel] = commands.Param(
            name="канал_ловушка",
            default=None,
            description="Канал-ловушка с исключением за отправку сообщения",
        ),
        voice_hub_channel: Optional[disnake.VoiceChannel] = commands.Param(
            name="канал_генератор",
            default=None,
            description="Голосовой канал для создания временных комнат",
        ),
        voice_room_template: Optional[str] = commands.Param(
            name="шаблон_комнаты",
            default=None,
            description="Шаблон имени комнаты, например: Комната {user}",
        ),
        create_voice_hub: bool = commands.Param(
            name="создать_генератор",
            default=False,
            description="Создать канал-генератор автоматически",
        ),
        use_captcha: Optional[bool] = commands.Param(
            name="капча",
            default=None,
            description="Требовать капчу у новых аккаунтов",
        ),
        auto_kick_unverified: Optional[bool] = commands.Param(
            name="автокик",
            default=None,
            description="Исключать новичков по истечении времени верификации",
        ),
        verify_timeout_minutes: Optional[int] = commands.Param(
            name="минуты_на_верификацию",
            default=None,
            description="Время на верификацию в минутах",
            ge=1,
            le=1440,
        ),
    ):
        await inter.response.defer(ephemeral=True)
        guild = inter.guild
        guild_id = str(guild.id)

        existing = await api.get_guild_config_for_update(guild_id)
        if existing is None:
            await inter.edit_original_response(
                content="API не вернуло настройки. Повтори попытку."
            )
            return

        security = existing.get("security") or {}
        welcome = existing.get("welcome") or {}
        voice = existing.get("voice") or {}

        target_voice_hub = voice_hub_channel
        if create_voice_hub and target_voice_hub is None:
            hub_id = str(voice.get("generatorChannelId") or "")
            if hub_id.isdecimal():
                channel = guild.get_channel(int(hub_id))
                if isinstance(channel, disnake.VoiceChannel):
                    target_voice_hub = channel

            if target_voice_hub is None:
                target_voice_hub = next(
                    (
                        channel
                        for channel in guild.voice_channels
                        if "создать комнату" in channel.name.lower()
                    ),
                    None,
                )

            if target_voice_hub is None:
                category_name = "Голосовые комнаты"
                try:
                    category = disnake.utils.get(guild.categories, name=category_name)
                    if category is None:
                        category = await guild.create_category(category_name)
                    target_voice_hub = await guild.create_voice_channel(
                        "Создать комнату", category=category
                    )
                except disnake.Forbidden:
                    await inter.edit_original_response(
                        content="У бота недостаточно прав для создания голосового канала."
                    )
                    return

        saved = True

        if log_channel is not None:
            saved = saved and await api.update_general_config(
                guild_id, str(log_channel.id)
            )

        if any(
            value is not None
            for value in (
                verification_role,
                trap_channel,
                use_captcha,
                auto_kick_unverified,
                verify_timeout_minutes,
            )
        ):
            security_payload = {
                "verificationRoleId": (
                    str(verification_role.id)
                    if verification_role is not None
                    else security.get("verificationRoleId")
                ),
                "trapChannelId": (
                    str(trap_channel.id)
                    if trap_channel is not None
                    else security.get("trapChannelId")
                ),
                "useCaptcha": (
                    use_captcha
                    if use_captcha is not None
                    else security.get("useCaptcha", True)
                ),
                "autoKickUnverified": (
                    auto_kick_unverified
                    if auto_kick_unverified is not None
                    else security.get("autoKickUnverified", False)
                ),
                "verifyTimeoutMinutes": (
                    verify_timeout_minutes
                    if verify_timeout_minutes is not None
                    else security.get("verifyTimeoutMinutes", VERIFY_TIMEOUT_MINUTES)
                ),
            }
            saved = saved and await api.update_security_config(guild_id, security_payload)

        if welcome_channel is not None:
            welcome_payload = {
                "channelId": str(welcome_channel.id),
                "title": welcome.get("title"),
                "description": welcome.get("description"),
            }
            saved = saved and await api.update_welcome_config(guild_id, welcome_payload)

        if target_voice_hub is not None or voice_room_template is not None:
            voice_payload = {
                "generatorChannelId": (
                    str(target_voice_hub.id)
                    if target_voice_hub is not None
                    else voice.get("generatorChannelId")
                ),
                "roomTemplate": (
                    voice_room_template.strip()
                    if voice_room_template
                    else voice.get("roomTemplate")
                ),
            }
            saved = saved and await api.update_voice_config(guild_id, voice_payload)

        if not saved:
            await inter.edit_original_response(
                content=(
                    "API не подтвердило сохранение всей конфигурации. "
                    "Проверь текущие значения через `/настройки показать`."
                )
            )
            return

        config = await api.get_guild_config(guild_id) or {}
        security = config.get("security") or {}
        welcome = config.get("welcome") or {}
        voice = config.get("voice") or {}

        role = (
            f"<@&{security['verificationRoleId']}>"
            if security.get("verificationRoleId")
            else "Не задана"
        )
        captcha = "Вкл" if security.get("useCaptcha", True) else "Выкл"
        auto_kick = (
            f"Вкл ({security.get('verifyTimeoutMinutes', VERIFY_TIMEOUT_MINUTES)} мин.)"
            if security.get("autoKickUnverified")
            else "Выкл"
        )
        voice_hub = (
            f"<#{voice['generatorChannelId']}> "
            f"(шаблон: `{voice.get('roomTemplate') or 'Авто'}`)"
            if voice.get("generatorChannelId")
            else "Не задан"
        )

        embed = disnake.Embed(
            title="Конфигурация сервера сохранена",
            color=TACTICAL_GREEN,
        )
        embed.add_field(
            name="Верификация",
            value=f"Роль: {role}\nКапча: `{captcha}` • Автокик: `{auto_kick}`",
            inline=False,
        )
        embed.add_field(
            name="Канал приветствий",
            value=f"<#{welcome['channelId']}>" if welcome.get("channelId") else "Не задан",
            inline=False,
        )
        embed.add_field(
            name="Канал журнала",
            value=f"<#{config['logChannelId']}>" if config.get("logChannelId") else "Не задан",
            inline=False,
        )
        embed.add_field(name="Временные голосовые комнаты", value=voice_hub, inline=False)
        embed.add_field(
            name="Канал-ловушка",
            value=(
                f"<#{security['trapChannelId']}>"
                if security.get("trapChannelId")
                else "Не задан"
            ),
            inline=False,
        )
        embed.set_footer(text=UNIFIED_FOOTER)
        await inter.edit_original_response(embed=embed)

    @settings_group.sub_command(
        name="показать",
        description=f"Посмотреть и изменить настройки {BOT_NAME}",
    )
    async def settings(self, inter: disnake.ApplicationCommandInteraction):
        await inter.response.defer(ephemeral=True)
        guild = inter.guild
        guild_id = str(guild.id)

        config = await api.get_guild_config(guild_id) or {}
        security = config.get("security") or {}
        welcome = config.get("welcome") or {}
        voice = config.get("voice") or {}
        ai = config.get("ai") or {}
        stats = config.get("stats") or {}

        all_roles = await api.get_roles(guild_id)
        guild_roles = [
            role
            for role in all_roles
            if str(role.get("roleId", "")).isdigit()
            and guild.get_role(int(role["roleId"]))
        ]

        verification_role = (
            f"<@&{security['verificationRoleId']}>"
            if security.get("verificationRoleId")
            else "Не настроена"
        )
        captcha = "капча включена" if security.get("useCaptcha", True) else "в 1 клик"
        auto_kick = (
            f"Включён (`{security.get('verifyTimeoutMinutes', VERIFY_TIMEOUT_MINUTES)} мин.`)"
            if security.get("autoKickUnverified")
            else "Отключён"
        )
        welcome_channel = (
            f"<#{welcome['channelId']}>" if welcome.get("channelId") else "Отключён"
        )
        log_channel = (
            f"<#{config['logChannelId']}>" if config.get("logChannelId") else "Отключён"
        )
        trap_channel = (
            f"<#{security['trapChannelId']}> (исключение за сообщение)"
            if security.get("trapChannelId")
            else "Отключён"
        )
        voice_template = voice.get("roomTemplate") or "Авто"
        voice_hub = (
            f"<#{voice['generatorChannelId']}> (шаблон: `{voice_template}`)"
            if voice.get("generatorChannelId")
            else "Отключён"
        )
        auto_reply_chance = int(ai.get("autoReplyChance") or 0)
        ai_status = (
            f"Включён • Gemini • Автоответы: `{auto_reply_chance}%`"
            if ai.get("enabled", True)
            else "Отключён"
        )
        stats_status = (
            f"Включена (стиль: `{(stats.get('style') or 'en').upper()}`)"
            if stats.get("enabled")
            else "Отключена (`/статистика настроить`)"
        )

        categories = sorted({role.get("category") or "Общие" for role in guild_roles})
        roles_info = (
            f"Всего: **{len(guild_roles)}**. Категории: "
            + ", ".join(f"`{category}`" for category in categories)
            if guild_roles
            else "Роли не добавлены"
        )

        embed = disnake.Embed(
            title=f"Центр управления {BOT_NAME}",
            description=f"Настройки сервера **{guild.name}**.",
            color=BRAND_COLOR,
        )
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)

        fields = [
            ("Роль верификации", f"{verification_role} ({captcha})"),
            ("Автокик новичков", auto_kick),
            ("Канал приветствий", welcome_channel),
            ("Канал журнала", log_channel),
            ("Временные голосовые комнаты", voice_hub),
            ("Канал-ловушка", trap_channel),
            ("Счётчики статистики", stats_status),
            ("Модуль ИИ", ai_status),
            ("Роли для выбора", roles_info[:1024]),
        ]
        for name, value in fields:
            embed.add_field(name=name, value=value, inline=False)

        embed.set_footer(text=UNIFIED_FOOTER)
        view = SettingsDashboardView(author_id=inter.author.id)
        await inter.edit_original_response(embed=embed, view=view)

    @settings_group.sub_command(
        name="приветствие",
        description="Настроить текст карточки приветствия в базе данных",
    )
    async def set_welcome(
        self,
        inter: disnake.ApplicationCommandInteraction,
        title: Optional[str] = commands.Param(
            name="заголовок",
            default=None,
            description="Заголовок (доступно: {user}, {id}, {server})",
        ),
        description: Optional[str] = commands.Param(
            name="описание",
            default=None,
            description="Текст описания (доступно: {user}, {id}, {server})",
        ),
        reset_to_default: bool = commands.Param(
            name="сбросить",
            default=False,
            description="Сбросить к тексту по умолчанию?",
        ),
    ):
        await inter.response.defer(ephemeral=True)
        guild_id = str(inter.guild_id)
        cfg = await api.get_guild_config_for_update(guild_id)
        if cfg is None:
            await inter.edit_original_response(
                content="API не вернуло настройки. Повтори попытку."
            )
            return

        welcome = dict(cfg.get("welcome") or {})

        if reset_to_default:
            welcome["title"] = None
            welcome["description"] = None
            if await api.update_welcome_config(guild_id, welcome):
                message = "Приветствие сброшено к стандартному тексту."
            else:
                message = "Ошибка сохранения в БД."
            await inter.edit_original_response(content=message)
            return

        if not title and not description:
            await inter.edit_original_response(
                content="Укажи новый заголовок или описание либо выбери сброс."
            )
            return

        if title:
            welcome["title"] = title
        if description:
            welcome["description"] = description

        if not await api.update_welcome_config(guild_id, welcome):
            await inter.edit_original_response(
                content="Не удалось сохранить шаблон приветствия в базу данных."
            )
            return

        sample_title = (
            (welcome.get("title") or DEFAULT_WELCOME_TITLE)
            .replace("{user}", inter.author.display_name)
            .replace("{name}", inter.author.display_name)
            .replace("{mention}", inter.author.mention)
            .replace("{id}", str(inter.author.id))
            .replace("{user_id}", str(inter.author.id))
            .replace("{server}", inter.guild.name)
        )
        sample_description = (
            (welcome.get("description") or DEFAULT_WELCOME_DESC)
            .replace("{user}", inter.author.mention)
            .replace("{name}", inter.author.display_name)
            .replace("{mention}", inter.author.mention)
            .replace("{id}", str(inter.author.id))
            .replace("{user_id}", str(inter.author.id))
            .replace("{server}", inter.guild.name)
        )
        preview = disnake.Embed(
            title=f"Предпросмотр: {sample_title}",
            description=sample_description,
            color=TACTICAL_GREEN,
        )
        preview.set_thumbnail(url=inter.author.display_avatar.url)
        preview.set_footer(text=f"{UNIFIED_FOOTER} • ID: {inter.author.id}")
        await inter.edit_original_response(
            content="Шаблон приветствия сохранён. Предпросмотр:",
            embed=preview,
        )

    @settings_group.sub_command(
        name="профиль_бд",
        description="Показать профиль участника в базе данных",
    )
    async def user_profile(
        self,
        inter: disnake.ApplicationCommandInteraction,
        member: Optional[disnake.Member] = commands.Param(
            name="участник", default=None
        ),
    ):
        await inter.response.defer(ephemeral=True)
        target = member or inter.author
        user_data = await api.get_user_profile(str(inter.guild_id), str(target.id))

        if not user_data:
            await inter.edit_original_response(
                content=f"API не вернуло профиль участника {target.mention}."
            )
            return

        embed = disnake.Embed(
            title=f"Профиль в БД: {target.display_name}",
            color=BRAND_COLOR,
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="Discord ID", value=f"`{user_data.get('discordId')}`", inline=True)
        embed.add_field(
            name="Верификация",
            value="Подтверждена" if user_data.get("isVerified") else "Не подтверждена",
            inline=True,
        )
        saved_roles = ", ".join(f"<@&{role_id}>" for role_id in user_data.get("roles") or []) or "Нет"
        embed.add_field(name="Сохранённые роли", value=saved_roles[:1024], inline=False)
        embed.set_footer(text=UNIFIED_FOOTER)
        await inter.edit_original_response(embed=embed)

    @settings_group.sub_command(
        name="проверить_вход",
        description="Симулировать вход участника и проверить восстановление ролей",
    )
    async def test_join(
        self,
        inter: disnake.ApplicationCommandInteraction,
        member: Optional[disnake.Member] = commands.Param(
            name="участник", default=None
        ),
    ):
        await inter.response.defer(ephemeral=True)
        target = member or inter.author
        audit = self.bot.get_cog("Audit")

        if audit is None:
            await inter.edit_original_response(content="Модуль аудита не загружен.")
            return

        await audit.on_member_join(target)
        await inter.edit_original_response(
            content=f"Вход {target.mention} симулирован. Проверь роли и канал журнала."
        )


def setup(bot: commands.Bot):
    bot.add_cog(Utility(bot))