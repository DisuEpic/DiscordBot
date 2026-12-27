import asyncio
import datetime
import time
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

import disnake

from api import api
from config import TACTICAL_GREEN, UNIFIED_FOOTER

DEFAULT_WELCOME_TITLE = "Добро пожаловать на {server}"
DEFAULT_WELCOME_DESC = (
    "Приветствуем, {user}!\n"
    "Рады видеть тебя на нашем сервере."
)

MAX_LOG_BUFFER_PER_GUILD = 100
MAX_WEBHOOK_CACHE_ENTRIES = 1000
_WEBHOOK_CACHE_TTL = 600.0

_USER_CACHE_TTL = 3600.0
_MAX_USER_CACHE = 5000

_log_buffers: Dict[int, deque] = {}
_log_flush_tasks: Dict[int, asyncio.Task] = {}
_webhook_cache: Dict[int, Tuple[float, Optional[disnake.Webhook]]] = {}
_resolved_user_cache: Dict[int, Tuple[float, str]] = {}


def format_ru_time(dt: datetime.datetime) -> str:
    """Форматирует дату и время в локальной зоне сервера."""
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    now = datetime.datetime.now()
    delta_days = (now.date() - dt.date()).days
    time_str = dt.strftime("%H:%M")

    if delta_days == 0:
        return f"Сегодня, в {time_str}"
    if delta_days == 1:
        return f"Вчера, в {time_str}"
    return f"{dt.strftime('%d.%m.%Y')}, в {time_str}"


def format_voice_time(minutes: int) -> str:
    """Форматирует минуты в компактную строку: 45 м. / 3 ч. 15 м. / 2 д. 5 ч."""
    minutes = max(0, int(minutes))
    if minutes < 60:
        return f"{minutes} м."
    hours, mins = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} ч. {mins} м." if mins else f"{hours} ч."
    days, rem_hours = divmod(hours, 24)
    return f"{days} д. {rem_hours} ч." if rem_hours else f"{days} д."


def format_user(user: Optional[disnake.abc.User]) -> str:
    """Форматирует пользователя как @Упоминание ( Имя / ID )."""
    if not user:
        return "`Неизвестно`"
    discriminator = getattr(user, "discriminator", "0")
    raw_name = f"{user.name}#{discriminator}" if discriminator and discriminator != "0" else user.name
    safe_name = disnake.utils.escape_markdown(raw_name)
    return f"{user.mention} ( {safe_name} / `{user.id}` )"


async def resolve_member_label(
    bot: disnake.Client,
    guild: Optional[disnake.Guild],
    user_id: int | str | None,
    mark_left: bool = True,
    prefer_mention: bool = True,
    plain: bool = False,
) -> str:
    """Возвращает @упоминание или ник участника; если вышел — кэшированный ник (вышел)."""
    uid_str = str(user_id or "").strip()
    if not uid_str.isdecimal():
        return "Неизвестно"
    uid = int(uid_str)

    if guild:
        member = guild.get_member(uid)
        if member:
            if prefer_mention and not plain:
                return member.mention
            if plain:
                return member.display_name
            return f"**{disnake.utils.escape_markdown(member.display_name)}**"

    now = time.monotonic()
    cached = _resolved_user_cache.get(uid)
    if cached and (now - cached[0]) < _USER_CACHE_TTL:
        raw_name = cached[1]
    else:
        user = bot.get_user(uid)
        if user is None:
            try:
                user = await bot.fetch_user(uid)
            except disnake.HTTPException:
                suffix = " (вышел)" if (mark_left and guild) else ""
                return f"{uid_str}{suffix}" if plain else f"`{uid_str}`" + (" *(вышел)*" if suffix else "")

        raw_name = user.display_name or user.name
        if len(_resolved_user_cache) >= _MAX_USER_CACHE:
            expired = [k for k, (ts, _) in _resolved_user_cache.items() if (now - ts) >= _USER_CACHE_TTL]
            for k in expired:
                _resolved_user_cache.pop(k, None)
            if len(_resolved_user_cache) >= _MAX_USER_CACHE:
                _resolved_user_cache.clear()
        _resolved_user_cache[uid] = (now, raw_name)

    if plain:
        return f"{raw_name} (вышел)" if (mark_left and guild) else raw_name

    safe_name = disnake.utils.escape_markdown(raw_name)
    return f"**{safe_name}** *(вышел)*" if (mark_left and guild) else f"**{safe_name}**"


def build_log_embed(
    guild: Optional[disnake.Guild],
    title: str,
    color: disnake.Color,
    subject_icon_url: Optional[str] = None,
    footer_text: str = "Обновлено",
) -> disnake.Embed:
    embed = disnake.Embed(
        title=title,
        color=color,
        timestamp=disnake.utils.utcnow(),
    )
    if subject_icon_url:
        embed.set_thumbnail(url=subject_icon_url)
    elif guild and guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    embed.set_footer(text=footer_text)
    return embed


def _prune_webhook_cache(now: float):
    if len(_webhook_cache) <= MAX_WEBHOOK_CACHE_ENTRIES:
        return
    expired = [cid for cid, (ts, _) in _webhook_cache.items() if (now - ts) >= _WEBHOOK_CACHE_TTL]
    for cid in expired:
        _webhook_cache.pop(cid, None)

    if len(_webhook_cache) > MAX_WEBHOOK_CACHE_ENTRIES:
        oldest = sorted(_webhook_cache.items(), key=lambda item: item[1][0])[: len(_webhook_cache) // 5]
        for cid, _ in oldest:
            _webhook_cache.pop(cid, None)


async def _get_or_create_log_webhook(channel: disnake.TextChannel) -> Optional[disnake.Webhook]:
    now = time.time()
    cached = _webhook_cache.get(channel.id)
    if cached and (now - cached[0]) < _WEBHOOK_CACHE_TTL:
        return cached[1]

    _prune_webhook_cache(now)

    me = channel.guild.me
    if not me or not channel.permissions_for(me).manage_webhooks:
        _webhook_cache[channel.id] = (now, None)
        return None

    try:
        webhooks = await channel.webhooks()
        for wh in webhooks:
            if wh.user and me and wh.user.id == me.id and wh.name == "Mirei Logs":
                _webhook_cache[channel.id] = (now, wh)
                return wh

        if len(webhooks) < 15:
            wh = await channel.create_webhook(name="Mirei Logs", reason="Оптимизированное логирование Mirei")
            _webhook_cache[channel.id] = (now, wh)
            return wh
    except disnake.HTTPException:
        pass

    _webhook_cache[channel.id] = (now, None)
    return None


async def _send_embed_batch(channel: disnake.TextChannel, embeds: List[disnake.Embed]):
    if not embeds:
        return

    now = disnake.utils.utcnow()
    for embed in embeds:
        if embed.timestamp is None:
            embed.timestamp = now
        if not embed.footer or not embed.footer.text or embed.footer.text == UNIFIED_FOOTER:
            embed.set_footer(text="Обновлено")
        if not embed.thumbnail and channel.guild and channel.guild.icon:
            embed.set_thumbnail(url=channel.guild.icon.url)

    webhook = await _get_or_create_log_webhook(channel)
    if webhook is not None:
        try:
            me = channel.guild.me
            await webhook.send(
                embeds=embeds,
                username=me.display_name if me else "Mirei",
                avatar_url=me.display_avatar.url if me else None,
            )
            return
        except disnake.NotFound:
            _webhook_cache.pop(channel.id, None)
        except disnake.HTTPException:
            pass

    try:
        await channel.send(embeds=embeds)
    except disnake.HTTPException:
        pass


async def _flush_guild_logs(guild_id: int):
    try:
        await asyncio.sleep(1.2)
        buf = _log_buffers.get(guild_id)
        while buf:
            first_channel, first_embed = buf.popleft()
            batch: List[disnake.Embed] = [first_embed]
            total_chars = len(first_embed)

            while buf and len(batch) < 10:
                next_channel, next_embed = buf[0]
                if next_channel.id != first_channel.id:
                    break
                next_len = len(next_embed)
                if total_chars + next_len > 5500:
                    break
                buf.popleft()
                batch.append(next_embed)
                total_chars += next_len

            await _send_embed_batch(first_channel, batch)
            if buf:
                await asyncio.sleep(0.5)
    finally:
        _log_flush_tasks.pop(guild_id, None)
        if guild_id in _log_buffers and len(_log_buffers[guild_id]) == 0:
            _log_buffers.pop(guild_id, None)


async def send_log(guild: disnake.Guild, embed: disnake.Embed):
    cfg = await api.get_guild_config(str(guild.id))
    if not cfg or not cfg.get("logChannelId"):
        return
    try:
        log_channel_id = int(cfg["logChannelId"])
    except (ValueError, TypeError):
        return
    log_channel = guild.get_channel(log_channel_id)
    if not log_channel or not isinstance(log_channel, disnake.TextChannel):
        return

    buf = _log_buffers.setdefault(guild.id, deque(maxlen=MAX_LOG_BUFFER_PER_GUILD))
    buf.append((log_channel, embed))

    task = _log_flush_tasks.get(guild.id)
    if task is None or task.done():
        _log_flush_tasks[guild.id] = asyncio.create_task(_flush_guild_logs(guild.id))


async def send_welcome_card(
    member: disnake.Member,
    guild_config: Dict[str, Any],
    extra_roles: Optional[List[disnake.Role]] = None,
):
    welcome_cfg = guild_config.get("welcome") or {}
    welcome_channel_id = welcome_cfg.get("channelId")
    if not welcome_channel_id:
        return
    try:
        welcome_channel = member.guild.get_channel(int(welcome_channel_id))
    except (ValueError, TypeError):
        return

    if not welcome_channel or not isinstance(welcome_channel, disnake.TextChannel):
        return

    raw_title = welcome_cfg.get("title") or DEFAULT_WELCOME_TITLE
    raw_desc = welcome_cfg.get("description") or DEFAULT_WELCOME_DESC

    final_title = raw_title.replace("{user}", member.display_name).replace("{server}", member.guild.name)
    final_desc = raw_desc.replace("{user}", member.mention).replace("{server}", member.guild.name)

    welcome_embed = disnake.Embed(
        title=final_title,
        description=final_desc,
        color=TACTICAL_GREEN,
    )
    welcome_embed.set_thumbnail(url=member.display_avatar.url)
    welcome_embed.set_footer(text=UNIFIED_FOOTER)

    try:
        await welcome_channel.send(embed=welcome_embed)
    except disnake.Forbidden:
        pass


def parse_emoji(raw: Optional[str]):
    raw = (raw or "").strip()
    if not raw:
        return None
    if raw.startswith("<"):
        try:
            return disnake.PartialEmoji.from_str(raw)
        except Exception:
            return None
    return raw if len(raw) <= 8 else None


def add_chunked_role_fields(embed: disnake.Embed, field_name: str, roles_list: List[Dict[str, Any]]):
    lines = []
    for r in roles_list:
        emoji = (r.get("emoji") or "").strip()
        prefix = f"{emoji} " if emoji else "• "
        lines.append(f"{prefix}<@&{r['roleId']}> — **{r['name']}**")

    chunks: List[str] = []
    current_chunk = ""

    for line in lines:
        candidate = f"{current_chunk}\n{line}" if current_chunk else line
        if len(candidate) > 1024:
            if current_chunk:
                chunks.append(current_chunk)
            current_chunk = line[:1024]
        else:
            current_chunk = candidate

    if current_chunk:
        chunks.append(current_chunk)

    for idx, chunk in enumerate(chunks):
        title = field_name if idx == 0 else f"{field_name} (продолжение {idx + 1})"
        embed.add_field(name=title, value=chunk, inline=False)


def check_moderation_target(inter: disnake.ApplicationCommandInteraction, target: disnake.Member) -> Optional[str]:
    if target.id == inter.author.id:
        return "Вы не можете применить это действие к самому себе."
    if target.id == inter.bot.user.id:
        return "Вы не можете применить это действие к боту Mirei."
    if target.id == inter.guild.owner_id:
        return "Невозможно применить наказание к владельцу сервера."
    if inter.author.id != inter.guild.owner_id and target.top_role >= inter.author.top_role:
        return "Вы не можете применить это действие к участнику с ролью равной или выше вашей."
    if inter.guild.me and target.top_role >= inter.guild.me.top_role:
        return "Роль этого участника находится выше или на одном уровне с ролью бота."
    return None


def check_role_target(inter: disnake.ApplicationCommandInteraction, target: disnake.Member, role: disnake.Role) -> Optional[str]:
    is_owner = inter.author.id == inter.guild.owner_id

    if not is_owner and role >= inter.author.top_role:
        return "Вы не можете управлять ролью, равной или выше вашей собственной."
    if not is_owner and target.id != inter.author.id and target.top_role >= inter.author.top_role:
        return "Вы не можете менять роли участника с ролью равной или выше вашей."
    if role.is_default() or role.managed:
        return "Эту роль нельзя выдавать или снимать вручную (системная или интеграционная)."
    if inter.guild.me and role >= inter.guild.me.top_role:
        return "Эта роль находится выше или на одном уровне с ролью бота."
    return None